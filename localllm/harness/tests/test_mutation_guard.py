"""변이 가드 자신의 회귀 테스트 (F039).

## 왜 이 파일이 따로 있나

`mutation_guard.py` 는 `lint.py` 를 변이한다. **자기 자신은 변이하지 않는다.**
그래서 이 도구의 동작은 변이로 관측되지 않고, 관측되지 않는 동작은 F039 가
막으려는 바로 그것이다. 2026-11-20 QA 가 그 틈에서 두 결함을 찾았다:

| AC | 결함 | 실측 |
|---|---|---|
| 8 | 둘째 인자가 `ast.Name` 일 때만 라벨로 봐서 **삼항이 통째로 누락** | 3-C Atlassian 가드 판정 2건이 67 지점에 없었고, 그 자리에 테스트 없는 BLOCK 을 넣어도 `생존 0` exit 0 |
| 9 | 변경 귀속이 **함수 단위**라 레거시 생존이 게이트로 유입 | 주석 한 줄만 넣어도 `대상 26 · 생존 26`, exit 1 |

둘 다 출력 문구가 거짓이 되는 종류다 — "모든 판정이 관측된다" 가 관측하지 않은
지점을 두고 나온다. 그래서 수정에 테스트를 동반한다.
"""
from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def _load_guard():
    spec = importlib.util.spec_from_file_location(
        "_mg_under_test", _ROOT / "tests" / "mutation_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mg = _load_guard()

#: 판정 지점 도출의 입력. 실제 `lint.py` 가 쓰는 형태만 모았다.
_SRC = textwrap.dedent('''\
    BLOCK, CONCERN, PASS, INFO = "BLOCK", "CONCERN", "PASS", "INFO"


    def _issue(checker, label, item, msg):
        return (checker, label, item, msg)


    def gated(checker):
        out = [_issue(checker, BLOCK, "a", "단순 라벨")]
        out.append(_issue(checker, PASS if checker else BLOCK, "b", "삼항"))
        out.append(_issue(checker, BLOCK if checker else CONCERN, "c", "라벨 둘"))
        out.append(_issue(checker, PASS, "d", "라벨 아님"))
        lab = BLOCK
        out.append(_issue(checker, lab, "e", "변수에 담김 — 못 본다"))
        return out


    def ungated(checker):
        return [_issue(checker, BLOCK, "f", "폐포 밖")]
    ''')


class JudgementSiteDerivationTest(unittest.TestCase):
    """AC1·AC8 — 무엇을 판정 지점으로 **보는가**."""

    def setUp(self):
        self.sites = mg.judgement_sites(_SRC, {"gated"})

    def _labels_for(self, item_hint: str) -> list:
        """해당 줄에 있는 지점들의 라벨. 줄은 소스에서 찾는다 (리터럴 금지)."""
        lineno = next(i for i, l in enumerate(_SRC.splitlines(), 1)
                      if item_hint in l)
        return [s["label"] for s in self.sites if s["line"] == lineno]

    def test_단순_라벨을_잡는다(self):
        self.assertEqual(self._labels_for('"단순 라벨"'), ["BLOCK"])

    def test_삼항_안의_라벨을_잡는다(self):
        """**AC8 의 핵심.** 이걸 놓쳐서 3-C Atlassian 가드 판정 2건이 빠져 있었다."""
        self.assertEqual(self._labels_for('"삼항"'), ["BLOCK"],
                         "삼항 안의 라벨이 도출되지 않았다 — 그 자리의 "
                         "테스트 없는 BLOCK 이 '생존 0' 으로 통과한다")

    def test_한_식에_라벨이_둘이면_둘_다_독립_지점이다(self):
        self.assertEqual(sorted(self._labels_for('"라벨 둘"')), ["BLOCK", "CONCERN"])

    def test_라벨이_아닌_인자는_지점이_아니다(self):
        self.assertEqual(self._labels_for('"라벨 아님"'), [],
                         "PASS 는 판정 지점이 아니다")

    def test_폐포_밖_함수는_제외된다(self):
        """`allowed` 가 게이트 검사기의 호출 폐포다 — 밖은 게이트가 아니다."""
        self.assertEqual(self._labels_for('"폐포 밖"'), [])
        self.assertTrue(all(s["fn"] == "gated" for s in self.sites))

    def test_실제_lint_py_에서_삼항_판정이_도출된다(self):
        """합성 소스만 보면 실물에서 깨져도 모른다 — 실제 `lint.py` 로도 본다."""
        src = (_ROOT / ".claude" / "bin" / "lint.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        ternary = {lab.lineno
                   for n in ast.walk(tree)
                   if isinstance(n, ast.Call)
                   and getattr(n.func, "id", "") == "_issue" and len(n.args) >= 2
                   and not isinstance(n.args[1], ast.Name)
                   for lab in ast.walk(n.args[1])
                   if isinstance(lab, ast.Name) and lab.id in ("BLOCK", "CONCERN")}
        if not ternary:
            self.skipTest("현재 lint.py 에 삼항 판정이 없다")
        funcs = mg._functions(tree)
        mod = mg._load(_ROOT / mg._LINT_REL)
        entries = {mod._CHECKERS[c][1].__name__
                   for c in mod._GATE_CHECKERS if c in mod._CHECKERS}
        got = {s["line"] for s in mg.judgement_sites(
            src, mg._forward_closure(funcs, entries))}
        self.assertTrue(ternary <= got,
                        f"실물의 삼항 판정 {sorted(ternary - got)} 가 도출에서 빠졌다")


class MutationOperatorTest(unittest.TestCase):
    """AC2 — 연산자는 라벨 **하나만** 바꾸고 문법을 깨지 않는다."""

    def test_삼항_라벨만_치환되고_나머지는_그대로다(self):
        site = next(s for s in mg.judgement_sites(_SRC, {"gated"})
                    if "삼항" in _SRC.splitlines()[s["line"] - 1])
        out = mg.apply_mutation(_SRC, site)
        line = out.splitlines()[site["line"] - 1]
        self.assertIn("PASS if checker else INFO", line)
        ast.parse(out)

    def test_모든_지점이_문법을_유지한다(self):
        for site in mg.judgement_sites(_SRC, {"gated"}):
            with self.subTest(line=site["line"], label=site["label"]):
                ast.parse(mg.apply_mutation(_SRC, site))

    def test_오프셋이_어긋나면_조용히_넘어가지_않는다(self):
        """잘못된 자리를 치환하면 거짓 kill 이 난다 — 티 나게 죽어야 한다."""
        site = dict(mg.judgement_sites(_SRC, {"gated"})[0])
        site["col"] += 1
        with self.assertRaises(AssertionError):
            mg.apply_mutation(_SRC, site)


class ChangeScopeTest(unittest.TestCase):
    """AC9 — 게이트는 **바뀐 줄** 위의 판정만 본다."""

    SITES = [
        {"fn": "touched", "line": 10, "label": "BLOCK"},   # 바뀐 줄 위 — 게이트
        {"fn": "touched", "line": 20, "label": "BLOCK"},   # 같은 함수, 줄은 그대로
        {"fn": "caller", "line": 50, "label": "CONCERN"},  # 영향 범위, 줄은 그대로
        {"fn": "unrelated", "line": 90, "label": "BLOCK"},
    ]

    def test_레거시_생존은_게이트에_들어오지_않는다(self):
        """함수 단위로 잡던 판은 주석 한 줄에도 `대상 26 · 생존 26` 이었다."""
        targets, nearby = mg.split_scope(self.SITES, {10, 11},
                                         {"touched", "caller"})
        self.assertEqual([s["line"] for s in targets], [10])
        self.assertEqual(sorted(s["line"] for s in nearby), [20, 50])

    def test_닿지_않는_함수는_참고에도_없다(self):
        _, nearby = mg.split_scope(self.SITES, {10}, {"touched", "caller"})
        self.assertNotIn(90, [s["line"] for s in nearby])

    def test_바뀐_줄이_없으면_대상이_0이다(self):
        targets, _ = mg.split_scope(self.SITES, set(), {"touched"})
        self.assertEqual(targets, [])

    def test_게이트에_새로_들어온_함수는_줄이_그대로여도_대상이다(self):
        """QA 2026-11-20 반례 1. `_GATE_CHECKERS` 에 검사기 한 줄을 더하면 판정
        지점이 69 → 75 로 늘지만 라벨 줄은 하나도 안 바뀐다. 줄만 보면
        `대상 0 — 이 변경은 게이트 검사기의 판정에 닿지 않는다` 가 찍히고 그건
        거짓이다 — 테스트 없는 판정 6건이 그대로 게이트가 된다."""
        targets, nearby = mg.split_scope(self.SITES, set(), set(),
                                         entered={"unrelated"})
        self.assertEqual([s["line"] for s in targets], [90],
                         "게이트 승격이 대상에 들어오지 않았다")
        self.assertEqual(nearby, [])

    def test_승격과_줄변경이_겹쳐도_중복되지_않는다(self):
        targets, nearby = mg.split_scope(self.SITES, {10}, {"touched"},
                                         entered={"touched"})
        self.assertEqual(sorted(s["line"] for s in targets), [10, 20])
        self.assertEqual(nearby, [], "대상이 참고에 또 세어졌다")


class VerdictTest(unittest.TestCase):
    """AC9 — 측정(`--all`)은 exit code 를 좌우하지 않는다."""

    def test_게이트_범위의_생존은_exit_1(self):
        self.assertEqual(mg.verdict(1, measure_only=False), 1)

    def test_게이트_범위에_생존이_없으면_exit_0(self):
        self.assertEqual(mg.verdict(0, measure_only=False), 0)

    def test_전수_측정은_생존이_있어도_exit_0(self):
        """QA 2026-11-20: `--all` 이 `67 변이 · 생존 41` 에 exit 1 이었다.
        레거시 부채가 게이트가 되면 그 수치가 장부가 된다."""
        self.assertEqual(mg.verdict(41, measure_only=True), 0,
                         "전수 측정이 게이트로 동작한다 — AC9 위반")


class ChangedLinesTest(unittest.TestCase):
    """AC9 — git 에서 매번 다시 계산한다 (저장하지 않는다)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        (self.repo / ".claude" / "bin").mkdir(parents=True)
        self.f = self.repo / mg._LINT_REL
        for cmd in (["init", "-q"], ["config", "user.email", "t@t"],
                    ["config", "user.name", "t"]):
            subprocess.run(["git", *cmd], cwd=self.repo, check=True,
                           capture_output=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _commit(self, body: str, msg: str) -> str:
        self.f.write_text(body, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", msg], cwd=self.repo,
                       check=True, capture_output=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo,
                              capture_output=True, text=True).stdout.strip()

    def test_바뀐_줄만_나온다(self):
        base = self._commit("a\nb\nc\nd\n", "base")
        self._commit("a\nB2\nc\nd\n", "두번째 줄만")
        self.assertEqual(mg.changed_lines(self.repo, base), {2})

    def test_추가된_줄_범위를_센다(self):
        base = self._commit("a\nb\n", "base")
        self._commit("a\nx\ny\nz\nb\n", "세 줄 삽입")
        self.assertEqual(mg.changed_lines(self.repo, base), {2, 3, 4})

    def test_커밋하지_않은_수정도_범위에_든다(self):
        """판정 지점은 **작업 트리** 소스에서 뽑는다. HEAD 와 비교하면 기준이
        둘로 갈려 엉뚱한 줄이 범위에 든다."""
        base = self._commit("a\nb\nc\n", "base")
        self.f.write_text("a\nb\nCHANGED\n", encoding="utf-8")
        self.assertEqual(mg.changed_lines(self.repo, base), {3},
                         "커밋되지 않은 수정이 범위에서 빠졌다")

    def test_변경이_없으면_빈_집합이다(self):
        base = self._commit("a\nb\n", "base")
        self.assertEqual(mg.changed_lines(self.repo, base), set())

    def _with_git_env(self, **cfg):
        """git 설정을 환경변수로 주입한다 — 사용자 전역 설정을 흉내 낸다."""
        env = {}
        for i, (k, v) in enumerate(cfg.items()):
            env[f"GIT_CONFIG_KEY_{i}"] = k.replace("__", ".")
            env[f"GIT_CONFIG_VALUE_{i}"] = v
        env["GIT_CONFIG_COUNT"] = str(len(cfg))
        return unittest.mock.patch.dict(os.environ, env)

    def test_외부_diff_도구나_색_설정에도_헝크를_읽는다(self):
        """difftastic 류(`diff.external`)나 `color.ui=always` 는 사용자 전역
        설정에 흔하다. 전자는 `@@` 를 아예 안 내고 후자는 앞에 색 코드를 붙여서,
        헝크가 0 개로 읽히고 게이트가 `대상 0` · exit 0 이 됐다 (QA 4차).
        """
        base = self._commit("a\nb\nc\n", "base")
        self._commit("a\nB2\nc\n", "둘째 줄")
        for cfg in ({"diff__external": "true"}, {"color__ui": "always"},
                    {"color__diff": "always"}):
            with self.subTest(cfg=cfg), self._with_git_env(**cfg):
                self.assertEqual(mg.changed_lines(self.repo, base), {2},
                                 f"{cfg} 에서 헝크를 못 읽었다")
        with self.subTest(cfg="GIT_EXTERNAL_DIFF"), \
                unittest.mock.patch.dict(os.environ, {"GIT_EXTERNAL_DIFF": "true"}):
            self.assertEqual(mg.changed_lines(self.repo, base), {2})

    def test_git_이_실패하면_헝크가_보여도_믿지_않는다(self):
        """returncode 검사와 헝크-0 교차확인은 **겹치지 않는다.**

        bad ref 는 둘 다 잡지만, git 이 0 이 아닌 코드로 끝나면서 헝크를 일부만
        뱉으면 교차확인은 통과한다 (헝크가 0 이 아니므로). 부분 출력을 범위로
        믿으면 나머지 변경이 조용히 게이트 밖이 된다. 가짜 git 으로 그 상황을
        만든다 — 실제 git 으로는 재현할 수 없는 경계다.
        """
        self._commit("a\nb\n", "base")
        fake = self.repo / "fakebin"
        fake.mkdir()
        (fake / "git").write_text("#!/bin/sh\necho '@@ -1 +5,3 @@'\nexit 1\n",
                                  encoding="utf-8")
        (fake / "git").chmod(0o755)
        with unittest.mock.patch.dict(
                os.environ, {"PATH": f"{fake}:{os.environ['PATH']}"}):
            self.assertIsNone(mg.changed_lines(self.repo, "HEAD"),
                              "git 이 실패했는데 부분 출력을 범위로 믿었다")

    def test_파일은_다른데_헝크가_0이면_None_이다(self):
        """교차 확인. 위 넷은 막았지만 **모르는 원인**으로 출력을 못 읽을 수 있다.
        `.gitattributes` 로 바이너리 취급시키면 git 은 성공하고 헝크는 0 이다 —
        그때 빈 집합을 돌려주면 다시 조용히 통과한다."""
        base = self._commit("a\nb\n", "base")
        (self.repo / ".gitattributes").write_text("*.py binary\n", encoding="utf-8")
        self._commit("a\nCHANGED\n", "바이너리 취급")
        self.assertIsNone(mg.changed_lines(self.repo, base),
                          "헝크를 못 읽었는데 '바뀐 줄 0' 으로 보고했다")

    def test_base_를_해석하지_못하면_None_이다(self):
        """**빈 집합과 구별해야 한다.** 빈 집합을 돌려주면 '바뀐 줄 0' 으로 읽혀
        게이트가 `대상 0` · exit 0 으로 조용히 통과한다 — ref 오타 · shallow
        clone · 첫 커밋(기본값 `HEAD~1` 부재)에서 늘 초록이 된다는 뜻이다
        (QA 2026-11-20 3차: `--base HEAD~400` 으로 무테스트 BLOCK 이 통과했다).
        """
        self._commit("a\nb\n", "base")
        for ref in ("nosuchref", "HEAD~400"):
            with self.subTest(ref=ref):
                self.assertIsNone(mg.changed_lines(self.repo, ref),
                                  "범위를 못 구했는데 빈 집합을 돌려줬다")


class FailOpenTest(unittest.TestCase):
    """base 를 못 읽으면 **보고를 거부**한다 — 실제 스크립트를 태운다.

    `changed_lines` 가 None 을 돌려주는 것만으로는 부족하다. `main()` 이 그것을
    받아 거부하는 **배선**이 이 수정의 알맹이이고, 배선은 단위 테스트가 보지 못한다.
    """

    def _run(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(_ROOT / "tests" / "mutation_guard.py"), *args],
            cwd=_ROOT, capture_output=True, text=True, timeout=300,
            env={**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/claude-1000/pycache-fo"})

    def test_없는_ref_는_exit_2_로_거부된다(self):
        r = self._run("--base", "nosuchref-for-test")
        self.assertEqual(r.returncode, 2, f"조용히 통과했다:\n{r.stdout}")
        self.assertIn("해석하지 못했다", r.stdout)
        self.assertNotIn("대상 0 —", r.stdout,
                         "범위를 못 구했는데 '대상 0' 으로 보고했다")

    def test_정상_ref_는_거부되지_않는다(self):
        """음성 대조 — 항상 거부하면 게이트가 아니라 벽이다.

        exit 0 을 요구하지 않는다. 작업 트리에 커밋하지 않은 무테스트 판정이
        있으면 exit 1 이 **정상**이고, 그때 이 테스트가 빨개지면 안 된다
        (QA 4차 비차단 관찰). 거부(2)가 아니라는 것만 본다."""
        r = self._run("--base", "HEAD")
        self.assertIn(r.returncode, (0, 1), f"거부됐다:\n{r.stdout}")
        self.assertNotIn("해석하지 못했다", r.stdout)


class BaseGateClosureTest(unittest.TestCase):
    """게이트 폐포를 `base` 시점으로도 계산한다 — 승격을 보려면 둘이 필요하다."""

    LINT = textwrap.dedent('''\
        BLOCK, CONCERN, PASS = "BLOCK", "CONCERN", "PASS"


        def _issue(checker, label, item, msg):
            return (checker, label, item, msg)


        def helper(checker):
            return [_issue(checker, BLOCK, "x", "헬퍼의 판정")]


        def check_a(checker):
            return helper(checker)


        def check_b(checker):
            return [_issue(checker, CONCERN, "y", "b 의 판정")]


        _CHECKERS = {"A": ("a", check_a), "B": ("b", check_b)}
        _GATE_CHECKERS = %s
        ''')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        (self.repo / ".claude" / "bin").mkdir(parents=True)
        for cmd in (["init", "-q"], ["config", "user.email", "t@t"],
                    ["config", "user.name", "t"]):
            subprocess.run(["git", *cmd], cwd=self.repo, check=True,
                           capture_output=True)
        self.f = self.repo / mg._LINT_REL
        self.base = self._commit('{"A"}')

    def tearDown(self):
        self.tmp.cleanup()

    def _commit(self, gate: str) -> str:
        self.f.write_text(self.LINT % gate, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", gate], cwd=self.repo,
                       check=True, capture_output=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo,
                              capture_output=True, text=True).stdout.strip()

    def _closure_at_base(self):
        with tempfile.TemporaryDirectory() as d:
            return mg.base_gate_closure(self.repo, self.base, Path(d))

    def test_base_시점의_폐포를_읽는다(self):
        """`_issue` 도 모듈 함수이므로 폐포에 든다 — 호출 폐포는 '게이트에서
        닿는 함수 전부' 이지 '검사기만' 이 아니다."""
        self.assertEqual(self._closure_at_base(),
                         {"check_a", "helper", "_issue"})
        self.assertNotIn("check_b", self._closure_at_base(),
                         "게이트가 아닌 검사기가 폐포에 들었다")

    def test_검사기_승격이_차집합으로_드러난다(self):
        """`_GATE_CHECKERS` 에 B 를 더하면 `check_b` 가 새로 게이트가 된다 —
        라벨 줄은 하나도 바뀌지 않았는데도."""
        self._commit('{"A", "B"}')
        now = mg._forward_closure(
            mg._functions(ast.parse(self.f.read_text(encoding="utf-8"))),
            {"check_a", "check_b"})
        self.assertEqual(now - self._closure_at_base(), {"check_b"})

    def test_base_에_파일이_없으면_None_이다(self):
        """없는 ref · 파일 부재는 **안전한** 경우다 — 모든 판정이 새것이고
        diff 가 파일 전체를 추가로 보고하므로 줄 범위가 이미 전부를 덮는다."""
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(
                mg.base_gate_closure(self.repo, "nonexistent-ref", Path(d)))

    def test_파일은_있는데_분석하지_못하면_거부한다(self):
        """경고만 내고 진행하면 승격을 판별하지 못한 채 통과한다 — "모르는 것을
        0 으로 읽는" 같은 부류가 하나 열린 채 남는다 (QA 4차 점검표)."""
        self.f.write_text("def broken(:\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "깨진 판"], cwd=self.repo,
                       check=True, capture_output=True)
        broken = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo,
                                capture_output=True, text=True).stdout.strip()
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):
                mg.base_gate_closure(self.repo, broken, Path(d))


class OwningFunctionTest(unittest.TestCase):
    """줄 → 함수 귀속. `nearby`(참고) 계산의 입력이다."""

    def test_줄을_품은_함수를_찾는다(self):
        funcs = mg._functions(ast.parse(_SRC))
        gated = funcs["gated"]
        self.assertEqual(mg.owning_functions(funcs, {gated.lineno + 1}), {"gated"})

    def test_어느_함수에도_없는_줄은_비어_있다(self):
        funcs = mg._functions(ast.parse(_SRC))
        self.assertEqual(mg.owning_functions(funcs, {1}), set())


if __name__ == "__main__":
    unittest.main()
