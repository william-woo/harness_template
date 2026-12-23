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
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_PROJECT_ROOT / ".claude" / "bin"))

import parallel  # noqa: E402

_TOOL = _PROJECT_ROOT / ".claude" / "bin" / "parallel.py"
_COMMAND = _PROJECT_ROOT / ".claude" / "commands" / "parallel.md"
_PLANNER = _PROJECT_ROOT / ".claude" / "agents" / "planner.md"

_GIT_ENV_BASE = {"PATH": "/usr/bin:/bin",
                 "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _feat(fid, *, scope=None, deps=None, status="todo", passes=False,
          priority="medium") -> dict:
    """테스트용 feature 한 건. 실제 스키마의 필수 필드만 채운다."""
    f = {"id": fid, "title": f"{fid} 제목", "status": status, "passes": passes,
         "priority": priority, "dependencies": deps or []}
    if scope is not None:
        f["scope"] = scope
    return f


def _git(root: Path, *args: str) -> None:
    """임시 리포에서 git 을 돌린다 — 신원은 env 로 준다 (전역 설정에 기대지 않는다)."""
    subprocess.run(["git", *args], cwd=root, check=True,
                   capture_output=True, text=True,
                   env={**_GIT_ENV_BASE, "HOME": str(root)})


def _sandbox(root: Path, features: list, *, git: str = "commit") -> Path:
    """
    `parallel.py` **사본을 둔 임시 리포**를 만들고 그 사본의 경로를 돌려준다.

    도구는 `feature_list.json` 과 리포 루트를 `parents[2]` 로 **고정**해서 찾는다.
    모듈 속성을 바꿔치기하면 CLI 가 실제로 쓰는 경로 해석이 관측에서 빠지므로,
    주입하는 대신 그 배치를 그대로 만든다.

    Args:
        root: 임시 디렉토리.
        features: 넣을 feature 목록.
        git: "commit" = 리포 + 초기 커밋 / "init" = 커밋 없는 리포
             (`git diff HEAD` 가 실패한다) / "none" = git 리포가 아니다.

    Returns:
        Path: 사본 도구의 경로.
    """
    (root / ".claude" / "bin").mkdir(parents=True, exist_ok=True)
    tool = root / ".claude" / "bin" / "parallel.py"
    shutil.copy(_TOOL, tool)
    (root / "feature_list.json").write_text(
        json.dumps(features, ensure_ascii=False), encoding="utf-8")
    if git != "none":
        _git(root, "init", "-q")
    if git == "commit":
        # 도구 사본까지 커밋해 둔다 — 안 그러면 **도구 자신**이 미추적 신규로 잡혀
        # 모든 verify 가 이탈로 끝난다 (관측하려는 것과 무관한 이유로).
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "init", "--no-gpg-sign")
    return tool


def _run_tool(tool: Path, *args: str) -> subprocess.CompletedProcess:
    """사본 도구를 **CLI 로** 태운다 — 종료 코드는 함수 반환값이 아니라 여기서 난다."""
    return subprocess.run([sys.executable, str(tool), *args],
                          cwd=str(tool.parents[2]), capture_output=True, text=True)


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

    def test_접두사_술어는_한_곳에서만_정해진다(self):
        """
        충돌·원장·이탈 판정이 **같은 함수** 하나를 쓴다.

        전 판에서는 같은 술어가 세 곳(`scopes_conflict`·원장 검사 인라인·`covered`)에
        따로 적혀 있었다. 같은 사실의 사본이 둘 이상이면 반드시 갈리고, 갈린 날부터
        `plan` 이 뺀 것을 `verify` 가 통과시킨다.
        """
        self.assertTrue(parallel.path_under("src/auth/login.py", "src/auth"))
        self.assertTrue(parallel.path_under("src/auth", "src/auth"))
        self.assertFalse(parallel.path_under("src/authz/x.py", "src/auth"))
        self.assertFalse(parallel.path_under("src", "src/auth"))   # 조상은 '아래' 가 아니다


