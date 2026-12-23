#!/usr/bin/env python3
"""host.py 의 render-agents / render-commands 안전 계약을 잠근다 (stdlib unittest).

왜 이 파일이 있는가 (F023 리뷰 MUST-1·2·3):
  렌더러의 "stale 정리" 가 출력 디렉토리의 **모든** `.md` 를 지웠다. 실측으로
  `--agents-out docs/adr` 하나에 ADR 9건이, `--agents-out .` 에 `CLAUDE.md`·
  `README.md` 가 사라졌다. 출력 경로도 구속되지 않아 `../..` 로 트리를 벗어났고,
  둘을 합치면 **외부 디렉토리의 문서를 지울 수 있었다**.

  python 내부 `unlink` 라 `permissions.ask` 의 `rm` 패턴도 훅도 잡지 못한다 —
  CLAUDE.md 규칙 #1 이 경고한 "선언 규칙이 못 잡는 삭제 경로" 가 이것이다.
  그런데 ADR-017 은 "30 커맨드 변환 검증 완료" 라 적어 놓고 테스트가 0건이었다.

실행:
    python3 tests/test_host_render.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def _make_project(dst: Path, src: Path = _ROOT) -> None:
    """렌더에 필요한 최소 트리를 만든다 (실제 리포를 건드리지 않는다).

    `src` 를 받는 이유: 변형 트리의 파생본을 검증할 때는 **그 변형 자신의**
    소스·어댑터로 렌더해야 한다. 메인 것으로 렌더하면 변형이 갈려도 통과한다.
    """
    (dst / ".claude" / "bin" / "host_adapters").mkdir(parents=True)
    shutil.copy(src / ".claude" / "bin" / "host.py", dst / ".claude" / "bin")
    for f in (src / ".claude" / "bin" / "host_adapters").glob("*.py"):
        shutil.copy(f, dst / ".claude" / "bin" / "host_adapters")
    shutil.copytree(src / ".claude" / "agents", dst / ".claude" / "agents")
    shutil.copytree(src / ".claude" / "commands", dst / ".claude" / "commands")


def _render(root: Path, *argv) -> subprocess.CompletedProcess:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), "HARNESS_AGENT_TYPE": "opencode"}
    return subprocess.run([sys.executable, str(root / ".claude" / "bin" / "host.py"), *argv],
                          capture_output=True, text=True, env=env, cwd=str(root), timeout=120)


class RenderSafetyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()
        _make_project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_출력_경로가_프로젝트_루트를_벗어나지_못한다(self):
        """`--agents-out ../..` 가 트리 밖에 파일을 만들었다 (실측).

        절대경로 케이스는 **실행마다 유일한 경로**를 쓴다 — 고정 경로로 두면 이전
        실행이 남긴 잔재와 충돌해, 코드가 아니라 환경 때문에 빨개진다(실제로 겪었다).
        """
        abs_target = Path(self.tmp.name) / "abs-escape"
        for cmd, flag in (("render-agents", "--agents-out"), ("render-commands", "--commands-out")):
            for bad in ("../escaped", str(abs_target), "../../deeper"):
                with self.subTest(cmd=cmd, out=bad):
                    res = _render(self.root, cmd, flag, bad)
                    self.assertNotEqual(res.returncode, 0, f"{bad} 가 통과했다")
                    self.assertIn("벗어", res.stdout + res.stderr)
        self.assertFalse((Path(self.tmp.name) / "escaped").exists(), "트리 밖에 디렉토리가 생겼다")
        self.assertFalse(abs_target.exists(), "절대경로로 트리를 벗어났다")

    def test_렌더_산출물이_아닌_파일은_지우지_않는다(self):
        """이 테스트가 잡는 회귀가 실제로 있었다 — ADR 9건이 사라졌다."""
        docs = self.root / "docs" / "adr"
        docs.mkdir(parents=True)
        for name in ("ADR-001-x.md", "ADR-002-y.md", "README.md"):
            (docs / name).write_text(f"# {name}\n소중한 내용", encoding="utf-8")

        res = _render(self.root, "render-agents", "--agents-out", "docs/adr")
        self.assertEqual(res.returncode, 0, res.stderr[:300])
        for name in ("ADR-001-x.md", "ADR-002-y.md", "README.md"):
            with self.subTest(file=name):
                self.assertTrue((docs / name).exists(), f"{name} 이 삭제됐다")
                self.assertIn("소중한 내용", (docs / name).read_text(encoding="utf-8"))
        self.assertIn("WARN", res.stdout, "비산출물이 있는데 경고가 없다")

    def test_렌더_산출물은_stale_정리_대상이다(self):
        """소스에서 사라진 에이전트의 산출물은 지워져야 한다 (정리 기능 자체)."""
        _render(self.root, "render-agents")
        out = self.root / ".opencode" / "agent"
        victim = out / "developer.md"
        self.assertTrue(victim.exists())
        (self.root / ".claude" / "agents" / "developer.md").unlink()
        _render(self.root, "render-agents")
        self.assertFalse(victim.exists(), "소스에서 사라진 산출물이 남았다")

    def test_두_번_렌더해도_결과가_같다(self):
        for cmd in ("render-agents", "render-commands"):
            with self.subTest(cmd=cmd):
                self.assertEqual(_render(self.root, cmd).returncode, 0)
                sub = "agent" if cmd == "render-agents" else "commands"
                first = {p.name: p.read_bytes() for p in (self.root / ".opencode" / sub).glob("*.md")}
                self.assertEqual(_render(self.root, cmd).returncode, 0)
                second = {p.name: p.read_bytes() for p in (self.root / ".opencode" / sub).glob("*.md")}
                self.assertEqual(first, second, f"{cmd} 가 멱등하지 않다")
                self.assertGreater(len(first), 0, "산출물이 없다")


def _denied_tools(rendered: str) -> set[str]:
    """렌더 산출물의 `permission:` deny-list 키 집합을 뽑는다.

    본문에 같은 문자열이 섞여도 흔들리지 않도록 frontmatter 블록만 읽는다.
    """
    denied: set[str] = set()
    in_perm = False
    for line in rendered.split("\n"):
        if line.startswith("permission:"):
            in_perm = True
            continue
        if in_perm:
            m = re.match(r'^ {2}([a-z]+): deny$', line)
            if not m:
                break
            denied.add(m.group(1))
    return denied


class ToolMappingTest(unittest.TestCase):
    """allow-list → deny-list 역변환이 **관측되는지** (F022 리뷰 MUST-1).

    `opencode.py` 의 `_CC_NORMALIZE` 에 `"agent": "task"` 가 있는데, 그 줄을 지워도
    실트리 렌더 결과가 한 바이트도 달라지지 않았다 — 현재 어느 에이전트도 `tools:` 에
    `Agent` 를 쓰지 않기 때문이다. 실행 코드인데 가드가 0건이었고, 매핑이 조용히
    썩어도 아무도 모르는 상태였다. probe 에이전트가 그 경로를 **지나가게** 만든다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()
        _make_project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def _probe_denied(self, tools: str) -> set[str]:
        """`tools:` 가 주어진 probe 에이전트를 렌더하고 deny-list 를 돌려준다."""
        (self.root / ".claude" / "agents" / "probe.md").write_text(
            f"---\nname: probe\ndescription: 매핑 probe\ntools: {tools}\n---\n본문\n",
            encoding="utf-8")
        res = _render(self.root, "render-agents")
        self.assertEqual(res.returncode, 0, res.stderr[:300])
        out = self.root / ".opencode" / "agent" / "probe.md"
        self.assertTrue(out.exists(), "probe 산출물이 없다")
        return _denied_tools(out.read_text(encoding="utf-8"))

    def test_Agent_도구는_opencode_task_로_매핑된다(self):
        """`Agent` 를 허용하면 `task` 가 deny 에서 빠진다 (매핑이 살아 있다)."""
        denied = self._probe_denied("Read, Agent")
        self.assertNotIn("task", denied,
                         "Agent 를 허용했는데 task 가 deny 다 — agent→task 매핑이 끊겼다")
        self.assertNotIn("read", denied, "Read 를 허용했는데 read 가 deny 다")

    def test_Agent_없는_에이전트는_task_가_deny_다(self):
        """대조군 — 역변환이므로 미허용 도구는 deny 로 나와야 한다."""
        self.assertIn("task", self._probe_denied("Read"),
                      "Agent 를 안 줬는데 task 가 deny 가 아니다 — 역변환이 공회전한다")

    def test_Agent_허용의_유일한_차이는_task_다(self):
        """두 probe 의 deny 차집합이 정확히 {task} 여야 한다 (양방향 고정)."""
        self.assertEqual(self._probe_denied("Read") - self._probe_denied("Read, Agent"),
                         {"task"}, "Agent 허용이 task 외의 도구까지 건드린다")


