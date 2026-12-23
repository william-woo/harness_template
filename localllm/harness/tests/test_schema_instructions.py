#!/usr/bin/env python3
"""스키마 파생 지시 + VERDICT 폴백 + 검사기를 잠근다 (F031, stdlib unittest).

왜 이 파일이 있는가 (F031 리뷰 MUST-7):
  F031 의 명제는 "모델의 선의에 기대지 않는다 — 문자 그대로 따라도 성립하는 지시만
  쓴다" 인데, 그 명제를 지키는 코드에 테스트가 **0건**이었다. 리뷰가 찾은 것들:

    · `_record_from_prose` 가 **초기 판정 루프에 배선되지 않았다** — 재판정 경로에만
      있어서, 첫 라운드에 judge 가 VERDICT 줄을 정확히 내도 기회조차 없었다.
      측정 11 의 "폴백 발동 0회" 는 그 배선 결함 위에서 나온 수치다.
    · **첫** VERDICT 매치를 취해서, 모델이 스스로 고친 판정(`pass` → `revision`)이
      버려졌다.
    · 스냅샷이 손상되면 파생기가 성립 불가능한 지시를 스스로 만들었다.
    · 검사기의 "0건" 이 **무엇을 봤는지 세지 않았다** — 대상 0개와 결함 0개가 같은 출력.

F031 리뷰 2차가 찾은 것 (이 판에서 닫은 것):

    · 검사기가 **이 Feature 를 낳은 결함을 그 형태 그대로** 놓쳤다. `{rel}` 보간이
      하나 있다는 이유로 리터럴로 적힌 도구명·인자까지 통째로 면제했기 때문이다.
      → `SchemaCheckerTest` 가 그 형태를 심어 BLOCK 을 확인한다.
    · 초기 판정 루프의 배선 검사가 **문자열 개수**였다 — 호출을 주석으로 바꿔도
      등장 횟수는 그대로라 변이가 살아남았다.
      → `JudgeLoopWiringTest` 가 judge 루프를 실제로 태워 폴백 발동을 본다.
    · `SCHEMA_CHECK` 가 **죽은 변수**였다 — 복사한 트리의 검사기가 돌아서, 변이본을
      그 변수로 지정해도 원본이 검사됐다. → setUp 이 지정된 검사기를 덮어쓴다.

실행:
    python3 tests/test_schema_instructions.py
    CYCLE_DRIVER=<경로> SCHEMA_CHECK=<경로> python3 tests/...
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_HARNESS = Path(__file__).resolve().parent.parent
_DRIVER = Path(os.environ.get("CYCLE_DRIVER", _HARNESS / ".claude/bin/cycle_driver.py")).resolve()
_CHECK = Path(os.environ.get("SCHEMA_CHECK", _HARNESS / ".claude/bin/schema_check.py")).resolve()


def _load(script: Path):
    spec = importlib.util.spec_from_file_location("driver_under_test", script)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["driver_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


class VerdictFallbackTest(unittest.TestCase):
    """`_record_from_prose` — judge 가 기록 도구를 안 불렀을 때의 결정론 회수."""

    def setUp(self):
        self.mod = _load(_DRIVER)
        self.recorded = []
        self.mod._vl = lambda args, strict=False: self.recorded.append(args) or (0, "")
        # 기록 여부 판정은 스텁 — 여기서 보는 것은 "무엇을 기록하기로 했는가" 다
        self.mod._judge_recorded = lambda feature, role, before: (
            self.recorded[-1][self.recorded[-1].index("--verdict") + 1]
            if self.recorded else None)

    def _call(self, out: str):
        self.recorded.clear()
        return self.mod._record_from_prose("reviewer", "F001", out, 0)

    def test_마지막_VERDICT_줄을_채택한다(self):
        """모델이 스스로 고친 판정을 버리면 안 된다 (첫 매치를 취하던 결함)."""
        got = self._call("VERDICT: pass — tests pass\n"
                         "Actually wait, let me re-check.\n"
                         "VERDICT: revision — add() lacks a docstring (calc.py:1)")
        self.assertEqual(got, "revision", f"첫 매치를 취했다: {self.recorded}")

    def test_프롬프트_인용_뒤의_실판정을_살린다(self):
        """첫 매치가 에코라 실판정까지 통째로 버려졌다."""
        got = self._call("The format is: VERDICT: pass — <your concrete finding>\n"
                         "VERDICT: revision — calc.py:1 의 add() 에 docstring 이 없다")
        self.assertEqual(got, "revision")

    def test_VERDICT_줄이_응답_끝이_아니면_기록하지_않는다(self):
        """judge 가 `cat` 한 파일 안의 VERDICT 문자열이 기록되면 안 된다."""
        self.assertIsNone(self._call(
            "VERDICT: pass — calc.py:1 확인함\n(위는 파일 내용이고 아래가 내 분석이다)\n분석 …"))

    def test_근거가_placeholder_거나_비면_기록하지_않는다(self):
        for note in ("", "<your concrete finding>", "<the unmet criterion>"):
            with self.subTest(note=note):
                self.assertIsNone(self._call(f"VERDICT: pass — {note}"))

    def test_pass_인데_본문이_미충족을_말하면_기록하지_않는다(self):
        """초기 경로엔 있던 모순 게이트가 이 경로엔 없었다."""
        self.assertIsNone(self._call(
            "VERDICT: pass — criterion 2 not met: docstring missing in calc.py:1"))

    def test_폴백_호출_지점이_남아_있다(self):
        """**존재** 확인이다 — 호출되는지는 `JudgeLoopWiringTest` 가 본다.

        이 단언은 함수 삭제·호출 지점 제거를 잡지만, 호출을 주석으로 바꾸는 변이는
        등장 횟수를 그대로 두므로 **살아남는다** (F031 리뷰 2차 SHOULD-1 실측).
        그래서 이것만으로 "배선돼 있다" 고 주장하지 않는다.
        """
        src = _DRIVER.read_text(encoding="utf-8")
        wired = src.count("_record_from_prose(")
        self.assertGreaterEqual(
            wired, 3,      # 정의 1 + 재판정 경로 1 + 초기 루프 1
            f"_record_from_prose 호출 지점이 {wired}곳 — 초기 판정 루프 배선을 확인하라")


class _FakeArgs:
    """`cycle_driver run` 의 argparse Namespace 상당 — judge 루프까지 가는 최소 인자."""

    feature = "F001"
    test_cmd = "true"
    expect = None
    files = ""
    max_revisions = 3
    max_judge_revisions = 3
    require = ""
    no_autofix = True
    protect = ""


class JudgeLoopWiringTest(unittest.TestCase):
    """초기 판정 루프에서 폴백이 **실제로 발동하는가** (개수가 아니라 동작, SHOULD-1).

    외부 경계만 스텁한다 — judge 호출(`_agent_call`), verify_loop 기록(`_vl`),
    결정론 grader(`_grade`), CLI 존재(`shutil.which`). `_record_from_prose` ·
    `_judge_recorded` · `_vl_state` · `_is_echo_note` · `_contradicts` 는 **진짜**가 돈다.

    판정: judge 가 기록 도구를 부르지 않고 `VERDICT:` 줄만 냈을 때,
    역할당 호출이 **1회**로 끝나면 폴백이 첫 라운드에서 발동한 것이다.
    배선이 빠지면 3회 재시도 후 `exit 2` 가 된다 (변이 실측).
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude/bin").mkdir(parents=True)
        script = self.root / ".claude/bin/cycle_driver.py"
        script.write_text(_DRIVER.read_text(encoding="utf-8"), encoding="utf-8")
        (self.root / "feature_list.json").write_text(json.dumps({"features": [
            {"id": "F001", "title": "덧셈", "status": "in-progress", "passes": False,
             "acceptance_criteria": ["add() 가 두 수를 더한다"]}]}), encoding="utf-8")
        # `_ROOT` 는 `CLAUDE_PROJECT_DIR` 를 **먼저** 본다. 훅 환경에서는 그 변수가
        # 설정돼 있어, 고정하지 않으면 tmp 가 아니라 실제 리포를 루트로 잡는다.
        self._prev_root = os.environ.get("CLAUDE_PROJECT_DIR")
        os.environ["CLAUDE_PROJECT_DIR"] = str(self.root)
        self._prev_which = shutil.which
        shutil.which = lambda name, *a, **kw: "/usr/bin/" + name
        self.mod = _load(script)
        self.calls = []
        self.mod._agent_call = self._agent_call
        self.mod._vl = self._vl
        self.mod._grade = lambda cmd, expect: (True, "ok")
        self.mod._preflight = lambda: []

    def tearDown(self):
        shutil.which = self._prev_which
        if self._prev_root is None:
            os.environ.pop("CLAUDE_PROJECT_DIR", None)
        else:
            os.environ["CLAUDE_PROJECT_DIR"] = self._prev_root
        self.tmp.cleanup()

    def _agent_call(self, role: str, task: str):
        """judge 는 응답만 하고 **기록 도구를 부르지 않는다** (측정 11 의 실패 형태)."""
        self.calls.append(role)
        return 0, "I read the code with cat.\nVERDICT: pass — calc.py:1 의 add() 가 두 수를 더한다"

    def _vl(self, args, strict=False):
        """verify_loop.py 서브프로세스 대역 — `record` 를 상태 파일에 반영한다."""
        self.mod._STATE_DIR.mkdir(parents=True, exist_ok=True)
        path = self.mod._STATE_DIR / f"{args[1]}.json"
        state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"attempts": []}
        if args[0] == "record":
            def opt(key):
                return args[args.index(key) + 1] if key in args else ""
            state["attempts"].append({"n": len(state["attempts"]) + 1, "grader": opt("--grader"),
                                      "verdict": opt("--verdict"), "notes": opt("--notes")})
        path.write_text(json.dumps(state), encoding="utf-8")
        return ""

    def test_judge_가_기록을_빠뜨려도_첫_라운드에_폴백이_회수한다(self):
        rc = self.mod._cmd_run(_FakeArgs())
        self.assertEqual(
            self.calls, ["reviewer", "qa"],
            f"역할당 1회로 끝나지 않았다 — 초기 루프 폴백이 발동하지 않았다: {self.calls}")
        self.assertEqual(rc, 0, "폴백으로 회수한 판정이 사이클을 통과시키지 못했다")

    def test_VERDICT_줄이_없으면_폴백이_판정을_지어내지_않는다(self):
        """폴백은 judge 가 명시한 결론만 옮긴다 — 없는 판정을 만들면 게이트가 거짓말이 된다."""
        self.mod._agent_call = lambda role, task: (
            self.calls.append(role) or (0, "The code looks fine to me."))
        rc = self.mod._cmd_run(_FakeArgs())
        self.assertEqual(rc, 2, "판정 없이 사이클이 진행됐다")
        self.assertEqual(self.calls, ["reviewer"] * 3, f"재시도 예산이 달라졌다: {self.calls}")