class ScopeSyntaxTest(unittest.TestCase):
    """
    **허용 문법을 닫는다** — 정규형이 아닌 선언은 받지 않는다.

    정규형이 아닌 접두사는 어떤 파일과도 매칭되지 않고, 그래서 "아무와도 겹치지
    않는다" 로 읽힌다. 그 방향이 **과대 병렬**이다. 그중 `.` 이 가장 위험한데,
    `planner.md` 가 "넓게 적어라" 고 지시하므로 **지시를 따른 자연스러운 선언**이기
    때문이다 — 안전 장치가 막아야 할 것을 못 막으면 존재 이유가 없다.

    인스턴스를 하나씩 정규화하지 않고 문법을 닫은 이유: 정규화는 다음 표기에서 또
    뚫리지만 문법은 **열거가 끝난다**. 아래 목록이 그 열거다.
    """

    def test_문법_오류는_한_함수가_정한다(self):
        """허용 문법의 정의는 `scope_syntax_error` **하나**다."""
        self.assertIsNone(parallel.scope_syntax_error("src/a.py"))
        self.assertIsNotNone(parallel.scope_syntax_error("."))

    def test_리포_전체를_가리키는_선언은_거부한다(self):
        """`.` 과 `./` — 겹치지 않는다고 읽히는 가장 흔한 '넓은' 선언."""
        for entry in (".", "./", "", "   "):
            with self.subTest(선언=entry):
                self.assertIsNotNone(parallel.scope_syntax_error(entry))

    def test_정규형이_아닌_세그먼트는_거부한다(self):
        for entry in ("a//b.py", "a/./b.py", "a/../a/b.py", "../a/b.py", "a/.."):
            with self.subTest(선언=entry):
                self.assertIsNotNone(parallel.scope_syntax_error(entry))

    def test_리포_루트_밖을_가리키는_선언은_거부한다(self):
        for entry in ("/home/x/src/a.py", "/", "~/src/a.py", "~"):
            with self.subTest(선언=entry):
                self.assertIsNotNone(parallel.scope_syntax_error(entry))

    def test_역슬래시_구분자는_거부한다(self):
        self.assertIsNotNone(parallel.scope_syntax_error(r"a\b.py"))

    def test_glob_메타문자는_거부한다(self):
        """scope 는 패턴이 아니다 — glob 끼리의 겹침 판정은 조용한 오답을 낸다."""
        for entry in ("src/*.py", "src/**", "src/a?.py", "src/[ab].py"):
            with self.subTest(선언=entry):
                self.assertIsNotNone(parallel.scope_syntax_error(entry))

    def test_문자열이_아닌_항목은_거부한다(self):
        """
        전 판은 `isinstance(s, str)` 로 **조용히 버렸다** — `["a", 5, None]` 이
        `["a"]` 가 된다. 선언이 좁아지는 것은 과대 병렬 방향이다.
        """
        for entry in (5, None, True, ["a"], {"path": "a"}):
            with self.subTest(선언=entry):
                self.assertIsNotNone(parallel.scope_syntax_error(entry))

    def test_정규형_상대경로는_통과한다(self):
        """거부 목록이 넓어져 **정상 선언까지 막으면** 도구가 쓸모없어진다."""
        for entry in ("src/a.py", "./src/auth/", "  src/auth  ", ".claude/bin/x.py",
                      "./.claude/bin/", ".github/workflows", "docs/adr", "a-b_c.1/d"):
            with self.subTest(선언=entry):
                self.assertIsNone(parallel.scope_syntax_error(entry),
                                  parallel.scope_syntax_error(entry))

    def test_오류_항목은_버리지_않고_사유로_올린다(self):
        out = parallel.scope_of(_feat("F001", scope=["src/a", ".", 5]))
        self.assertEqual(out["scope"], ["src/a"])
        self.assertEqual(len(out["errors"]), 2)

    def test_scope_가_목록이_아니면_오류다(self):
        self.assertTrue(parallel.scope_of(_feat("F001", scope="src/a"))["errors"])

    def test_선언이_없는_것은_오류가_아니다(self):
        """'안 적었다' 는 '틀리게 적었다' 와 다르다 — 사람이 할 일이 다르다."""
        out = parallel.scope_of(_feat("F001"))
        self.assertEqual(out, {"scope": [], "errors": []})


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

    def test_정규형이_아닌_scope_는_병렬에서_뺀다(self):
        """
        **과대 병렬 방향의 조용한 오답**을 막는다.

        전 판에서 `scope: ["."]` 와 `scope: ["src/a.py"]` 는 "겹치지 않는다" 로 읽혀
        둘이 한 wave 에 들어갔다. `.` 은 리포 전체인데도 어떤 경로와도 접두사가
        맞지 않기 때문이다. `planner.md` 가 "넓게 적어라" 고 지시하므로 이것은
        **지시를 따른 자연스러운 선언**이고, 그래서 더 위험하다.
        """
        for bad in (".", "./", "a/./b.py", "a//b.py", "a/../a/b.py",
                    "/abs/a.py", r"a\b.py", "src/*.py", "src/**"):
            with self.subTest(선언=bad):
                feats = [_feat("F001", scope=[bad], priority="high"),
                         _feat("F002", scope=["src/a.py"], priority="high")]
                out = parallel.plan_wave(feats)
                self.assertEqual([f["id"] for f in out["wave"]], ["F002"])
                self.assertIn("scope 형식 오류", dict(out["excluded"])["F001"])

    def test_형식_오류는_미선언과_사유가_구별된다(self):
        """방향은 같은 fail-closed 지만, 사람이 할 일이 다르다 — 사유를 섞지 않는다."""
        feats = [_feat("F001", scope=["."]), _feat("F002")]
        reasons = dict(parallel.plan_wave(feats)["excluded"])
        self.assertIn("scope 형식 오류", reasons["F001"])
        self.assertIn("scope 미선언", reasons["F002"])
        self.assertNotIn("미선언", reasons["F001"])

    def test_선언의_일부만_틀려도_멈춘다(self):
        """
        틀린 항목만 조용히 버리면 **선언이 좁아진다** — 그게 과대 병렬이다.

        `["src/a", "."]` 를 `["src/a"]` 로 읽으면 사람은 리포 전체를 잡았다고 믿는데
        기계는 `src/a` 만 본다. 둘이 갈린 채로 wave 가 돈다.
        """
        feats = [_feat("F001", scope=["src/a", "."], priority="high"),
                 _feat("F002", scope=["src/b"], priority="high")]
        out = parallel.plan_wave(feats)
        self.assertEqual([f["id"] for f in out["wave"]], ["F002"])
        self.assertIn("scope 형식 오류", dict(out["excluded"])["F001"])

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

    def test_형식이_틀린_선언은_verify_도_판정하지_않는다(self):
        """
        `plan` 과 **같은 문법**을 쓴다.

        한쪽만 닫으면 `plan` 이 뺀 선언을 `verify` 가 믿고 통과시킨다 — 집행이
        선언보다 느슨하면 집행이 아니다.
        """
        feats = [_feat("F001", scope=["."])]
        out = parallel.verify_scope(feats, ["F001"], ["anything"])
        self.assertEqual([fid for fid, _ in out["bad_scope"]], ["F001"])
        self.assertEqual(out["no_scope"], [])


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


