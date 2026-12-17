#!/usr/bin/env python3
"""
parallel.py 의 관측 — 병렬 판정이 **실제로 갈리는지** 본다 (F046 / ADR-027).

이 검사기가 틀리는 방향은 둘인데 값이 전혀 다르다:

  - **과소 병렬** (겹치지 않는데 겹친다고 본다) — 느려질 뿐이다.
  - **과대 병렬** (겹치는데 안 겹친다고 본다) — 두 에이전트가 같은 파일을 쓰고
    **한쪽의 작업이 조용히 사라진다.** 사라진 쪽은 아무 신호도 남기지 않는다.

그래서 테스트의 무게는 전부 둘째 방향에 있다. '선언이 없으면 병렬 안 한다'
(fail-closed)와 '경계를 `/` 로 끊는다'(`src/auth` ↮ `src/authz`)가 그 방어다.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_PROJECT_ROOT / ".claude" / "bin"))

import parallel  # noqa: E402

_TOOL = _PROJECT_ROOT / ".claude" / "bin" / "parallel.py"
_COMMAND = _PROJECT_ROOT / ".claude" / "commands" / "parallel.md"


def _feat(fid, *, scope=None, deps=None, status="todo", passes=False,
          priority="medium") -> dict:
    """테스트용 feature 한 건. 실제 스키마의 필수 필드만 채운다."""
    f = {"id": fid, "title": f"{fid} 제목", "status": status, "passes": passes,
         "priority": priority, "dependencies": deps or []}
    if scope is not None:
        f["scope"] = scope
    return f


class ScopeBoundaryTest(unittest.TestCase):
    """접두사 비교는 **경계에서** 틀린다 — 그 경계만 본다."""

    def test_같은_경로는_겹친다(self):
        self.assertTrue(parallel.scopes_conflict("src/auth", "src/auth"))

    def test_조상_디렉토리는_겹친다(self):
        self.assertTrue(parallel.scopes_conflict("src", "src/auth/login.py"))
        self.assertTrue(parallel.scopes_conflict("src/auth/login.py", "src"))

    def test_이름이_겹치는_형제는_겹치지_않는다(self):
        """
        `src/auth` 와 `src/authz` 는 **다른 디렉토리**다.

        문자열 접두사만 보면 겹친다고 답하고, 그러면 영영 직렬로 돈다 — 과소 병렬이라
        사고는 안 나지만 이 도구를 만든 이유가 사라진다. 반대로 경계를 느슨하게 풀면
        과대 병렬로 넘어간다. 그래서 `/` 를 요구한다.
        """
        self.assertFalse(parallel.scopes_conflict("src/auth", "src/authz"))
        self.assertFalse(parallel.scopes_conflict("a/b.py", "a/b.pyc"))

    def test_선언_표기_흔들림을_흡수한다(self):
        self.assertEqual(parallel.normalize_scope("./src/auth/"), "src/auth")
        self.assertEqual(parallel.normalize_scope("  src/auth  "), "src/auth")

    def test_점으로_시작하는_경로가_망가지지_않는다(self):
        """
        회귀 — `lstrip("./")` 는 **문자 집합**을 뗀다.

        첫 판이 그것을 써서 `.claude/bin/x.py` 가 `claude/bin/x.py` 가 됐다. 이
        하네스의 경로는 대부분 점으로 시작하므로 **거의 모든 선언이 조용히 망가졌고**,
        그 결과 선언한 파일이 `verify` 에서 '선언 밖' 으로 보고됐다. 도구를 자기 자신에게
        적용해 보기 전까지는 23개 테스트가 전부 초록이었다 — fixture 가 전부
        `src/auth` 꼴이었기 때문이다.
        """
        self.assertEqual(parallel.normalize_scope(".claude/bin/x.py"), ".claude/bin/x.py")
        self.assertEqual(parallel.normalize_scope("./.claude/bin/"), ".claude/bin")
        self.assertEqual(parallel.normalize_scope(".github/workflows"), ".github/workflows")

    def test_점_디렉토리도_겹침_판정이_선다(self):
        self.assertTrue(parallel.scopes_conflict(".claude/bin", ".claude/bin/lint.py"))
        self.assertFalse(parallel.scopes_conflict(".claude/bin", ".claude/binx"))


class PlanTest(unittest.TestCase):
    """wave 도출 — 넣는 조건보다 **빼는 조건**이 중요하다."""

    def test_선행이_안_끝났으면_뺀다(self):
        feats = [_feat("F001", scope=["a"], status="done", passes=False),
                 _feat("F002", scope=["b"], deps=["F001"])]
        out = parallel.plan_wave(feats)
        self.assertEqual([f["id"] for f in out["wave"]], [])
        self.assertIn("선행 미완료: F001", dict(out["excluded"])["F002"])

    def test_선행이_끝났으면_넣는다(self):
        feats = [_feat("F001", scope=["a"], status="done", passes=True),
                 _feat("F002", scope=["b"], deps=["F001"]),
                 _feat("F003", scope=["c"], deps=["F001"])]
        out = parallel.plan_wave(feats)
        self.assertEqual(sorted(f["id"] for f in out["wave"]), ["F002", "F003"])

    def test_scope_가_없으면_병렬에서_뺀다(self):
        """
        **fail-closed.** 이것이 이 도구의 안전 전부다.

        선언이 없는 것을 '충돌 없음' 으로 읽으면 선언을 안 하는 쪽이 늘 빠르고,
        그러면 아무도 안 적는다. 그 뒤엔 전부 병렬로 돌다가 서로를 덮는다.
        """
        feats = [_feat("F001", scope=["a"]), _feat("F002")]
        out = parallel.plan_wave(feats)
        self.assertEqual([f["id"] for f in out["wave"]], ["F001"])
        self.assertIn("scope 미선언", dict(out["excluded"])["F002"])

    def test_빈_scope_도_미선언과_같다(self):
        """`"scope": []` 는 '아무것도 안 건드린다' 가 아니라 '안 적었다' 이다."""
        feats = [_feat("F001", scope=["a"]), _feat("F002", scope=[])]
        out = parallel.plan_wave(feats)
        self.assertEqual([f["id"] for f in out["wave"]], ["F001"])
        self.assertIn("scope 미선언", dict(out["excluded"])["F002"])

    def test_겹치면_급한_쪽이_남는다(self):
        feats = [_feat("F001", scope=["src/x"], priority="medium"),
                 _feat("F002", scope=["src/x/deep.py"], priority="critical")]
        out = parallel.plan_wave(feats)
        self.assertEqual([f["id"] for f in out["wave"]], ["F002"])
        self.assertIn("scope 충돌", dict(out["excluded"])["F001"])

    def test_이미_끝난_것은_후보가_아니다(self):
        feats = [_feat("F001", scope=["a"], status="done", passes=True)]
        self.assertEqual(parallel.plan_wave(feats)["wave"], [])

    def test_공유_원장을_선언하면_멈춘다(self):
        """
        모든 feature 가 `feature_list.json` 을 건드린다 — status·passes 때문이다.

        그래서 그것을 scope 에 적으면 **모든 feature 가 서로 충돌하고 병렬이 영영 0 건**이
        된다. 조용히 빼 주면 선언과 집행이 갈리므로, 빼지 않고 **이유를 말하며 멈춘다**.
        """
        feats = [_feat("F001", scope=["src/a", "feature_list.json"])]
        out = parallel.plan_wave(feats)
        self.assertEqual(out["wave"], [])
        self.assertIn("공유 원장", dict(out["excluded"])["F001"])

    def test_원장_하위_경로도_같게_본다(self):
        feats = [_feat("F001", scope=[".claude/state/analytics.jsonl"])]
        self.assertIn("공유 원장", dict(parallel.plan_wave(feats)["excluded"])["F001"])

    def test_max_로_wave_를_자른다(self):
        feats = [_feat(f"F00{i}", scope=[f"d{i}"]) for i in range(1, 5)]
        out = parallel.plan_wave(feats, limit=2)
        self.assertEqual(len(out["wave"]), 2)
        self.assertIn("다음 wave", dict(out["excluded"])["F003"])


class VerifyTest(unittest.TestCase):
    """선언은 사람이 한다 — 사람이 적은 것은 **반드시** 실제와 갈린다."""

    def test_선언_안에_머물면_통과(self):
        feats = [_feat("F001", scope=["src/auth"])]
        out = parallel.verify_scope(feats, ["F001"], ["src/auth/login.py"])
        self.assertEqual(out["escaped"], [])

    def test_선언_밖은_잡는다(self):
        feats = [_feat("F001", scope=["src/auth"])]
        out = parallel.verify_scope(feats, ["F001"], ["src/auth/x.py", "src/billing/y.py"])
        self.assertEqual(out["escaped"], ["src/billing/y.py"])

    def test_형제_디렉토리는_선언_밖이다(self):
        """`src/auth` 를 선언하고 `src/authz` 를 고쳤으면 **이탈**이다."""
        feats = [_feat("F001", scope=["src/auth"])]
        out = parallel.verify_scope(feats, ["F001"], ["src/authz/x.py"])
        self.assertEqual(out["escaped"], ["src/authz/x.py"])

    def test_wave_전체의_합집합으로_본다(self):
        feats = [_feat("F001", scope=["a"]), _feat("F002", scope=["b"])]
        out = parallel.verify_scope(feats, ["F001", "F002"], ["a/x", "b/y"])
        self.assertEqual(out["escaped"], [])

    def test_공유_원장의_변경은_이탈이_아니다(self):
        """
        `feature_list.json` 은 선언 대상이 아니지만 wave 중에 **반드시 바뀐다**.

        이탈로 보고하면 `verify` 는 항상 실패하고, 항상 실패하는 게이트는 꺼진다.
        """
        feats = [_feat("F001", scope=["src/a"])]
        out = parallel.verify_scope(
            feats, ["F001"],
            ["src/a/x.py", "feature_list.json", ".claude/state/analytics.jsonl"])
        self.assertEqual(out["escaped"], [])

    def test_scope_미선언은_판정_불가로_구별된다(self):
        """'통과' 도 '위반' 도 아니다 — 판정할 기준 자체가 없다."""
        feats = [_feat("F001")]
        out = parallel.verify_scope(feats, ["F001"], ["anything"])
        self.assertEqual(out["no_scope"], ["F001"])


class ChangedFilesTest(unittest.TestCase):
    """새 파일을 못 보는 검증은 **가장 흔한 이탈**을 놓친다."""

    def test_추적되지_않는_새_파일도_변경으로_센다(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "init",
                            "--no-gpg-sign"], cwd=root, check=True,
                           env={"PATH": "/usr/bin:/bin", "HOME": tmp,
                                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
            (root / "newfile.py").write_text("x = 1\n", encoding="utf-8")
            self.assertIn("newfile.py", parallel.changed_files(root))


class ExitCodeTest(unittest.TestCase):
    """
    종료 코드를 **세 갈래**로 읽는다.

    0 이 아닌 것을 전부 '병렬할 것 없음' 으로 읽으면, 도구를 망가뜨린 커밋이 곧
    '병렬 안 함' 으로 둔갑한다. 이 리포가 `plan_lint targets` 에서 실측한 모양이다.
    """

    def _run(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(_TOOL), *args],
                              cwd=str(cwd or _PROJECT_ROOT),
                              capture_output=True, text=True)

    def test_self_는_0_으로_끝난다(self):
        self.assertEqual(self._run("self").returncode, 0)

    def test_병렬할_것이_없으면_2_다(self):
        """2 는 '정상이지만 할 것이 없다' 이고, 1(오류)과 구별돼야 한다."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "feature_list.json").write_text(
                json.dumps([_feat("F001")], ensure_ascii=False), encoding="utf-8")
            res = subprocess.run(
                [sys.executable, "-c",
                 f"import sys; sys.path.insert(0, {str(_TOOL.parent)!r}); "
                 "import parallel, pathlib; "
                 f"parallel._FEATURE_LIST = pathlib.Path({str(root / 'feature_list.json')!r}); "
                 "sys.exit(parallel.main(['plan']))"],
                capture_output=True, text=True)
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)

    def test_feature_list_가_깨지면_1_이다(self):
        """'읽지 못했다' 를 '할 것이 없다' 로 읽으면 고장이 건너뜀이 된다."""
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "feature_list.json"
            bad.write_text("{ not json", encoding="utf-8")
            res = subprocess.run(
                [sys.executable, "-c",
                 f"import sys; sys.path.insert(0, {str(_TOOL.parent)!r}); "
                 "import parallel, pathlib; "
                 f"parallel._FEATURE_LIST = pathlib.Path({str(bad)!r}); "
                 "sys.exit(parallel.main(['plan']))"],
                capture_output=True, text=True)
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)