class SchemaDerivationTest(unittest.TestCase):
    """`_tool_schema` / `_write_instruction` — 스냅샷이 이상해도 쓰레기를 만들지 않는다."""

    POISONS = {
        "잘린 JSON": "{ torn",
        "최상위가 배열": "[]",
        "tools 가 문자열": '{"tools": "oops"}',
        "spec 이 문자열": '{"tools": {"write": "oops"}}',
        "required 가 문자열": '{"tools": {"write": {"required": "filePath"}}}',
        "required 가 비원소": '{"tools": {"write": {"required": [1, null]}}}',
        "required 가 빈 목록": '{"tools": {"write": {"required": []}}}',
        "required 키 부재": '{"tools": {"write": {}}}',
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude/bin").mkdir(parents=True)
        (self.root / ".claude/schema").mkdir(parents=True)
        self.script = self.root / ".claude/bin/cycle_driver.py"
        self.script.write_text(_DRIVER.read_text(encoding="utf-8"), encoding="utf-8")
        self.snap = self.root / ".claude/schema/opencode-tools.json"
        # 루트를 고정하지 않으면 훅 환경(`CLAUDE_PROJECT_DIR` 설정됨)에서 심은 스냅샷이
        # 아니라 **실제 리포의 정상 스냅샷**을 읽는다 — 독을 먹이지 않은 채 통과한다.
        self._prev_root = os.environ.get("CLAUDE_PROJECT_DIR")
        os.environ["CLAUDE_PROJECT_DIR"] = str(self.root)

    def tearDown(self):
        if self._prev_root is None:
            os.environ.pop("CLAUDE_PROJECT_DIR", None)
        else:
            os.environ["CLAUDE_PROJECT_DIR"] = self._prev_root
        self.tmp.cleanup()

    def test_손상된_스냅샷에도_성립하는_지시를_낸다(self):
        for label, body in self.POISONS.items():
            with self.subTest(snapshot=label):
                self.snap.write_text(body, encoding="utf-8")
                mod = _load(self.script)
                try:
                    text = mod._write_instruction("calc.py")
                except Exception as exc:  # noqa: BLE001
                    self.fail(f"{label} 에 죽었다: {type(exc).__name__}: {exc}")
                self.assertIn("filePath", text, f"{label}: 필수 인자가 빠진 지시")
                self.assertIn("content", text, f"{label}: 필수 인자가 빠진 지시")
                self.assertIn("write tool", text,
                              f"{label}: 생성 지시가 write 를 지목하지 않는다 — "
                              f"F031 을 낳은 결함이 edit 지목이었다")
                self.assertNotIn("set appropriately", text,
                                 f"{label}: 의미 없는 인자 지시를 만들어 냈다")

    def test_정상_스냅샷이면_그것에서_파생한다(self):
        self.snap.write_text(json.dumps({"tools": {
            "write": {"required": ["filePath", "content"]},
            "edit": {"required": ["filePath", "oldString", "newString"]},
        }}), encoding="utf-8")
        text = _load(self.script)._write_instruction("calc.py")
        self.assertIn("calc.py", text)
        self.assertIn("write tool", text, "생성 지시가 write 를 지목하지 않는다")
        self.assertIn("oldString", text, "edit 금지 근거가 스냅샷에서 파생되지 않았다")


class SchemaCheckerTest(unittest.TestCase):
    """검사기의 "0건" 이 **무엇을 봤는지** 말하는가 (MUST-4)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "h"
        shutil.copytree(_HARNESS, self.root, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "state", ".git", "sandboxes*"))
        self.check = self.root / ".claude/bin/schema_check.py"
        # `SCHEMA_CHECK` 를 **실제로** 배선한다. 전 판은 복사한 트리의 검사기를 돌리고
        # 이 변수는 출력에만 썼다 — 변이본을 지정해도 원본이 검사됐다 (죽은 변수).
        self.check.write_text(_CHECK.read_text(encoding="utf-8"), encoding="utf-8")
        self.snap = self.root / ".claude/schema/opencode-tools.json"
        # 결함을 심을 자리. 이 변형의 `.claude/policy/` 에는 역할 정책 파일이 없다
        # (README 뿐 — 역할 오버레이를 두던 `localllm.nem` 은 삭제됐다). 검사 대상은
        # `_TARGETS` 의 `.claude/policy` 디렉토리이므로 파일명은 무엇이든 된다.
        self.policy = self.root / ".claude/policy/reviewer.md"
        self.policy.parent.mkdir(parents=True, exist_ok=True)
        if not self.policy.is_file():
            self.policy.write_text("# 테스트용 정책 자리\n", encoding="utf-8")
        self.base = self.policy.read_text(encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.check)],
                              capture_output=True, text=True, timeout=60)

    def test_기준선은_검사한_건수를_밝히며_통과한다(self):
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("리터럴 지시", res.stdout, "무엇을 봤는지 세지 않는다")
        self.assertNotIn("리터럴 지시 0건", res.stdout,
                         "검사 대상이 0건인데 통과를 주장한다 — vacuous PASS")

    def test_빈_tools_는_통과가_아니라_BLOCK_이다(self):
        self.snap.write_text(json.dumps({"tools": {}}), encoding="utf-8")
        self.assertEqual(self._run().returncode, 1, "기준이 없는데 '결함 0건' 을 냈다")

    def test_손상된_스냅샷은_traceback_이_아니라_BLOCK_이다(self):
        self.snap.write_text("{ torn", encoding="utf-8")
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertNotIn("Traceback", res.stderr)

    def test_심은_결함_4종을_검출한다(self):
        defects = {
            "edit 에 content": "Call the edit tool with content set to the text.",
            "bash 인자 누락": "The bash tool needs both arguments: command.",
            "write 인자 누락": "Use the write tool to save it.",
            "없는 도구": "Call the frobnicate tool with x.",
        }
        for label, line in defects.items():
            with self.subTest(defect=label):
                self.policy.write_text(self.base + "\n" + line + "\n", encoding="utf-8")
                self.assertEqual(self._run().returncode, 1, f"{label} 를 놓쳤다")
        self.policy.write_text(self.base, encoding="utf-8")
        self.assertEqual(self._run().returncode, 0, "복원 후에도 BLOCK 이 남았다")

    def test_보간이_섞인_반쯤_손으로_쓴_지시를_검출한다(self):
        """F031 을 낳은 결함이 **정확히 이 형태**다 (리뷰 2차 MUST-1).

        전 판은 `{rel}` 하나 때문에 "파생 지시" 로 세고 건너뛰었다 — 리터럴로 적힌
        도구명(`edit`)과 인자(`filePath`)까지 통째로 면제됐다.
        """
        self.policy.write_text(
            self.base + '\nCall the edit tool with filePath exactly "{rel}" '
                        'and content set to the complete file text.\n',
            encoding="utf-8")
        res = self._run()
        self.assertEqual(res.returncode, 1, f"원 결함을 그 형태 그대로 놓쳤다: {res.stdout}")
        self.assertIn("oldString", res.stdout, "무엇이 빠졌는지 이름을 대지 않는다")

    def test_완전_파생_지시는_면제한다(self):
        """필수 인자가 하나도 문자로 남지 않으면 문구 전체가 스냅샷에서 온다 — 오탐 금지."""
        self.policy.write_text(self.base + "\nCall the write tool with {args}.{note}\n",
                               encoding="utf-8")
        res = self._run()
        self.assertEqual(res.returncode, 0, f"파생 지시를 거짓 BLOCK 했다: {res.stdout}")
        self.assertIn("파생 지시", res.stdout)

    def test_보간이_있어도_없는_도구_이름은_검출한다(self):
        """도구 이름은 보간 여부와 무관하게 늘 리터럴이다."""
        self.policy.write_text(self.base + "\nCall the frobnicate tool with {args}.\n",
                               encoding="utf-8")
        self.assertEqual(self._run().returncode, 1, "스냅샷에 없는 도구를 통과시켰다")

    def test_여러_줄로_쪼개진_지시를_거짓_BLOCK_하지_않는다(self):
        """모델이 보는 것은 이어붙인 한 문장이다 — 소스 줄 단위로 끊으면 오탐이다."""
        self.policy.write_text(
            self.base + '\n"Use the write tool to create a file "\n'
                        '"(filePath as a relative path and content as the text)."\n',
            encoding="utf-8")
        self.assertEqual(self._run().returncode, 0, "연결된 리터럴을 끊어 읽었다")


if __name__ == "__main__":
    print(f"드라이버: {_DRIVER}\n검사기:   {_CHECK}")
    unittest.main(verbosity=2)