class GitFailureTest(unittest.TestCase):
    """
    **범위를 구하지 못한 것은 '변경 0 건' 이 아니다.**

    전 판은 `if res.returncode == 0:` 로 실패를 건너뛰었다. 그래서 git 이 아닌 곳에서도,
    커밋이 없는 리포에서도 `verify` 가 `실제 변경 0 건 / ✓ 선언 안에 머물렀다` 로 끝났다.
    모름을 0 으로 읽으면 게이트는 **어디서 돌려도 초록**이고, 초록인 게이트는 없는
    게이트보다 나쁘다 — 목록에 남아 "지키고 있다" 고 말한다.

    두 git 명령 **각각**에 테스트를 둔다. 한쪽만 보면 나머지 한쪽의 실패가 그대로 0 건이다.
    """

    def test_git_리포가_아니면_모름을_올린다(self):
        """`git diff HEAD` 쪽 — 실패가 '변경 없음' 으로 둔갑하던 자리."""
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(parallel.GitError) as caught:
                parallel.changed_files(Path(tmp))
        self.assertIn("diff", str(caught.exception))

    def test_커밋이_없는_리포도_모름을_올린다(self):
        """
        `git diff --name-only HEAD` 는 HEAD 가 없으면 실패한다.

        그 상태에서 scope 밖 파일을 `git add` 하면 그것은 미추적도 아니어서
        `ls-files --others` 에도 안 잡힌다 — **보고에서 통째로 빠진다.**
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _git(root, "init", "-q")
            (root / "outside.py").write_text("x = 1\n", encoding="utf-8")
            _git(root, "add", "outside.py")
            with self.assertRaises(parallel.GitError) as caught:
                parallel.changed_files(root)
        self.assertIn("diff", str(caught.exception))

    def test_새_파일_조회가_실패해도_모름을_올린다(self):
        """
        `git ls-files --others` 쪽 — 이쪽만 실패하는 상황을 만들어 본다.

        첫 명령이 성공하므로, 실패 검사를 첫 명령에만 달면 여기서 죽는다.
        """
        real_run = subprocess.run

        def only_ls_files_fails(args, **kwargs):
            if "ls-files" in args:
                return subprocess.CompletedProcess(args, 128, "", "fatal: 조회 실패")
            return real_run(args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _git(root, "init", "-q")
            _git(root, "commit", "-q", "--allow-empty", "-m", "init", "--no-gpg-sign")
            with mock.patch.object(parallel.subprocess, "run", only_ls_files_fails):
                with self.assertRaises(parallel.GitError) as caught:
                    parallel.changed_files(root)
        self.assertIn("ls-files", str(caught.exception))

    def test_self_점검이_git_실패를_본다(self):
        """
        전 판의 점검은 `isinstance(changed_files(), list)` 였다.

        실패해도 빈 목록이 돌아왔으므로 **git 이 없는 곳에서도 ✓** 였다 —
        실패를 못 보는 점검은 점검이 아니다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            tool = _sandbox(Path(tmp), [_feat("F001", scope=["src/a"])], git="none")
            res = _run_tool(tool, "self")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("✗", res.stdout)