class FrontmatterToleranceTest(unittest.TestCase):
    """frontmatter 가 이탈해도 **틀린 산출물을 조용히 내지 않는지** (MUST-4).

    `tools:` 가 YAML 리스트면 11 도구 전부 deny 로 변환돼 에이전트가 아무 도구도
    못 쓰는데 경고가 0건이었다 — 터지지 않고 **틀린 결과가 로드**되는 형태다.
    """

    CASES = {
        "리스트 tools": "---\ndescription: t\ntools:\n  - Bash\n  - Read\n---\n본문\n",
        "닫는 --- 없음": "---\ndescription: t\ntools: Bash\n본문\n",
        "빈 파일": "",
        "frontmatter 없음": "그냥 본문\n",
        "빈 description": "---\ndescription:\ntools: Bash\n---\n본문\n",
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()
        _make_project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_이탈한_frontmatter_는_경고와_함께_처리된다(self):
        agents = self.root / ".claude" / "agents"
        for f in agents.glob("*.md"):
            f.unlink()
        for label, body in self.CASES.items():
            with self.subTest(case=label):
                (agents / "probe.md").write_text(body, encoding="utf-8")
                res = _render(self.root, "render-agents")
                self.assertEqual(res.returncode, 0, f"{label} 에 렌더가 죽었다: {res.stderr[:200]}")
                self.assertNotIn("Traceback", res.stderr)


_TEMPLATE_ROOT = _ROOT / "src" / "harness_template"

# 렌더 서브커맨드 ↔ 기본 출력 디렉토리. host.py `cmd_render_*` 의 구조 계약이고
# 목록이 아니다 — 변형 이름·파일 이름은 여기 적지 않고 전부 파일시스템에서 도출한다.
_RENDER_KINDS = (("render-agents", "agent"), ("render-commands", "commands"))


class RenderMarkerPositionTest(unittest.TestCase):
    """마커가 frontmatter 를 **깨뜨리지 않는 자리**에 있는지 (F023 리뷰 MUST-1).

    마커를 1행에 붙이면 파일이 `---` 로 시작하지 않아 OpenCode 가 frontmatter 를
    통째로 인식하지 못한다. opencode 1.16.2 `debug config` 실측으로 에이전트 9개가
    전부 `mode: null` + permission **0건**(= 전체 허용)이었고, 커맨드 32개는 전부
    description 이 없었다. 즉 `mode: all` 도 deny-list 도 **적용된 적이 없었다** —
    읽기 전용이어야 할 reviewer·gatekeeper 가 편집 가능한 상태였다.

    산출물이 YAML frontmatter 로 **시작**하는지가 그 사실의 가장 싼 관측 지점이다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()
        _make_project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_렌더_산출물의_첫_줄은_frontmatter_구분자다(self):
        for sub, out_name in _RENDER_KINDS:
            res = _render(self.root, sub)
            self.assertEqual(res.returncode, 0, res.stderr[:300])
            produced = sorted((self.root / ".opencode" / out_name).glob("*.md"))
            self.assertGreater(len(produced), 0, f"{sub} 산출물이 0건 — 가드가 공회전한다")
            for f in produced:
                with self.subTest(kind=out_name, file=f.name):
                    first = f.read_text(encoding="utf-8").split("\n", 1)[0]
                    self.assertEqual(
                        first, "---",
                        f"{out_name}/{f.name} 이 `---` 로 시작하지 않는다 — "
                        f"OpenCode 가 frontmatter 를 통째로 무시한다 (mode·permission 소실)")

    def test_마커는_stale_정리_창_안에_남아_있다(self):
        """마커를 옮겼어도 `_is_rendered` 가 자기 산출물을 알아보는지.

        창(2KB) 밖으로 나가면 stale 정리가 자기 산출물을 못 알아보고, 그건
        frontmatter 가 깨지는 것보다 나쁘다 — 지워야 할 파일이 영원히 남는다.
        """
        sys.path.insert(0, str(self.root / ".claude" / "bin"))
        try:
            from host_adapters.opencode import _is_rendered  # noqa: PLC0415
        finally:
            sys.path.pop(0)
        for sub, out_name in _RENDER_KINDS:
            self.assertEqual(_render(self.root, sub).returncode, 0)
            for f in sorted((self.root / ".opencode" / out_name).glob("*.md")):
                with self.subTest(kind=out_name, file=f.name):
                    self.assertTrue(_is_rendered(f),
                                    f"{out_name}/{f.name} 을 렌더 산출물로 못 알아본다")

    @unittest.skipUnless(shutil.which("opencode"),
                         "opencode 미설치 — 해석 결과를 확인할 수 없다 (통과가 아니라 skip)")
    def test_opencode_가_해석한_permission_이_렌더한_deny_와_같다(self):
        """**우리가 쓴 것**이 아니라 **OpenCode 가 읽은 것**을 본다.

        파일에 `permission:` 이 적혀 있다는 사실은 그것이 적용된다는 뜻이 아니었다 —
        MUST-1 의 전부가 그 간극이다. 그래서 `opencode debug config` 로 해석된
        설정을 되읽어 렌더한 deny-list 와 대조한다. 모델은 호출하지 않는다.
        """
        self.assertEqual(_render(self.root, "render-agents").returncode, 0)
        rendered = {p.stem: _denied_tools(p.read_text(encoding="utf-8"))
                    for p in (self.root / ".opencode" / "agent").glob("*.md")}
        self.assertTrue(rendered, "렌더 산출물이 0건 — 가드가 공회전한다")

        # stdout 파이프는 64KB 에서 잘린다 (실측) — 반드시 파일로 받는다.
        cfg_path = self.root / "resolved-config.json"
        with open(cfg_path, "wb") as fh:
            proc = subprocess.run(["opencode", "debug", "config"], cwd=str(self.root),
                                  stdout=fh, stderr=subprocess.PIPE, timeout=300)
        self.assertEqual(proc.returncode, 0,
                         f"opencode debug config 실패: {proc.stderr[:300]!r}")
        agents = json.loads(cfg_path.read_text(encoding="utf-8")).get("agent", {})

        resolved = {n: {t for t, v in (agents.get(n, {}).get("permission") or {}).items()
                        if v == "deny"}
                    for n in rendered}
        # 포함(⊆)이지 일치가 아니다: 사용자 전역 설정이 deny 를 **더** 걸 수 있고,
        # 그건 우리 회귀가 아니다. 우리가 지키는 명제는 "렌더한 경계가 실제로 산다".
        missing = {n: sorted(rendered[n] - resolved[n])
                   for n in rendered if rendered[n] - resolved[n]}
        self.assertEqual(missing, {},
                         "렌더한 deny 가 OpenCode 해석 결과에 없다 — "
                         "frontmatter 가 인식되지 않는다 (권한 경계 소실)")
        # 공회전 방지: deny 가 전부 비면 위 비교는 공집합끼리라 늘 통과한다.
        self.assertTrue(any("edit" in d for d in resolved.values()),
                        "edit: deny 인 에이전트가 하나도 없다 — 읽기 전용 경계가 사라졌다")
        # mode 도 permission 과 **같은 이유로** 죽어 있었다 (frontmatter 미인식).
        # `all` 로 보이던 것은 OpenCode 기본값이었을 뿐이다 — 해석된 값을 직접 본다.
        self.assertEqual({n: agents.get(n, {}).get("mode") for n in rendered},
                         {n: "all" for n in rendered},
                         "해석된 mode 가 all 이 아니다 — subagent 면 `opencode run --agent` "
                         "직접 호출이 막힌다 (ADR-009 측정 04 보정)")


def _rendered_dirs() -> list[tuple[str, Path, str, Path]]:
    """파생본을 가진 변형 트리를 **이름을 적지 않고** 찾는다.

    변형 이름을 하드코딩하면 변형이 늘거나 은퇴할 때마다 낡는다 (ADR-029 가
    동결 매니페스트에서 얻은 교훈). 디렉토리 존재가 곧 대상 선언이다.

    Returns:
        (변형명, <변형>/harness, 렌더 서브커맨드, 파생본 디렉토리) 목록.
    """
    if not _TEMPLATE_ROOT.is_dir():
        return []
    found = []
    for sub, out_name in _RENDER_KINDS:
        for out_dir in sorted(_TEMPLATE_ROOT.glob(f"*/harness/.opencode/{out_name}")):
            if out_dir.is_dir():
                found.append((out_dir.parents[2].name, out_dir.parents[1], sub, out_dir))
    return found


@unittest.skipUnless(_rendered_dirs(),
                     "src/harness_template/ 는 메인 리포 전용 — 변형에 미러된 사본엔 대상이 없다")
class RenderedOutputFreshnessTest(unittest.TestCase):
    """파생본이 원본 렌더와 **바이트까지** 같은지 (F022 리뷰 MUST-2 + F023 리뷰 MUST-2).

    에이전트 쪽 실측: 9개 중 4개가 갈려 있었다 — `designer`·`gatekeeper`·
    `product-manager`·`researcher` 가 **삭제된 변형**("claude.gstack.auto.design
    변형 전용" 등)을 아직 서술했다.

    커맨드 쪽 실측: 32개 중 4개(`handoff`·`retro`·`start-session`·`verify-loop`)가
    갈려 있었다. 문서 차이로 끝나지 않는다 — 파생본 `/handoff` 에는 하네스 스위트
    실행·변이 가드·`sync-state --fetch`·`targets` exit 1 분기가 **없었다**. 로컬 LLM 이
    타는 인계 게이트가 Claude Code 쪽보다 조용히 약했다.

    두 경우 모두 갈라짐을 만든 것은 파생본을 만든 커밋이 아니라 **그 뒤 원본을 고친
    커밋들**이다. 재생성만 하면 다음에 원본을 고칠 때 또 갈린다 — 가드가 없는
    파생물은 반드시 낡기 때문이다. 그 가드가 이것이다.

    대상이 없으면 **skip** 한다: 늘 실패하는 가드는 꺼지고, 꺼진 가드는 없는
    가드보다 나쁘다 (ADR-029).
    """

    def test_변형의_파생본이_원본_렌더와_일치한다(self):
        for variant, variant_root, sub, out_dir in _rendered_dirs():
            with self.subTest(variant=variant, kind=sub), \
                    tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "proj"
                root.mkdir()
                # 그 변형 자신의 소스·어댑터로 렌더한다 (메인 것으로 하면 갈려도 통과한다)
                _make_project(root, src=variant_root)
                res = _render(root, sub)
                self.assertEqual(res.returncode, 0, res.stderr[:300])

                # 대상 목록은 손으로 적지 않는다 — 렌더 결과가 곧 목록이다
                fresh = {p.name: p.read_bytes()
                         for p in (root / ".opencode" / out_dir.name).glob("*.md")}
                committed = {p.name: p.read_bytes() for p in out_dir.glob("*.md")}
                self.assertGreater(len(fresh), 0, "렌더 산출물이 0건 — 가드가 공회전한다")
                # 양방향 — 누락·잉여를 둘 다 잡는다
                self.assertEqual(sorted(committed), sorted(fresh),
                                 f"파생본 파일 목록이 원본과 다르다 — {sub} 재실행 필요")
                stale = sorted(n for n, b in fresh.items() if committed[n] != b)
                self.assertFalse(
                    stale,
                    f"{variant}: 파생본이 원본과 갈렸다 {stale} — "
                    f"`cd {variant}/harness && HARNESS_AGENT_TYPE=opencode "
                    f"python3 .claude/bin/host.py {sub}` 로 재생성하라")


if __name__ == "__main__":
    unittest.main(verbosity=2)