class WiringTest(unittest.TestCase):
    """
    **선언만 하고 배선이 없으면 게이트가 아니다.**

    이 리포에서 `regenerate-index` 는 네 문서에 인용돼 있고 호출은 0건이며 그래서
    `docs/index.md` 가 6개월 낡았다. 같은 일이 여기서 일어나지 않게 못박는다.
    """

    def test_커맨드_문서가_도구를_실제로_부른다(self):
        self.assertTrue(_COMMAND.exists(), "parallel 커맨드 문서가 없다")
        text = _COMMAND.read_text(encoding="utf-8")
        for call in ("parallel.py plan", "parallel.py verify"):
            with self.subTest(호출=call):
                self.assertIn(call, text,
                              f"커맨드 문서가 `{call}` 을 부르지 않는다 — "
                              "부르지 않는 도구는 낡는다")

    def test_커맨드_문서가_sub_agent_의_커밋을_금지한다(self):
        """
        같은 워크트리 병렬에서 **커밋은 직렬**이어야 한다.

        여러 에이전트가 동시에 `git add`/`commit` 하면 인덱스를 두고 경합하고,
        한쪽의 스테이징이 다른 쪽 커밋에 딸려 들어간다. 그러면 feature 별 커밋이라는
        전제가 깨지고 되돌리기가 불가능해진다.
        """
        text = _COMMAND.read_text(encoding="utf-8")
        self.assertIn("커밋", text)
        self.assertRegex(
            text, r"sub-agent (는|은).{0,40}커밋",
            "커맨드 문서에 'sub-agent 는 커밋하지 않는다' 규칙이 없다")

    def test_직렬_규정이_병렬_예외를_밝힌다(self):
        """
        `CLAUDE.md` 의 '한 세션에서 여러 기능 동시 구현 금지' 가 그대로 남아 있으면
        이 커맨드는 **루트 지침을 어기는 커맨드**가 된다. 둘 중 하나는 고쳐야 한다.
        """
        text = (_PROJECT_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("동시 구현", text)
        line = next(l for l in text.splitlines() if "동시 구현" in l)
        self.assertIn("parallel", line.lower() + text[text.index(line):text.index(line) + 400],
                      "CLAUDE.md 의 직렬 규정이 병렬 예외를 가리키지 않는다")


if __name__ == "__main__":
    unittest.main()