class VerifyCliTest(unittest.TestCase):
    """
    **집행 지점은 dict 가 아니라 CLI 다.**

    전 판의 관측은 `verify_scope()` 의 반환값만 봤다. 그래서 `_cmd_verify` 의
    `return 1`(이탈) → `return 0`, `return 2`(미선언) → `return 0` 두 변이가 **전부
    통과**했다. 판정은 맞는데 그 판정으로 아무 일도 안 일어나는 상태를 아무도 못 봤다.
    """

    def test_verify_CLI_는_선언_안이면_0_이다(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = _sandbox(root, [_feat("F001", scope=["src/a"])])
            (root / "src" / "a").mkdir(parents=True)
            (root / "src" / "a" / "x.py").write_text("x = 1\n", encoding="utf-8")
            res = _run_tool(tool, "verify", "F001")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_verify_CLI_는_미선언이면_2_다(self):
        """2 는 '판정 불가' 다 — 0(통과)으로 읽으면 선언 없는 작업이 전부 통과한다."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = _sandbox(root, [_feat("F001")])
            (root / "anything.py").write_text("x = 1\n", encoding="utf-8")
            res = _run_tool(tool, "verify", "F001")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)

    def test_verify_CLI_는_이탈이면_1_이다(self):
        """이것이 집행의 전부다 — 1 이 아니면 이탈을 발견하고도 통과시킨다."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = _sandbox(root, [_feat("F001", scope=["src/a"])])
            (root / "other").mkdir()
            (root / "other" / "y.py").write_text("x = 1\n", encoding="utf-8")
            res = _run_tool(tool, "verify", "F001")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("other/y.py", res.stdout)

    def test_verify_CLI_는_모르는_ID_면_1_이다(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = _sandbox(Path(tmp), [_feat("F001", scope=["src/a"])])
            res = _run_tool(tool, "verify", "F999")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)

    def test_verify_CLI_는_git_조회가_실패하면_2_다(self):
        """
        git 리포가 아니면 **판정 불가**지 통과가 아니다.

        전 판에서는 같은 자리가 `실제 변경 0 건 / ✓ 선언 안에 머물렀다`, exit 0 이었다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            tool = _sandbox(Path(tmp), [_feat("F001", scope=["src/a"])], git="none")
            res = _run_tool(tool, "verify", "F001")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertNotIn("✓", res.stdout)

    def test_verify_CLI_는_형식_오류면_2_다(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = _sandbox(Path(tmp), [_feat("F001", scope=["."])])
            res = _run_tool(tool, "verify", "F001")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)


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


class ArgumentErrorTest(unittest.TestCase):
    """
    **인자가 틀린 것은 2 가 아니다.**

    `CLAUDE.md` 의 세션 체크리스트는 "exit 2 면 병렬할 것이 없다는 뜻이고 정상" 이라고
    읽으라 **지시**한다. argparse 의 기본 2 를 그대로 두면 오타 서브커맨드와 잘못된
    플래그가 '정상' 으로 읽힌다 — 호출이 틀렸는데 아무도 모른다.

    닫지 못한 것: **도구 파일 자체가 없으면** 인터프리터가 2 로 끝난다. 도구 안에서는
    고칠 수 없어 모듈 docstring·`parallel.md`·ADR-027 에 한계로 적었다.
    """

    def _run(self, *args):
        return subprocess.run([sys.executable, str(_TOOL), *args],
                              cwd=str(_PROJECT_ROOT), capture_output=True, text=True)

    def test_모르는_서브커맨드는_1_이다(self):
        self.assertEqual(self._run("plna").returncode, 1)

    def test_모르는_플래그는_1_이다(self):
        """하위 파서도 같은 규칙을 물려받는지 본다 (`plan --bogus` 는 하위 파서가 낸다)."""
        self.assertEqual(self._run("plan", "--bogus").returncode, 1)

    def test_서브커맨드가_없으면_1_이다(self):
        self.assertEqual(self._run().returncode, 1)

    def test_verify_에_ID_가_없으면_1_이다(self):
        self.assertEqual(self._run("verify").returncode, 1)


class SchemaErrorTest(unittest.TestCase):
    """
    스키마가 틀렸을 때 **raw traceback 대신 무엇이 틀렸는지**를 말한다.

    종료 코드는 어느 쪽이든 1 이라 방향은 안전하다. 바꾸는 것은 사람이 고칠 수 있는가다.
    """

    def _load(self, payload: str):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "feature_list.json"
            bad.write_text(payload, encoding="utf-8")
            return parallel.load_features(bad)

    def test_항목이_객체가_아니면_문맥과_함께_멈춘다(self):
        with self.assertRaises(parallel.FeatureListError) as caught:
            self._load('["F001", {"id": "F002"}]')
        self.assertIn("0", str(caught.exception))

    def test_최상위가_목록이_아니면_멈춘다(self):
        with self.assertRaises(parallel.FeatureListError):
            self._load('{"features": []}')

    def test_dependencies_가_목록이_아니면_문맥과_함께_멈춘다(self):
        feats = [{"id": "F001", "status": "todo", "passes": False,
                  "priority": "high", "dependencies": "F000", "scope": ["a"]}]
        with self.assertRaises(parallel.FeatureListError) as caught:
            parallel.plan_wave(feats)
        self.assertIn("F001", str(caught.exception))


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

    def test_planner_가_scope_를_적는_주체로_지정된다(self):
        """
        AC6 는 배선 **셋**(커맨드·CLAUDE.md·planner)을 테스트가 지킨다고 적었는데,
        전 판의 관측에는 `planner` 를 보는 단언이 **0건**이었다.

        `scope` 를 적는 주체가 지정되지 않으면 아무도 안 적고, 아무도 안 적으면
        `plan` 은 영영 'scope 미선언' 만 출력한다 — 기능이 있는데 영영 안 도는 상태다.
        """
        self.assertTrue(_PLANNER.exists(), "planner.md 가 없다")
        text = _PLANNER.read_text(encoding="utf-8")
        self.assertIn('"scope"', text,
                      "planner.md 의 feature 스키마에 scope 필드가 없다 — "
                      "적는 주체가 형식을 모르면 적을 수 없다")
        self.assertIn("parallel", text,
                      "planner.md 가 scope 의 소비자(/project:parallel)를 가리키지 않는다 — "
                      "왜 적는지 모르면 적지 않는다")


if __name__ == "__main__":
    unittest.main()
