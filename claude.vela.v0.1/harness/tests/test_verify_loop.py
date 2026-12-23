#!/usr/bin/env python3
"""verify_loop.py / hill_climb.py 의 계약을 잠근다 (stdlib unittest).

왜 이 파일이 있는가 (F020 리뷰 MUST-1):
  ADR-014 와 체크포인트가 "mock E2E 로 검증함" 이라고 적었는데 **테스트가 0건**이었다.
  F019 1차 MUST 와 정확히 같은 결함 — 문서가 존재하지 않는 검증을 주장한 것이다.

  그 상태에서 리뷰가 실측으로 찾아낸 것들이 여기 전부 들어 있다:
  경로 탈출, 손상 파일 wedge, lost update, 결정론 grader 의 pass 가 루프를 통과시키던 것.

실행:
    python3 tests/test_verify_loop.py
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_BIN = Path(__file__).resolve().parent.parent / ".claude" / "bin" / "verify_loop.py"
_HILL = Path(__file__).resolve().parent.parent / ".claude" / "bin" / "hill_climb.py"


def _run(root: Path, script: Path, *argv) -> subprocess.CompletedProcess:
    """실제 CLI 경로로 태운다 — 내부 함수를 직접 부르면 argparse 변화를 놓친다."""
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root)}
    return subprocess.run([sys.executable, str(script), *argv],
                          capture_output=True, text=True, env=env, timeout=60)


#: judge 가 루프를 **닫으려면** 선행 기록이 필요한 결정론 게이트 (F042 AC7).
#: 검사기의 `_REQUIRED_GATES` 와 같은 사실이고, 갈리면
#: `VerifyLoopRequiredGateTest.test_필수_게이트_목록이_검사기와_같다` 가 잡는다.
_REQUIRED_GATES = ("test", "lint", "mutation")


class _GateMixin:
    """judge pass 앞에 필수 결정론 게이트를 깔아 주는 헬퍼.

    F042 AC7 이전에는 judge `pass` 만으로 루프가 닫혔다. 지금은 안 닫히므로, **그 게이트를
    시험하지 않는** 테스트들은 선행 기록을 깔고 자기 관심사만 본다. 깔지 않으면 모든
    파생 테스트가 같은 한 가지 이유로 빨개져 무엇을 보던 테스트인지 알 수 없게 된다.
    """

    def gates(self, feature: str, verdict: str = "pass"):
        for grader in _REQUIRED_GATES:
            self.rec(feature, grader, verdict)


class VerifyLoopContractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "rubrics").mkdir(parents=True)
        (self.root / ".claude" / "rubrics" / "code-review.md").write_text("# rubric", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def _state(self) -> Path:
        return self.root / ".claude" / "state" / "verify-loop"

    def test_feature_id_가_상태_디렉토리를_벗어나지_못한다(self):
        """`start ../../pwn` 이 `.claude/pwn.json` 을 만들었다 (실측).

        F019 의 "원격 ts 가 파일명 선두" 와 같은 클래스다 — 경로 성분이 될 값은
        화이트리스트로 거른다.
        """
        for bad in ("../../pwn", "..", "", "a/b", "x" * 100):
            with self.subTest(feature=bad):
                res = _run(self.root, _BIN, "start", bad)
                self.assertNotEqual(res.returncode, 0, f"{bad!r} 가 통과했다")
        self.assertEqual(list(self.root.glob("**/pwn.json")), [], "상태 디렉토리 밖에 파일이 생겼다")

    def test_결정론_grader_의_pass_는_루프를_통과시키지_않는다(self):
        """`record --grader lint --verdict pass` 한 번에 `passed` 가 됐다 (실측).

        그게 하필 verify-loop.md·reviewer.md 가 권하는 **첫 단계**였다 —
        결정론 게이트 하나를 통과한 것과 판정이 끝난 것은 다르다.
        """
        _run(self.root, _BIN, "start", "F002")
        _run(self.root, _BIN, "record", "F002", "--grader", "lint", "--verdict", "pass")
        loop = json.loads((self._state / "F002.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["status"], "in-loop", "결정론 pass 가 루프를 통과시켰다")
        self.assertIn("lint", loop.get("gates_passed", []))

        # F042 AC7 — judge 가 닫으려면 필수 결정론 게이트가 **기록**돼 있어야 한다.
        # `lint` 는 위에서 이미 기록했으므로 나머지 둘을 깐다.
        for grader in _REQUIRED_GATES:
            _run(self.root, _BIN, "record", "F002", "--grader", grader, "--verdict", "pass")
        _run(self.root, _BIN, "record", "F002", "--grader", "reviewer", "--verdict", "pass")
        loop = json.loads((self._state / "F002.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["status"], "passed", "judge pass 인데 통과하지 않았다")

    def test_손상된_상태_파일이_다른_루프를_막지_않는다(self):
        """손상 1건에 `status`·`record`·`list` 가 전부 죽었다 (실측)."""
        _run(self.root, _BIN, "start", "F001")
        for poison in ('{"feature":"F005","attempts":[{"n":1,', "[1,2]", "null", "", "[" * 100000):
            with self.subTest(poison=poison[:14]):
                (self._state / "F0BAD.json").write_text(poison, encoding="utf-8")
                res = _run(self.root, _BIN, "list")
                self.assertEqual(res.returncode, 0, f"list 가 죽었다: {res.stderr[:200]}")
                self.assertIn("F001", res.stdout, "정상 루프가 목록에서 사라졌다")
                self.assertNotIn("Traceback", res.stderr)

    def test_feature_키가_없는_상태_파일도_record_가_된다(self):
        """`_read_loop` 가 `feature` 를 채우지 않아 `_save` 가 KeyError 로 죽었다.

        내가 F020 에서 손상 방어를 넣을 때 만든 회귀다 — 형태 검증은 했는데
        **저장에 필요한 키**를 빠뜨렸다. 그 루프는 매 `record` 마다 죽어 영구 wedge 였다.
        """
        self._state.mkdir(parents=True, exist_ok=True)
        (self._state / "F009.json").write_text(
            json.dumps({"attempts": [], "revision_count": 0, "status": "in-loop"}),
            encoding="utf-8")
        for run in (1, 2):
            with self.subTest(run=run):
                res = _run(self.root, _BIN, "record", "F009",
                           "--grader", "reviewer", "--verdict", "revision")
                self.assertEqual(res.returncode, 0, f"{run}회차에 죽었다: {res.stderr[:200]}")
                self.assertNotIn("KeyError", res.stderr)
        loop = json.loads((self._state / "F009.json").read_text(encoding="utf-8"))
        self.assertEqual(len(loop["attempts"]), 2)
        self.assertEqual(loop["feature"], "F009", "파일명으로 feature 를 채우지 않았다")

    def test_revision_3회에_에스컬레이션한다(self):
        _run(self.root, _BIN, "start", "F003")
        for _ in range(3):
            _run(self.root, _BIN, "record", "F003", "--grader", "reviewer", "--verdict", "revision")
        loop = json.loads((self._state / "F003.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["status"], "escalated")
        self.assertEqual(loop["revision_count"], 3)

    def test_동시_record_가_서로를_덮어쓰지_않는다(self):
        """reviewer·qa sub-agent 병렬 실행에서 20건 중 3건만 남았다 (실측)."""
        import concurrent.futures
        _run(self.root, _BIN, "start", "F100")
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(
                lambda i: _run(self.root, _BIN, "record", "F100", "--grader", "reviewer",
                               "--verdict", "revision", "--notes", f"c{i}"),
                range(20)))
        loop = json.loads((self._state / "F100.json").read_text(encoding="utf-8"))
        self.assertEqual(len(loop["attempts"]), 20, "lost update — 동시 기록이 유실됐다")
        self.assertEqual(sorted(a["n"] for a in loop["attempts"]), list(range(1, 21)))

    def test_잘못된_verdict_는_부작용_없이_거부된다(self):
        """검증 전에 자동 start 가 먼저 돌아 빈 상태 파일이 생겼다 (실측)."""
        res = _run(self.root, _BIN, "record", "F004", "--grader", "reviewer", "--verdict", "bogus")
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse((self._state / "F004.json").exists(), "거부됐는데 상태 파일이 생겼다")

    def test_notes_의_제어문자가_출력에_그대로_나가지_않는다(self):
        _run(self.root, _BIN, "start", "F006")
        # 널바이트는 subprocess 가 거부하므로 CLI 로는 도달 불가 — 실제로 올 수 있는
        # 것(ANSI escape·개행·탭)만 건다. `status` 출력이 터미널에 그대로 렌더됐다.
        _run(self.root, _BIN, "record", "F006", "--grader", "reviewer", "--verdict", "revision",
             "--notes", "위험\x1b[31m빨강\n둘째줄\t탭")
        loop = json.loads((self._state / "F006.json").read_text(encoding="utf-8"))
        notes = loop["attempts"][0]["notes"]
        self.assertNotIn("\x1b", notes, "ANSI escape 가 그대로 저장됐다")
        self.assertNotIn("\n", notes, "개행이 그대로 저장됐다")

    def test_긴_notes_가_절단된다(self):
        _run(self.root, _BIN, "start", "F007")
        _run(self.root, _BIN, "record", "F007", "--grader", "reviewer", "--verdict", "revision",
             "--notes", "가" * 5000)
        loop = json.loads((self._state / "F007.json").read_text(encoding="utf-8"))
        self.assertLessEqual(len(loop["attempts"][0]["notes"]), 2100)


class VerifyLoopReReviewTest(unittest.TestCase):
    """재리뷰(F020 2차)가 실측으로 찾은 MUST 4건 + SHOULD 2건.

    1차 수정이 남긴 것들이다. 공통점은 **방어가 한쪽에만 걸렸다**는 것 —
    `_safe_name` 은 feature 에만, 형태 검증은 `attempts` 에만, 격리는 파싱 오류에만.
    이 리포가 아홉 번 겪은 그 결함 클래스가 수정 자신에게도 일어났다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "rubrics").mkdir(parents=True)
        (self.root / ".claude" / "rubrics" / "code-review.md").write_text("# rubric", encoding="utf-8")
        (self.root / "LEAK.md").write_text("비밀", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def _state(self) -> Path:
        return self.root / ".claude" / "state" / "verify-loop"

    def _write(self, name: str, body: str) -> None:
        self._state.mkdir(parents=True, exist_ok=True)
        (self._state / name).write_text(body, encoding="utf-8")

    def test_rubric_이름도_경로_성분_검증을_받는다(self):
        """커밋 1731d3e 는 "rubric 이름도 같은 검증" 이라 적었지만 feature 에만 걸려 있었다."""
        for bad in ("../../LEAK", "..", "a/b", "x" * 100):
            with self.subTest(rubric=bad):
                res = _run(self.root, _BIN, "start", "F001", "--rubric", bad)
                self.assertNotEqual(res.returncode, 0, f"{bad!r} 가 통과했다")
        # `rubric` 하위명령도 같은 경로로 읽는다 — 한쪽만 막으면 의미가 없다
        res = _run(self.root, _BIN, "rubric", "../../LEAK")
        self.assertNotEqual(res.returncode, 0)
        self.assertNotIn("비밀", res.stdout, "rubrics 디렉토리 밖 파일이 출력됐다")

    def test_미등록_grader_는_judge_로_승격되지_않고_거부된다(self):
        """`--grader Lint` 오타 하나로 judge pass 가 되어 루프를 통과했다 (fail-open)."""
        for typo in ("Lint", "lnt", "qa_browser", "reviewer2"):
            with self.subTest(grader=typo):
                res = _run(self.root, _BIN, "record", "F010", "--grader", typo, "--verdict", "pass")
                self.assertNotEqual(res.returncode, 0, f"{typo!r} 가 기록됐다")
        self.assertFalse((self._state / "F010.json").exists(),
                         "거부했는데 상태 파일이 만들어졌다 — 부작용이 검증보다 앞섰다")

    def test_feature_키가_파일명과_다르면_파일명을_따른다(self):
        """내용의 `feature` 를 믿으면 락은 F001 인데 쓰기는 F002 로 간다 (교차 lost update)."""
        self._write("F001.json", json.dumps({"feature": "F002", "attempts": [], "revision_count": 0}))
        res = _run(self.root, _BIN, "record", "F001", "--grader", "reviewer", "--verdict", "revision")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse((self._state / "F002.json").exists(), "다른 feature 파일로 기록이 샜다")
        loop = json.loads((self._state / "F001.json").read_text(encoding="utf-8"))
        self.assertEqual(len(loop["attempts"]), 1, "원본이 갱신되지 않았다")
        self.assertEqual(loop["feature"], "F001")

    def test_카운터_타입이_틀려도_영구_wedge_가_되지_않는다(self):
        """`revision_count: "3"` 이면 `+= 1` 이 매 record 마다 TypeError 로 죽었다."""
        poisons = {
            "count-str": {"attempts": [], "revision_count": "3"},
            "count-none": {"attempts": [], "revision_count": None},
            "count-bool": {"attempts": [], "revision_count": True},
            "thr-none": {"attempts": [], "escalation_threshold": None},
            "thr-zero": {"attempts": [], "escalation_threshold": 0},
            "status-bogus": {"attempts": [], "status": "완전히 이상한 값"},
            "rubric-int": {"attempts": [], "rubric": 7},
        }
        for label, body in poisons.items():
            with self.subTest(poison=label):
                fid = f"F{abs(hash(label)) % 900 + 100}"
                self._write(f"{fid}.json", json.dumps(body))
                for round_n in (1, 2):   # 2회차까지 봐야 "영구" wedge 가 드러난다
                    res = _run(self.root, _BIN, "record", fid,
                               "--grader", "reviewer", "--verdict", "revision")
                    self.assertEqual(res.returncode, 0,
                                     f"{label} {round_n}회차에서 죽었다: {res.stdout}{res.stderr}")

    def test_필수키가_없는_attempt_가_목록을_죽이지_않는다(self):
        """`_print_loop` 가 `a['n']` 을 직접 첨자해서, 원소 하나에 list 전체가 죽었다."""
        self._write("F020.json", json.dumps(
            {"attempts": [{}, {"n": 1}, {"n": 2, "grader": "reviewer", "kind": "judge",
                                         "verdict": "pass"}]}))
        self._write("F021.json", json.dumps({"attempts": [], "revision_count": 0}))
        res = _run(self.root, _BIN, "list")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("F021", res.stdout, "정상 루프가 가려졌다")
        self.assertIn("F020", res.stdout)

    def test_형태_오류_파일도_덮어쓰지_않고_격리한다(self):
        """격리가 파싱 오류에만 걸려서, 파싱되는 비정형은 자동 start 가 **덮어썼다**."""
        self._write("F030.json", json.dumps({"attempts": "x", "precious": "지워지면 안 되는 이력"}))
        res = _run(self.root, _BIN, "record", "F030", "--grader", "reviewer", "--verdict", "revision")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        saved = list(self._state.glob("F030.json.corrupt-*"))
        self.assertEqual(len(saved), 1, f"형태 오류가 보존되지 않았다: {list(self._state.iterdir())}")
        self.assertIn("precious", saved[0].read_text(encoding="utf-8"), "보존본에 원본이 없다")

    def test_기존_루프를_start_가_조용히_리셋하지_않는다(self):
        """에스컬레이션 직전 카운터를 0 으로 되돌리는 판정 위조 경로였다."""
        _run(self.root, _BIN, "start", "F040")
        for _ in range(2):
            _run(self.root, _BIN, "record", "F040", "--grader", "reviewer", "--verdict", "revision")
        res = _run(self.root, _BIN, "start", "F040")
        self.assertNotEqual(res.returncode, 0, "기존 이력을 조용히 덮어썼다")
        loop = json.loads((self._state / "F040.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["revision_count"], 2, "이력이 사라졌다")
        # --force 는 명시적 의사표시이므로 허용한다
        self.assertEqual(_run(self.root, _BIN, "start", "F040", "--force").returncode, 0)
        loop = json.loads((self._state / "F040.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["revision_count"], 0, "--force 가 리셋하지 않았다")

    def test_결정론_grader_의_fail_은_설계거부가_아니다(self):
        """lint 실패를 `failed`(Planner·Architect 재설계)로 올리는 건 과하다.

        pass 는 judge 만 인정하면서 fail 은 결정론도 인정하던 비대칭을 없앤다.
        """
        _run(self.root, _BIN, "start", "F050")
        _run(self.root, _BIN, "record", "F050", "--grader", "lint", "--verdict", "fail")
        loop = json.loads((self._state / "F050.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["status"], "in-loop",
                         "결정론 게이트 실패가 루프를 REJECTED 로 만들었다")
        # judge 의 fail 은 여전히 설계 거부다
        _run(self.root, _BIN, "record", "F050", "--grader", "reviewer", "--verdict", "fail")
        loop = json.loads((self._state / "F050.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["status"], "failed")


class VerifyLoopTerminalStateTest(_GateMixin, unittest.TestCase):
    """F020 3차 리뷰 MUST-1·2 — 종결 상태와 에스컬레이션.

    MUST-1: 결정론 grader 의 `pass` 가 judge 의 판정을 **지웠다**. 09-28 수정이
      "결정론 pass 가 `passed` 를 만들던 것" 을 고치면서, 만들지 *못하게* 가 아니라
      **지우게** 됐다. `reviewer pass → passed` 다음 `lint pass` 한 번에 `in-loop`
      로 떨어지고, `failed`(설계 거부)조차 lint 한 번으로 풀렸다.
      하필 문서가 권하는 운용(판정 후 게이트 기록)을 따를수록 깨졌다 — 실제로
      F019·F020·F030 세 루프가 그렇게 강등된 채 남아 있었다.

    MUST-2: 에스컬레이션이 배너만 찍고 **아무것도 막지 않았다**. 3회 revision 뒤
      다음 pass 가 그냥 통과했고(F019 는 escalated 직후 pass, 재검토 기록 0건),
      언제 넘었는지도 안 남았다. `architect` 는 `_JUDGE` 에 있어서 reviewer 없이
      루프를 종결시킬 수 있었다 — 두 번째 fail-open 경로였다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "rubrics").mkdir(parents=True)
        (self.root / ".claude" / "rubrics" / "code-review.md").write_text("# rubric", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def _state(self) -> Path:
        return self.root / ".claude" / "state" / "verify-loop"

    def rec(self, feature: str, grader: str, verdict: str, *extra):
        return _run(self.root, _BIN, "record", feature, "--grader", grader,
                    "--verdict", verdict, "--rubric", "code-review", *extra)

    def loop(self, feature: str) -> dict:
        return json.loads((self._state / f"{feature}.json").read_text(encoding="utf-8"))

    # ── MUST-1 ───────────────────────────────────────────────────────────
    def test_결정론_pass_가_passed_를_지우지_않는다(self):
        self.gates("F001")          # F042 AC7 — judge 가 닫으려면 선행 기록이 있어야 한다
        self.rec("F001", "reviewer", "pass")
        self.assertEqual(self.loop("F001")["status"], "passed")
        self.rec("F001", "lint", "pass")
        self.assertEqual(self.loop("F001")["status"], "passed",
                         "판정 뒤 게이트를 기록했더니 통과가 취소됐다")

    def test_결정론_pass_가_failed_를_풀지_않는다(self):
        """설계 거부(REJECTED)가 lint 한 번으로 풀리면 거부가 거부가 아니다."""
        self.rec("F002", "reviewer", "fail")
        self.assertEqual(self.loop("F002")["status"], "failed")
        self.rec("F002", "lint", "pass")
        self.assertEqual(self.loop("F002")["status"], "failed")

    def test_결정론_fail_은_종결된_루프를_다시_연다(self):
        """게이트가 깨졌으면 재작업 신호다 — 통과를 유지하면 그게 거짓이다."""
        self.rec("F003", "reviewer", "pass")
        self.rec("F003", "lint", "fail")
        self.assertEqual(self.loop("F003")["status"], "in-loop")

    def test_결정론_pass_는_게이트_목록에_남는다(self):
        self.rec("F004", "lint", "pass")
        self.assertIn("lint", self.loop("F004").get("gates_passed", []))

    # ── MUST-2 ───────────────────────────────────────────────────────────
    def _escalate(self, feature: str) -> None:
        for _ in range(3):
            self.rec(feature, "reviewer", "revision")

    def test_에스컬레이션_진입_시각이_남는다(self):
        self._escalate("F010")
        d = self.loop("F010")
        self.assertEqual(d["status"], "escalated")
        self.assertTrue(d.get("escalated_at"),
                        "언제 넘었는지 없으면 '재검토 대기' 인지 '끝나고 계속' 인지 모른다")

    def test_에스컬레이션_상태에서_ack_없는_pass_는_거부된다(self):
        self._escalate("F011")
        res = self.rec("F011", "reviewer", "pass")
        self.assertNotEqual(res.returncode, 0, "에스컬레이션이 아무것도 막지 않았다")
        self.assertEqual(self.loop("F011")["status"], "escalated", "거부됐는데 상태가 바뀌었다")

    def test_판정한_역할은_자기_에스컬레이션을_승인할_수_없다(self):
        """이 테스트는 **뒤집힌 것**이다 (ADR-024 결정 3 / 실측 2).

        원래 이름은 `test_ack_를_붙이면_통과하고_누가_왜가_남는다` 였고,
        `reviewer pass --ack-escalation "architect: 범위 축소"` 가 rc=0 으로 `passed` 가
        되는 것을 **정상 경로로 고정**하고 있었다. 그런데 그 플래그는 검증되지 않는 자유
        문자열이라, 실제로 기록된 것은 `acked_by=reviewer` 였다 — 판정을 낸 당사자가 자기
        에스컬레이션을 자기 주장 한 줄로 닫은 것이다. 통과하는 테스트가 그 구멍을 계약으로
        만들고 있었다.

        ack 는 ① 재검토를 **수행한** 역할이어야 하고 ② 판정을 낸 역할과 **달라야** 한다.
        reviewer·qa 는 둘 다 위반한다. 그래서 플래그를 삭제하고, 유일한 ack 를
        `--grader architect` 기록으로 뒀다 (아래 `test_architect_재검토가_예산을_갱신한다`).
        """
        for grader in ("reviewer", "qa"):
            with self.subTest(grader=grader):
                f = f"F012{grader}"
                for _ in range(3):
                    self.rec(f, grader, "revision")
                # 플래그 자체가 없어졌다 — argparse 가 거부한다 (rc=2)
                res = self.rec(f, grader, "pass", "--ack-escalation", "architect: 범위 축소")
                self.assertNotEqual(res.returncode, 0, "self-ack 플래그가 아직 살아 있다")
                # 플래그 없이도 당연히 닫히지 않는다
                self.assertNotEqual(self.rec(f, grader, "pass").returncode, 0)
                self.assertEqual(self.loop(f)["status"], "escalated",
                                 f"{grader} 가 자기 에스컬레이션을 닫았다")

    def test_에스컬레이션_아닐_때는_ack_가_필요없다(self):
        """경계 — revision 2회면 아직 유계 안이다."""
        for _ in range(2):
            self.rec("F013", "reviewer", "revision")
        self.gates("F013")
        self.assertEqual(self.rec("F013", "reviewer", "pass").returncode, 0)
        self.assertEqual(self.loop("F013")["status"], "passed")

    # ── architect ────────────────────────────────────────────────────────
    def test_architect_단독으로는_루프가_통과되지_않는다(self):
        """architect 는 예산을 갱신할 뿐 **판정을 내지 않는다**.

        rc 기대가 바뀌었다 (ADR-024 결정 3 / 실측 5): 예전엔 `escalated` 가 아닌 상태의
        architect 기록을 **전부 거부**해서 rc=1 이었고, 그 바람에 설계자가 설계 거부를
        낼 수단이 이 도구에 없었다. 지금은 기록은 받되 `passed` 가 되지 않는 것으로
        같은 불변식을 지킨다 — 막아야 하는 것은 기록이 아니라 **종결**이다.
        """
        res = self.rec("F020", "architect", "pass")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        d = self.loop("F020")
        self.assertEqual(d["status"], "in-loop",
                         "architect 가 reviewer 없이 루프를 종결시켰다")
        self.assertNotIn("escalation_acked", d,
                         "에스컬레이션이 없었는데 해제 기록이 생겼다")

    def test_architect_는_에스컬레이션을_받아_재무장한다(self):
        self._escalate("F021")
        res = self.rec("F021", "architect", "pass", "--notes", "feature 분해 결정")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        d = self.loop("F021")
        self.assertEqual(d["status"], "in-loop", "재검토 뒤에는 루프를 다시 돌아야 한다")
        self.assertEqual(d.get("escalation_acked", {}).get("by"), "architect")

    def test_architect_도_등록부에_있어_미등록으로_거부되지_않는다(self):
        """`_JUDGE` 에서 빼면서 등록부 검사에 안 넣으면 '미등록' 으로 막힌다 (실제로 그랬다)."""
        self._escalate("F022")
        res = self.rec("F022", "architect", "pass")
        self.assertNotIn("미등록", res.stdout + res.stderr)

    def test_오타_grader_는_여전히_거부된다(self):
        """등록부를 넓히면서 fail-closed 가 풀리지 않았는지 — 09-28 수정의 회귀 검사."""
        for bad in ("Lint", "lnt", "Architect", "reviewr"):
            with self.subTest(grader=bad):
                self.assertNotEqual(self.rec("F023", bad, "pass").returncode, 0)

class VerifyLoopDerivedStateTest(_GateMixin, unittest.TestCase):
    """ADR-024 — `status` 를 전이시키지 않고 이력에서 파생한다.

    3 라운드(09-28 ×2, 10-05)의 결함이 전부 상태 전이 주변에서 났다. 원인은 개별 분기가
    아니라 모델이었다: `status` 하나가 서로 독립인 네 사실(판정·게이트·예산·종결)을 4값
    enum 에 접고 있어서, 모든 규칙이 "둘이 어긋나면 누가 이기나" 로만 표현됐다. 게다가
    결론이 **직전 1건**으로 재계산돼 순서에 의존했다.

    여기 있는 것은 그 모델이 낳은 실측 결함(ADR-024 실측 1·2·4·5·7·9)의 회귀 가드다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "rubrics").mkdir(parents=True)
        (self.root / ".claude" / "rubrics" / "code-review.md").write_text("# rubric", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def _state(self) -> Path:
        return self.root / ".claude" / "state" / "verify-loop"

    def rec(self, feature: str, grader: str, verdict: str, *extra):
        return _run(self.root, _BIN, "record", feature, "--grader", grader,
                    "--verdict", verdict, "--rubric", "code-review", *extra)

    def loop(self, feature: str) -> dict:
        return json.loads((self._state / f"{feature}.json").read_text(encoding="utf-8"))

    def play(self, feature: str, history) -> None:
        """`[(grader, verdict), ...]` 를 순서대로 기록한다."""
        for grader, verdict in history:
            self.rec(feature, grader, verdict)

    # ── 실측 1: 같은 두 사실이 순서에 따라 다른 결론을 냈다 ──────────────────
    def test_게이트_결과는_기록_순서에_의존하지_않는다(self):
        """`lint fail → reviewer pass` 는 **passed**, 반대 순서는 `in-loop` 였다 (실측).

        전이 모델에서는 결론이 직전 1건으로 정해지므로 같은 두 사실이 순서에 따라 갈렸다.
        파생은 전체 이력을 집계하므로 두 순서가 같은 답을 낸다 — 분기를 더해 맞춘 게 아니다.
        """
        self.play("F101", [("lint", "fail"), ("reviewer", "pass")])
        self.play("F102", [("reviewer", "pass"), ("lint", "fail")])
        self.assertEqual(self.loop("F101")["status"], self.loop("F102")["status"])
        self.assertEqual(self.loop("F101")["status"], "in-loop",
                         "깨진 게이트를 둔 채 통과했다")
        self.assertIn("lint", self.loop("F101")["gates_broken"])

    def test_게이트는_그_grader_의_마지막_verdict_만_본다(self):
        """고쳐서 다시 통과시킨 게이트가 영원히 루프를 막으면 아무도 못 닫는다."""
        self.gates("F103")
        self.play("F103", [("lint", "fail"), ("lint", "pass"), ("reviewer", "pass")])
        self.assertEqual(self.loop("F103")["status"], "passed")
        self.assertEqual(self.loop("F103")["gates_broken"], [])

    def test_조건부_게이트는_기록이_없어도_제약하지_않는다(self):
        """**전 판의 반쪽만 남았다** (F042 AC7).

        전 판은 "기록이 없는 게이트는 제약하지 않는다" 를 **모든** 결정론 게이트에
        적용했고, 근거가 "실측 14 루프 중 7건이 결정론 기록 0건 — 필수화하면 실무를
        깬다" 였다. F042 가 같은 실측을 반대로 읽었다: 기록 0건인 채 `passed` 가 된
        것은 실무가 아니라 **fail-open** 이다. `_derive` 는 미기록을 `gates` 에 담지
        않으므로 '안 돌렸다' 가 `broken` 이 비는 것으로 나타나 '통과' 로 읽힌다.

        그래서 **항상 돌릴 수 있는 셋**만 필수가 됐고, `design-review`·`qa-browser` 는
        CLAUDE.md 의 호출 기준대로 조건부로 남는다 — UI·IA 변경이 없으면 안 부르는
        것이 맞고, 그것까지 필수로 만들면 전 판의 우려가 맞는 말이 된다.

        실무가 깨지지 않는 이유는 필수화와 **배선**이 같이 왔기 때문이다 (AC7 ②):
        `handoff` 게이트 블록이 스위트와 변이 가드를 부른다. 필수화만 하고 배선을
        안 하면 사람이 매번 손으로 세 번 기록해야 한다.
        """
        self.gates("F104")
        self.play("F104", [("reviewer", "pass")])
        d = self.loop("F104")
        self.assertEqual(d["status"], "passed")
        self.assertEqual(d["gates_broken"], [],
                         "조건부 게이트(design-review·qa-browser)가 미기록인데 broken 이 됐다")

    def test_필수_게이트_기록이_없으면_judge_pass_를_받지_않는다(self):
        """**돌리지 않은 것을 통과로 읽지 않는다** (F042 AC7 ①).

        실측(2026-11-24): 루프 15 중 `passed` 10, 그 중 결정론 게이트 기록이 **0건인
        것이 8**. `test` 기록을 가진 루프가 하나, `mutation` 기록을 가진 루프도 하나다.
        `_derive` 가 미기록을 `gates` 에 담지 않으므로 `not broken` 이 성립해 전부
        `passed` 로 읽혔다.

        거처가 `record` 인 이유: `_derive` 에 넣으면 이미 닫힌 루프의 라벨이 **소급해
        뒤집힌다**.
        """
        res = self.rec("F130", "reviewer", "pass")
        self.assertNotEqual(res.returncode, 0,
                            f"결정론 기록 0건인데 judge pass 가 통과했다: {res.stdout}{res.stderr}")
        for gate in _REQUIRED_GATES:
            self.assertIn(gate, res.stderr, f"무엇이 빠졌는지 말하지 않는다: {gate}")
        self.assertNotEqual(self.loop("F130")["status"], "passed", "거부했는데 통과로 남았다")

    def test_일부만_기록해도_받지_않는다(self):
        """경계 한 칸 — '하나라도 있으면 통과' 로 넓히는 변이를 잡는다."""
        self.rec("F131", "test", "pass")
        res = self.rec("F131", "reviewer", "pass")
        self.assertNotEqual(res.returncode, 0, "필수 셋 중 하나만 기록했는데 통과했다")
        self.assertNotIn("test", res.stderr.split("기록되지 않았다:")[-1].splitlines()[0],
                         "이미 기록한 게이트를 빠졌다고 했다")

    def test_필수_게이트가_다_기록되면_거부하지_않는다(self):
        """**음성 대조** — 이것이 통과해야 게이트가 '늘 막는 게이트' 가 아니다."""
        self.gates("F132")
        res = self.rec("F132", "reviewer", "pass")
        self.assertEqual(res.returncode, 0, f"기록이 다 있는데 막혔다: {res.stdout}{res.stderr}")
        self.assertEqual(self.loop("F132")["status"], "passed")

    def test_게이트가_깨진_채여도_기록은_받는다(self):
        """기록 **유무**를 묻지 판정을 대신하지 않는다 — 깨진 게이트는 `_derive` 가 본다."""
        self.gates("F133", "revision")
        res = self.rec("F133", "reviewer", "pass")
        self.assertEqual(res.returncode, 0, "기록은 있는데 거부했다 — 묻는 것은 기록의 유무다")
        d = self.loop("F133")
        self.assertEqual(d["status"], "in-loop", "깨진 게이트를 둔 채 통과했다")
        self.assertEqual(d["gates_broken"], sorted(_REQUIRED_GATES))

    def test_judge_revision_과_fail_은_막지_않는다(self):
        """증거 기록을 막은 것이 무인 드라이버를 세운 원인이었다 (ADR-024 실측 9)."""
        for verdict in ("revision", "fail"):
            with self.subTest(verdict=verdict):
                res = self.rec(f"F134{verdict}", "reviewer", verdict)
                self.assertEqual(res.returncode, 0,
                                 f"'아직 안 됐다' 는 증거인데 기록을 막았다: {res.stderr}")

    def test_필수_게이트_목록이_검사기와_같다(self):
        """같은 사실의 사본이 둘이면 갈린다 — 테스트 쪽 상수와 검사기 쪽 집합."""
        spec = importlib.util.spec_from_file_location("_vl_required", _BIN)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(set(_REQUIRED_GATES), mod._REQUIRED_GATES)
        self.assertTrue(set(_REQUIRED_GATES) <= mod._DETERMINISTIC,
                        "필수 게이트가 결정론 grader 가 아니다 — 등록부와 어긋난다")
        self.assertEqual(set(), set(_REQUIRED_GATES) & mod._JUDGE)

    # ── 실측 9: 결정론 revision 이 judge 예산을 잠식해 무인 드라이버가 멈췄다 ──
    def test_결정론_revision_은_judge_예산을_쓰지_않는다(self):
        """cycle_driver 는 `--grader test` 로 재작업을 돈다. 그 revision 이 judge 예산을
        3회 잠식해 `escalated` 를 만들었고, 이어지는 `reviewer pass` 가 exit 1 로 막혔다.
        드라이버는 ack 수단이 없으므로 무인 사이클이 **닫히지 않았다** (실측 9).
        """
        for _ in range(5):
            self.rec("F110", "test", "revision")
        d = self.loop("F110")
        self.assertEqual(d["revision_count"], 0, "결정론 재작업이 judge 예산을 먹었다")
        self.assertEqual(d["status"], "in-loop")
        # 드라이버의 실제 흐름: 결정론 게이트가 끝내 통과한 뒤 judge 가 판정한다
        self.gates("F110")
        res = self.rec("F110", "reviewer", "pass")
        self.assertEqual(res.returncode, 0, f"무인 사이클이 막혔다: {res.stdout}{res.stderr}")
        self.assertEqual(self.loop("F110")["status"], "passed")

    def test_결정론_revision_도_게이트를_깬_것으로_본다(self):
        """`fail` 만 broken 으로 보면 **드라이버가 포기한 루프가 통과로 읽힌다**.

        `cycle_driver` 는 재작업을 `--grader test --verdict revision` 으로 돈다.
        한도까지 고치고도 못 고치면 마지막 기록이 `revision` 인 채 끝난다 — 그 상태가
        `passed` 로 읽히면 "테스트가 깨진 채 통과" 가 된다.

        이 규칙은 ADR-024 가 적은 "마지막 verdict 이 fail 일 때" 보다 한 칸 넓다.
        넓힌 근거가 코드 주석에만 있고 **테스트가 없어서**, `v != "pass"` 를
        `v == "fail"` 로 좁히는 변이가 41건 전부를 통과했다 (Planner 실측).
        """
        self.rec("F120", "test", "revision")
        self.rec("F120", "reviewer", "pass")
        d = self.loop("F120")
        self.assertIn("test", d.get("gates_broken", []),
                      "결정론 revision 이 broken 으로 안 잡혔다")
        self.assertNotEqual(d["status"], "passed",
                            "마지막 테스트 기록이 revision 인데 통과로 읽혔다")

    def test_게이트가_다시_통과하면_broken_에서_빠진다(self):
        """broken 이 누적이면 한 번 깨진 게이트가 영영 통과를 막는다 — 마지막 결과만 유효하다."""
        self.gates("F121")
        self.rec("F121", "test", "revision")
        self.rec("F121", "test", "pass")
        self.rec("F121", "reviewer", "pass")
        d = self.loop("F121")
        self.assertEqual(d.get("gates_broken"), [])
        self.assertEqual(d["status"], "passed")

    def test_에스컬레이션_중에도_증거_기록은_막히지_않는다(self):
        """막아야 하는 것은 **종결**이지 기록이 아니다. 증거 기록을 막은 것이 실측 9 의 원인."""
        for _ in range(3):
            self.rec("F111", "reviewer", "revision")
        for grader, verdict in (("test", "revision"), ("test", "pass"),
                                ("reviewer", "revision"), ("qa", "fail")):
            with self.subTest(grader=grader, verdict=verdict):
                res = self.rec("F111", grader, verdict)
                self.assertEqual(res.returncode, 0, f"{grader}:{verdict} 기록이 막혔다")

    # ── 실측 4: ack 뒤 예산이 1회뿐이었다 ───────────────────────────────────
    def test_architect_재검토가_예산을_갱신한다(self):
        """예전엔 `revision_count` 를 아무도 되돌리지 않아 ack 직후 revision 1건에 즉시
        재에스컬레이션했다 — rev 8 짜리 feature 가 architect 왕복 6회를 요구했다 (실측 4).
        예산 파생식이 "마지막 architect 이후" 이므로 갱신이 공짜로 따라온다.
        """
        for _ in range(3):
            self.rec("F120", "reviewer", "revision")
        self.assertEqual(self.loop("F120")["status"], "escalated")
        self.rec("F120", "architect", "pass", "--notes", "범위 축소 결정")
        d = self.loop("F120")
        self.assertEqual(d["status"], "in-loop")
        self.assertEqual(d["revision_count"], 0, "ack 가 예산을 갱신하지 않았다")
        self.assertEqual(d.get("escalation_acked", {}).get("by"), "architect")
        self.assertNotIn("escalated_at", d, "해제됐는데 진입 시각이 남아 있다")
        # 갱신 뒤에도 유계다 — 3회째에 다시 멈춘다
        for n in (1, 2):
            self.rec("F120", "reviewer", "revision")
            self.assertEqual(self.loop("F120")["status"], "in-loop", f"{n}회차에 멈췄다")
        self.rec("F120", "reviewer", "revision")
        self.assertEqual(self.loop("F120")["status"], "escalated", "갱신이 유계를 없앴다")

    # ── 실측 5: architect 의 --verdict 가 무시됐다 ─────────────────────────
    def test_architect_의_verdict_에_의미가_있다(self):
        """`pass`/`revision`/`fail` 셋 다 결과가 같았다 — 필수 인자인데 의미가 없었다.
        반대로 `escalated` 가 아니면 architect 기록이 **전부 거부**돼, 설계자가 설계 거부를
        낼 수단이 이 도구에 없었다 (실측 5).
        """
        self.rec("F130", "architect", "fail", "--notes", "접근 자체가 틀렸다")
        self.assertEqual(self.loop("F130")["status"], "failed",
                         "설계자의 설계 거부가 반영되지 않았다")
        for verdict in ("pass", "revision"):
            with self.subTest(verdict=verdict):
                f = f"F131{verdict}"
                for _ in range(3):
                    self.rec(f, "reviewer", "revision")
                self.rec(f, "architect", verdict, "--notes", "재무장")
                self.assertEqual(self.loop(f)["status"], "in-loop")

    # ── 실측 7: 저장된 요약이 이력과 갈라져 사람이 손으로 고쳤다 ──────────────
    def test_요약_필드를_손으로_고쳐도_다음_record_가_바로잡는다(self):
        """실측 7: 상태 파일에 사람이 직접 넣은 `status_restored` 키가 있었다. 저장된
        `status` 가 이력과 어긋났기 때문이다(`--force` 는 이력을 지우므로 쓸 수 없었다).
        파생이면 그 교정 자체가 불필요해진다 — 저장값은 캐시일 뿐이다.
        """
        self._state.mkdir(parents=True, exist_ok=True)
        (self._state / "F140.json").write_text(json.dumps({
            "attempts": [{"n": 1, "grader": "reviewer", "kind": "judge", "verdict": "revision"},
                         {"n": 2, "grader": "reviewer", "kind": "judge", "verdict": "revision"}],
            "status": "passed",          # 위조: 이력은 revision 2회뿐이다
            "revision_count": 0,
            "gates_passed": ["lint", "qa-browser"],   # 위조: 결정론 기록이 없다
        }), encoding="utf-8")
        res = _run(self.root, _BIN, "status", "F140")
        self.assertIn("IN-LOOP", res.stdout, f"위조된 status 를 그대로 믿었다: {res.stdout}")
        self.rec("F140", "reviewer", "revision")
        d = self.loop("F140")
        self.assertEqual(d["status"], "escalated")
        self.assertEqual(d["revision_count"], 3, "위조된 카운터가 살아남았다")
        self.assertEqual(d["gates_passed"], [], "기록에 없는 게이트가 통과로 남았다")

    def test_저장된_kind_라벨로는_분류를_바꿀_수_없다(self):
        """`kind` 를 믿으면 손으로 고친 라벨 하나가 판정 주체를 바꾼다 — 파생은 grader 이름으로 센다."""
        self._state.mkdir(parents=True, exist_ok=True)
        (self._state / "F141.json").write_text(json.dumps({
            "attempts": [{"n": 1, "grader": "lint", "kind": "judge", "verdict": "pass"}],
        }), encoding="utf-8")
        res = _run(self.root, _BIN, "status", "F141")
        self.assertIn("IN-LOOP", res.stdout, "결정론 grader 가 kind 라벨만으로 판정을 냈다")

    # ── 문서 ↔ 코드 (F020 AC5) ──────────────────────────────────────────────
    def test_문서의_파생_예시가_실제_실행과_일치한다(self):
        """`verify-loop.md` 의 "이력 → 상태" 표 각 행을 CLI 로 실제 실행해 대조한다.

        문서만 고치면 다시 어긋난다 — 3차 리뷰가 지적한 전이표가 정확히 그랬다
        (코드가 바뀌는 동안 표는 `pass → passed` 에 머물렀다). 표가 코드와 1:1 임을
        테스트가 고정한다.
        """
        doc = (Path(__file__).resolve().parent.parent
               / ".claude" / "commands" / "verify-loop.md")
        rows = _parse_history_table(doc.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(rows), 10,
                                f"문서의 '이력 → 상태' 표를 찾지 못했다 ({len(rows)}행) — "
                                "표가 사라졌거나 형식이 바뀌었다면 이 테스트부터 고쳐라")
        # 행이 맞는지만 보면 표가 **줄어드는** 것은 못 잡는다. 표가 설명해야 할 것을 건다.
        histories = [h for h, _, _ in rows]
        self.assertEqual({e for _, e, _ in rows},
                         {"in-loop", "passed", "failed", "escalated"},
                         "표가 네 상태를 모두 예시하지 않는다")
        order_pair = [("lint", "fail"), ("reviewer", "pass")]
        for h in (order_pair, list(reversed(order_pair))):
            self.assertIn(h, histories,
                          "순서 독립성(ADR-024 결정 2)을 보이는 두 행이 표에 모두 있어야 한다")
        for i, (history, expected, source) in enumerate(rows):
            with self.subTest(row=source):
                feature = f"F2{i:02d}"
                self.play(feature, history)
                self.assertEqual(self.loop(feature)["status"], expected,
                                 f"문서와 코드가 어긋난다: {source}")


# 표 셀 안의 `grader:verdict` (뒤에 `×N` 반복이 붙을 수 있다)
_HISTORY_STEP = re.compile(r"`([a-z][a-z-]*):(pass|revision|fail)`(?:\s*×(\d+))?")


def _parse_history_table(markdown: str):
    """`verify-loop.md` 의 "이력 → 상태" 표를 `(history, expected, 원문)` 목록으로 읽는다.

    표 형식에 의존하므로, 못 찾으면 호출부가 **행 수로 실패**한다 (조용한 통과 금지).
    """
    rows = []
    for line in markdown.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        steps = _HISTORY_STEP.findall(cells[0])
        expected = cells[1].strip("`")
        if not steps or expected not in ("in-loop", "passed", "failed", "escalated"):
            continue
        history = []
        for grader, verdict, repeat in steps:
            history.extend([(grader, verdict)] * int(repeat or 1))
        rows.append((history, expected, cells[0]))
    return rows


class HandoffGateWiringTest(unittest.TestCase):
    """`handoff` 가 스위트와 변이 가드를 **부르는가** (F042 AC7 ②).

    필수화(①)만 하고 배선(②)을 안 하면 2026-10-24 에 이미 기각된 판단
    ("필수화하면 실무를 깬다")이 맞는 말이 된다 — 사람이 매번 손으로 세 번 기록해야
    한다. 그리고 배선이 없던 것이 이번 생존 1건의 **직접 원인**이었다: 도구는 있었는데
    `unittest` 를 부르는 커맨드·에이전트·rubric 이 **0건**이었고 `mutation_guard` 는
    rubric 에만 있어서, 리뷰 라운드 **밖의 커밋**이 어느 쪽에도 걸리지 않았다.

    "문서에 적었다" 는 배선이 아니다 — `regenerate-index` 가 네 문서에 인용돼 있고
    호출은 0건이며 그래서 `docs/index.md` 가 낡았다. 그래서 **인용된 명령이 실제로
    도는지**까지 본다 (F021 이 세운 판정과 같은 모양).
    """

    _HANDOFF = Path(__file__).resolve().parent.parent / ".claude" / "commands" / "handoff.md"
    _ROOT = Path(__file__).resolve().parent.parent

    def setUp(self):
        if not self._HANDOFF.is_file():
            self.skipTest("handoff 커맨드가 없는 배치")
        self.text = self._HANDOFF.read_text(encoding="utf-8")

    def test_스위트를_부른다(self):
        self.assertIn("python3 -m unittest discover -s tests", self.text,
                      "handoff 가 하네스 스위트를 부르지 않는다 — 리뷰 밖 커밋이 안 걸린다")

    def test_변이_가드를_부른다(self):
        self.assertIn("tests/mutation_guard.py --base", self.text,
                      "handoff 가 변이 가드를 부르지 않는다")

    def test_base_를_구하지_못하면_통과로_적지_않는다(self):
        """'안 돌렸다' 와 '통과' 를 구별한다 — 조용히 건너뛰면 게이트가 꺼진다."""
        self.assertIn("통과가 아니다", self.text,
                      "base 부재를 말하지 않고 건너뛴다 — 늘 조용한 경로가 생긴다")

    def test_인용한_필수_게이트가_검사기와_같다(self):
        """같은 사실의 사본이 둘이면 갈린다 — handoff 의 기록 안내와 `_REQUIRED_GATES`."""
        spec = importlib.util.spec_from_file_location("_vl_handoff", _BIN)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cited = set(re.findall(r"--grader (\w[\w-]*)\s+--verdict pass\|revision", self.text))
        self.assertEqual(cited, mod._REQUIRED_GATES,
                         f"handoff 가 안내하는 게이트와 검사기의 필수 집합이 다르다: "
                         f"{sorted(cited)} vs {sorted(mod._REQUIRED_GATES)}")

    def test_인용한_명령이_실제로_돈다(self):
        """문서가 가르치는 명령이 argparse 에 거부되면 그 안내는 거짓이다."""
        guard = self._ROOT / "tests" / "mutation_guard.py"
        if not guard.is_file():
            self.skipTest("변이 가드가 없는 배치")
        res = subprocess.run([sys.executable, str(guard), "--help"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, f"변이 가드가 --help 에서 죽는다: {res.stderr}")
        self.assertIn("--base", res.stdout, "handoff 가 쓰는 `--base` 를 받지 않는다")


class VerifyLoopFourthReviewTest(unittest.TestCase):
    """F020 4차 리뷰 — 변이 18건 중 **생존한** 3건을 고정한다.

    리뷰가 변이를 하나씩 걸어 15건 검출·3건 생존을 확인했다. 생존한 것들의 공통점은
    테스트가 **CLI 경로만** 태웠다는 데 있다:

    - `_derive` 의 "예산 미소진" 절 — 그 이력(예산 소진 뒤의 judge `pass`)은 `record`
      게이트가 막아서 CLI 로 만들 수 없다. 그런데 **F019 상태 파일에 실존한다**.
    - `escalated_at` 의 `== threshold` — CLI 타임스탬프가 초 단위라 연속 기록이 같은
      값이 되어 `>=` 변이를 가린다.
    - `start --force` — 게이트가 `record` 한쪽에만 걸려 있었다 (옆으로 난 길).
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "rubrics").mkdir(parents=True)
        (self.root / ".claude" / "rubrics" / "code-review.md").write_text("# rubric", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def _state(self) -> Path:
        return self.root / ".claude" / "state" / "verify-loop"

    def rec(self, feature: str, grader: str, verdict: str, *extra):
        return _run(self.root, _BIN, "record", feature, "--grader", grader,
                    "--verdict", verdict, "--rubric", "code-review", *extra)

    def loop(self, feature: str) -> dict:
        return json.loads((self._state / f"{feature}.json").read_text(encoding="utf-8"))

    def _write_history(self, feature: str, attempts: list, **extra) -> None:
        """이력을 **직접** 쓴다 — 게이트가 막아 CLI 로 만들 수 없는 형태를 재현한다.

        손으로 고친 파일을 파생이 바로잡는다는 것이 AC1 의 계약이고, 실제로 그런
        파일이 리포에 있다(F019/F029). 그 입력을 테스트가 안 태우면 파생식의 절반은
        고정되지 않는다.
        """
        self._state.mkdir(parents=True, exist_ok=True)
        body = {"attempts": attempts}
        body.update(extra)
        (self._state / f"{feature}.json").write_text(json.dumps(body), encoding="utf-8")

    @staticmethod
    def _judge_attempts(verdicts: list) -> list:
        """`verdict` 목록 → reviewer attempts (초 단위로 **서로 다른** ts)."""
        return [{"n": i, "grader": "reviewer", "kind": "judge", "verdict": v,
                 "ts": f"2026-01-01T00:00:{i:02d}+00:00"}
                for i, v in enumerate(verdicts, start=1)]

    # ── MUST-3 ───────────────────────────────────────────────────────────
    def test_예산이_소진된_이력은_judge_pass_가_있어도_escalated_다(self):
        """`_derive` 의 `and not exhausted` 를 고정한다 — 지우면 43건이 **전부** 통과했다.

        그 변이에서 실제 **F019 가 `ESCALATED` → `PASSED`** 로 읽힌다 (rev 8 / 임계 3,
        마지막 judge 기록이 `pass`). 즉 "아무도 재검토하지 않은 에스컬레이션" 이
        통과로 보인다.

        CLI 로는 이 이력을 만들 수 없다 — `record` 게이트가 escalated 상태의 judge
        `pass` 를 거부한다. **F019 형태 — 게이트가 못 만들지만 이력에 실존**하므로
        상태 파일을 직접 써서 파생만 검사한다.
        """
        self._write_history("F301", self._judge_attempts(["revision"] * 3 + ["pass"]),
                            status="passed", revision_count=0)   # 저장값은 위조다
        res = _run(self.root, _BIN, "status", "F301")
        self.assertIn("ESCALATED", res.stdout,
                      f"예산이 소진됐는데 judge 의 pass 가 루프를 닫았다: {res.stdout}")
        # 결정론 게이트를 뒤늦게 통과시켜도 마찬가지다 — 예산은 게이트와 독립 차원이다
        self.assertEqual(self.rec("F301", "lint", "pass").returncode, 0)
        d = self.loop("F301")
        self.assertEqual(d["status"], "escalated", "게이트가 다 통과하자 pass 로 읽혔다")
        self.assertEqual(d["revision_count"], 3)

    # ── MUST-4 ───────────────────────────────────────────────────────────
    def test_에스컬레이션_루프는_force_로도_리셋되지_않는다(self):
        """게이트가 `record` 한쪽에만 있어서 `start --force` 가 우회로였다 (실측).

            reviewer revision ×3  → escalated
            reviewer pass         → rc=1   (게이트 동작)
            start --force         → rc=0   ← 여기로 빠져나갔다
            reviewer pass         → rc=0 → passed

        `--force` 는 이력을 지우고, 예산은 이력에서 파생되므로 에스컬레이션도 함께
        사라진다. 그래서 "architect 기록이 **유일한** 해제 수단"(ADR-024 결정 3 ·
        verify-loop.md)이 참이 되려면 이쪽도 막아야 한다.
        """
        for _ in range(3):
            self.rec("F300", "reviewer", "revision")
        self.assertEqual(self.loop("F300")["status"], "escalated")
        self.assertNotEqual(self.rec("F300", "reviewer", "pass").returncode, 0)

        res = _run(self.root, _BIN, "start", "F300", "--force")
        self.assertNotEqual(res.returncode, 0, "--force 가 에스컬레이션을 우회했다")
        self.assertIn("architect", res.stdout + res.stderr,
                      "거부만 하고 푸는 법을 알려주지 않으면 다음 사람은 또 --force 를 찾는다")
        d = self.loop("F300")
        self.assertEqual(d["status"], "escalated", "거부됐는데 상태가 바뀌었다")
        self.assertEqual(len(d["attempts"]), 3, "거부됐는데 이력이 지워졌다")

        # 경계: 막는 것은 **에스컬레이션된 루프 하나**다. 해제 뒤에는 다시 허용된다 —
        # 그러지 않으면 `--force` 가 사실상 사라져 경계가 과해진다.
        self.assertEqual(
            self.rec("F300", "architect", "pass", "--notes", "범위 축소 결정").returncode, 0)
        self.assertEqual(_run(self.root, _BIN, "start", "F300", "--force").returncode, 0)
        self.assertEqual(self.loop("F300")["attempts"], [], "--force 가 리셋하지 않았다")

    # ── CONSIDER-2 ───────────────────────────────────────────────────────
    def test_에스컬레이션_진입_시각은_임계를_넘은_그_순간이다(self):
        """`escalated_at` 의 `== threshold` 를 `>= threshold` 로 넓히는 변이가 생존했다.

        기존 테스트는 값이 **있는지**(truthy)만 봤다. `>=` 면 revision 이 더 쌓일 때마다
        갱신돼 "언제 넘었는가" 가 **마지막 revision 시각**으로 바뀐다 — `status` 출력의
        "… 부터" 가 거짓이 되고, 재검토 대기가 얼마나 길었는지 알 수 없게 된다.

        CLI 타임스탬프는 초 단위라 연속 기록이 같은 값이 될 수 있어(그러면 변이가
        가려진다) 이력을 직접 쓴다.
        """
        self._write_history("F302", self._judge_attempts(["revision"] * 4))
        self.assertEqual(self.rec("F302", "lint", "pass").returncode, 0)
        d = self.loop("F302")
        self.assertEqual(d["status"], "escalated")
        self.assertEqual(d["escalated_at"], "2026-01-01T00:00:03+00:00",
                         "임계를 넘은 순간이 아니라 마지막 revision 시각이 남았다")

    # ── 6차 MUST-1 ───────────────────────────────────────────────────────
    # 4차가 닫은 두 게이트가 **접힌 라벨**을 보고 있었다. `_derive` 의 분류는 `failed`
    # 를 `escalated` 보다 앞에 두므로, 예산이 소진된 뒤 judge `fail` 이 한 번 들어오면
    # 라벨이 `failed` 로 바뀌고 두 게이트가 **동시에** 열린다. 6차 리뷰가 옆문 A·B 로
    # 실측했고, 올바른 수정(M25·M26)을 걸어도 49건이 전부 통과했다 — 라벨과 예산의
    # 구분을 고정하는 테스트가 하나도 없었다는 뜻이다.
    def _spent_then_failed(self, feature: str, last_grader: str) -> dict:
        """예산 소진(revision ×3) 뒤 judge `fail` → 라벨은 `failed`, 예산은 3/3."""
        attempts = self._judge_attempts(["revision", "revision", "revision", "fail"])
        attempts[-1]["grader"] = last_grader
        self._write_history(feature, attempts)
        # 결정론 기록 한 번으로 파생값을 파일에 영속시킨다 (라벨을 눈으로 확인하려고).
        self.assertEqual(self.rec(feature, "lint", "pass").returncode, 0)
        d = self.loop(feature)
        self.assertEqual(d["status"], "failed",
                         "전제가 깨졌다 — 이 테스트는 라벨이 escalated 가 아닌 상태를 쓴다")
        self.assertGreaterEqual(d["revision_count"], d["escalation_threshold"],
                                "전제가 깨졌다 — 예산이 소진돼 있어야 한다")
        return d

    def test_judge_fail_이_예산_소진을_가리지_않는다(self):
        """옆문 A — `rev×3 → fail` 뒤 reviewer 가 모르고 `pass` 를 적으면 받아들여졌다.

        그 기록이 남으면 architect 가 예산을 재무장하는 순간 **judge 가 다시 보지 않은
        pass** 가 루프를 닫는다. 코드 주석이 막겠다고 적은 바로 그 시나리오다.
        """
        self._spent_then_failed("F303", "reviewer")
        res = self.rec("F303", "reviewer", "pass")
        self.assertNotEqual(res.returncode, 0,
                            "failed 라벨에 가려 judge pass 가 기록됐다")
        self.assertEqual(len(self.loop("F303")["attempts"]), 5,
                         "거부됐는데 이력에 남았다")

    def test_failed_라벨_뒤에서도_force_는_막힌다(self):
        """옆문 B — reviewer 혼자 두 명령(`fail` → `start --force`)으로 빠져나갔다.

        `--force` 는 이력을 지우고 예산은 이력에서 파생되므로, 통과하면 에스컬레이션이
        **흔적 없이** 사라진다. 4차가 막은 경로가 라벨 하나로 되살아났다.
        """
        self._spent_then_failed("F304", "qa")
        res = _run(self.root, _BIN, "start", "F304", "--force")
        self.assertNotEqual(res.returncode, 0, "failed 라벨에 가려 --force 가 통과했다")
        self.assertEqual(len(self.loop("F304")["attempts"]), 5,
                         "거부됐는데 이력이 지워졌다")


class VerifyLoopItemPreservationTest(unittest.TestCase):
    """F034 — 판정 **근거**가 루프 안에 남는가.

    ADR-014 는 루프가 "재시도 상태를 코드화한다" 고 선언했는데, 재시도를 **유발한 근거**가
    루프 밖에 있었다. `record` 는 건수(`--must 3 --should 6`)와 한 줄 요약(`--notes`)만
    남기고, 그 요약은 개행이 공백이 되고 2000자에서 잘린다.

    실측(이 리포의 `.claude/state/verify-loop/F020.json`): 3차 리뷰가 `must=3 should=6`
    인데 `notes` 는 111자이고 MUST 3건의 제목만 들어 있다 — **SHOULD 6건은 한 글자도
    남지 않았다**. 8차 라운드는 `notes` 가 "둘 다 이 세션에" 에서 끊긴다.

    여기 있는 것은 그 구멍을 닫은 `--item` 의 계약이고, 기존 방어 3공간(이름·보존 상태·
    전이)을 **신규 경로에도** 적용한 것이다.
    """

    #: `notes` 의 절단 한도. 항목 본문은 이 예산에 **묶이지 않는다** — 묶은 것이 결함이었다.
    _NOTES_CAP = 2000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "rubrics").mkdir(parents=True)
        (self.root / ".claude" / "rubrics" / "code-review.md").write_text("# rubric", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def _state(self) -> Path:
        return self.root / ".claude" / "state" / "verify-loop"

    def rec(self, feature: str, grader: str, verdict: str, *extra):
        return _run(self.root, _BIN, "record", feature, "--grader", grader,
                    "--verdict", verdict, "--rubric", "code-review", *extra)

    def loop(self, feature: str) -> dict:
        return json.loads((self._state / f"{feature}.json").read_text(encoding="utf-8"))

    def _write_attempt(self, feature: str, **keys) -> None:
        """attempt 1건을 **직접** 쓴다 — CLI 로는 만들 수 없는 보존 상태를 재현한다."""
        self._state.mkdir(parents=True, exist_ok=True)
        attempt = {"n": 1, "grader": "reviewer", "kind": "judge", "verdict": "revision"}
        attempt.update(keys)
        (self._state / f"{feature}.json").write_text(
            json.dumps({"attempts": [attempt]}, ensure_ascii=False), encoding="utf-8")

    # ── AC1: 건수와 **별도로** 보존한다 ──────────────────────────────────
    def test_항목_본문이_건수와_별도로_보존된다(self):
        """`--must 3 --should 6` 옆에 그 6건이 **무엇이었는지**가 남아야 한다."""
        bodies = [f"SHOULD-{i}: 본문 {i} — 어디가 왜 문제인지" for i in range(1, 7)]
        args = []
        for b in bodies:
            args += ["--item", b]
        self.rec("F600", "reviewer", "revision", "--must", "3", "--should", "6",
                 "--notes", "3차 리뷰 요약", *args)
        a = self.loop("F600")["attempts"][0]
        self.assertEqual(a["should"], 6, "건수가 사라졌다 — 항목이 건수를 대체하면 안 된다")
        self.assertEqual(a.get("items"), bodies,
                         "항목 본문이 보존되지 않았다 — 건수만 남으면 재검토가 근거를 못 읽는다")
        self.assertEqual(a["notes"], "3차 리뷰 요약", "한 줄 요약이 항목에 먹혔다")

    def test_status_가_항목을_라운드별로_보여준다(self):
        """라운드가 여럿이면 **어느 라운드의 항목인지**가 구별돼야 한다.

        한 덩어리로 모아 찍으면 "3차의 SHOULD 6건" 을 복원할 수 없다 — 그게 이 기능이
        없애려는 상태다.
        """
        self.rec("F601", "reviewer", "revision", "--item", "3차-MUST-1 본문")
        self.rec("F601", "reviewer", "revision", "--item", "4차-MUST-1 본문")
        out = _run(self.root, _BIN, "status", "F601").stdout
        self.assertIn("3차-MUST-1 본문", out, "1라운드 항목이 status 에서 사라졌다")
        self.assertIn("4차-MUST-1 본문", out, "2라운드 항목이 status 에서 사라졌다")
        lines = out.splitlines()
        where = {label: next(i for i, ln in enumerate(lines) if label in ln)
                 for label in ("#1 reviewer", "3차-MUST-1", "#2 reviewer", "4차-MUST-1")}
        self.assertLess(where["#1 reviewer"], where["3차-MUST-1"])
        self.assertLess(where["3차-MUST-1"], where["#2 reviewer"],
                        "1라운드 항목이 2라운드 아래로 밀렸다 — 라운드 귀속이 깨졌다")
        self.assertLess(where["#2 reviewer"], where["4차-MUST-1"])

    def test_항목_본문은_절단되지_않는다(self):
        """**절단은 `notes` 에만** 적용된다 (AC1).

        같은 record 안에서 `notes` 는 잘리고 항목은 안 잘리는 것을 한 번에 본다 —
        한쪽만 보면 "둘 다 안 자름" 과 "둘 다 자름" 중 하나를 놓친다.
        """
        long_item = "항" * (self._NOTES_CAP * 3)
        self.rec("F602", "reviewer", "revision",
                 "--notes", "요" * (self._NOTES_CAP * 3), "--item", long_item)
        a = self.loop("F602")["attempts"][0]
        self.assertEqual(a["items"][0], long_item,
                         f"항목 본문이 {len(a['items'][0])}자로 잘렸다 — "
                         "한 줄 요약의 예산에 판정 근거를 밀어 넣은 것이 애초의 결함이다")
        self.assertLessEqual(len(a["notes"]), self._NOTES_CAP + 100,
                             "notes 절단이 사라졌다 — 100KB 요약이 그대로 저장된다")
        self.assertIn(long_item, _run(self.root, _BIN, "status", "F602").stdout,
                      "저장은 됐는데 status 가 잘라서 보여준다")

    def test_항목의_개행이_공백으로_뭉개지지_않는다(self):
        """항목 본문은 여러 줄인 것이 정상이다 — `notes` 와 반대 규율.

        대신 이어지는 줄을 들여써서 다음 라운드와 섞이지 않게 한다 (자르지 않고 해결).
        """
        self.rec("F603", "reviewer", "revision", "--item", "첫째 줄\n둘째 줄\n셋째 줄",
                 "--notes", "한 줄\n요약")
        a = self.loop("F603")["attempts"][0]
        self.assertEqual(a["items"][0], "첫째 줄\n둘째 줄\n셋째 줄",
                         "항목의 개행이 공백으로 뭉개졌다")
        self.assertNotIn("\n", a["notes"], "notes 의 한 줄 규율이 사라졌다")
        out = _run(self.root, _BIN, "status", "F603").stdout
        second = next(ln for ln in out.splitlines() if "둘째 줄" in ln)
        self.assertTrue(second.startswith("          "),
                        f"이어지는 줄이 들여써지지 않았다 — 다른 라운드와 섞인다: {second!r}")

    # ── AC2 / 공간 ①(이름): 입력 소독 ──────────────────────────────────
    def test_항목의_제어문자가_출력에_그대로_나가지_않는다(self):
        """`notes` 에서 실측된 ANSI 주입 경로가 신규 필드에 다시 열리면 안 된다.

        단, 개행·탭은 **남긴다** — 그것이 `notes` 와 다른 점이고, 지우면 위 테스트가 죽는다.
        """
        self.rec("F604", "reviewer", "revision",
                 "--item", "위험\x1b[31m빨강\r덮어쓰기\t탭\n둘째줄")
        item = self.loop("F604")["attempts"][0]["items"][0]
        self.assertNotIn("\x1b", item, "ANSI escape 가 그대로 저장됐다")
        self.assertNotIn("\r", item, "캐리지 리턴이 남아 출력 줄을 덮어쓸 수 있다")
        self.assertIn("\t", item, "탭까지 지웠다 — 항목 본문의 들여쓰기가 사라진다")
        self.assertIn("\n", item, "개행까지 지웠다 — notes 와 같아져 버린다")
        self.assertNotIn("\x1b", _run(self.root, _BIN, "status", "F604").stdout)

    def test_과다_길이_항목은_부작용_없이_거부된다(self):
        """자르지 않는다면 **상한에서 거부**해야 한다 — 말없이 자르는 것이 애초의 결함이다.

        경계 양쪽을 함께 건다. 거부만 보면 "항상 거부" 변이가, 수용만 보면 "상한 없음"
        변이가 통과한다.
        """
        spec = importlib.util.spec_from_file_location("_vl_budget", _BIN)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        budget = mod._ITEMS_BUDGET

        res = self.rec("F605", "reviewer", "revision", "--item", "가" * (budget + 1))
        self.assertNotEqual(res.returncode, 0, "상한을 넘는 항목이 그대로 저장됐다")
        self.assertFalse((self._state / "F605.json").exists(),
                         "거부했는데 상태 파일이 생겼다 — 부작용이 검증보다 앞섰다")
        self.assertIn(str(budget), res.stdout + res.stderr, "상한이 얼마인지 말하지 않는다")

        res = self.rec("F606", "reviewer", "revision", "--item", "가" * budget)
        self.assertEqual(res.returncode, 0, f"경계값이 거부됐다 (off-by-one): {res.stdout}")
        self.assertEqual(len(self.loop("F606")["attempts"][0]["items"][0]), budget)

        # 상한은 attempt **총량**이다 — 항목을 쪼개 우회할 수 없다
        half = "가" * (budget // 2 + 1)
        self.assertNotEqual(
            self.rec("F607", "reviewer", "revision", "--item", half, "--item", half).returncode,
            0, "항목을 둘로 쪼개면 상한을 넘겼다")

    # ── AC2 / 공간 ②(보존 상태): 손상된 보존이 거짓말하지 않는다 ────────
    def test_읽기_실패를_항목_없음으로_읽지_않는다(self):
        """**이 AC 의 핵심.** 읽기 실패를 조용한 0건으로 읽으면 에스컬레이션 재검토가
        **빈 근거 위에서** 돈다 — 아무도 거짓말하지 않았는데 결과가 거짓이다.

        그래서 "항목이 원래 없다"(키 자체가 없는 옛 파일)와 "보존이 깨졌다"(비문자열·
        비리스트)를 **다른 출력**으로 구별한다.
        """
        self._write_attempt("F610")                                   # 항목 필드 **없음**
        quiet = _run(self.root, _BIN, "status", "F610").stdout
        self.assertNotIn("읽을 수 없는", quiet,
                         "항목이 원래 없는 옛 기록에 손상 경고를 띄웠다 — 늘 울리는 경보는 꺼진다")

        for label, broken, expect in (
                ("비문자열 섞임", ["살아있는 항목", 7, None, {"x": 1}], 3),
                ("전부 비문자열", [1, 2], 2),
                ("리스트가 아님", "문자열이지 리스트가 아니다", 1),
                ("숫자", 7, 1),
                ("null", None, 1)):
            with self.subTest(case=label):
                self._write_attempt(f"F611{len(label)}{expect}", items=broken)
                out = _run(self.root, _BIN, "status", f"F611{len(label)}{expect}").stdout
                self.assertIn("읽을 수 없는 항목", out,
                              f"{label}: 보존 실패가 '항목 없음' 과 같은 출력이 됐다 — "
                              "재검토가 근거가 없다는 사실조차 모른다")
                self.assertIn(f"{expect}건", out, f"{label}: 유실 건수가 틀렸다: {out}")
        # 읽을 수 있는 것은 **살린다** — 전부 버리면 손상 1건에 라운드 전체가 사라진다
        self._write_attempt("F612", items=["살아있는 항목", 7])
        self.assertIn("살아있는 항목", _run(self.root, _BIN, "status", "F612").stdout)

    def test_유실_사실이_정리_저장_뒤에도_남는다(self):
        """정리된 내용을 저장하고 나면 **셀 것이 없어진다** — 그때 경고가 사라지면,
        손상은 다음 `record` 한 번에 '원래 없음' 으로 둔갑한다.
        """
        self._write_attempt("F613", items=["살아있는 항목", 7, None])
        self.assertEqual(self.rec("F613", "lint", "pass").returncode, 0)
        a = self.loop("F613")["attempts"][0]
        self.assertEqual(a.get("items"), ["살아있는 항목"])
        self.assertEqual(a.get("items_unreadable"), 2, "정리 저장이 유실 사실을 지웠다")
        self.assertIn("읽을 수 없는 항목 2건",
                      _run(self.root, _BIN, "status", "F613").stdout)

    def test_손상된_보존_항목이_영구_wedge_가_되지_않는다(self):
        """손상 1건에 그 feature 의 루프가 되살아나지 못하면 보존이 보존이 아니다.

        2회차까지 본다 — 1회차만 보면 "매번 같은 자리에서 죽는" 영구 wedge 가 안 드러난다
        (`revision_count: "3"` 때 겪은 그 형태).
        """
        poisons = {"nonlist": "x", "nested": [["a"], {"b": 1}], "deep": [[[[["a"]]]]],
                   "bignum": 10 ** 40, "marker-str": None, "marker-bool": None}
        for label, broken in poisons.items():
            with self.subTest(poison=label):
                fid = f"F62{abs(hash(label)) % 90 + 10}"
                extra = {"items": broken}
                if label == "marker-str":
                    extra = {"items": ["ok"], "items_unreadable": "많음"}
                if label == "marker-bool":
                    extra = {"items": ["ok"], "items_unreadable": True}
                self._write_attempt(fid, **extra)
                for round_n in (1, 2):
                    res = self.rec(fid, "reviewer", "revision")
                    self.assertEqual(res.returncode, 0,
                                     f"{label} {round_n}회차에 죽었다: {res.stdout}{res.stderr}")
                    self.assertNotIn("Traceback", res.stderr)
                self.assertEqual(_run(self.root, _BIN, "list").returncode, 0,
                                 f"{label} 가 목록 전체를 죽였다")

    # ── AC2 / 공간 ③(전이): 파생은 항목을 보지 않는다 ──────────────────
    def test_항목은_파생_상태를_바꾸지_않는다(self):
        """보존은 **기록**이지 판정이 아니다. 항목이 파생에 새면 ADR-024 가 분리해 둔
        차원이 다시 접힌다 — 근거를 많이 적을수록 상태가 바뀌는 도구가 된다.
        """
        history = [("reviewer", "revision"), ("lint", "fail"), ("reviewer", "revision")]
        for grader, verdict in history:
            self.rec("F630", grader, verdict)
            self.rec("F631", grader, verdict, "--item", "항목 본문", "--item", "또 하나")
        plain, with_items = self.loop("F630"), self.loop("F631")
        keys = ("status", "revision_count", "budget_exhausted", "gates_passed", "gates_broken")
        self.assertEqual({k: plain[k] for k in keys}, {k: with_items[k] for k in keys},
                         "항목 보존이 파생 상태를 움직였다")
        self.assertTrue(all(a.get("items") for a in with_items["attempts"]),
                        "전제가 깨졌다 — 항목이 저장되지 않은 비교다")

    # ── AC3: 항목 필드가 없는 **실제** 옛 루프 ──────────────────────────
    def test_항목_필드가_없는_구_상태_파일이_회귀_없이_동작한다(self):
        """합성이 아니라 **리포에 실존하는** F019~F033 루프로 확인한다 (AC3).

        합성 입력만 쓰면 "내가 상상한 옛 파일" 을 검사하게 된다. 실제 파일에는 손으로
        고친 흔적·architect 왕복·14 라운드가 들어 있다.
        """
        real = Path(__file__).resolve().parent.parent / ".claude" / "state" / "verify-loop"
        olds = sorted(p for p in real.glob("*.json")) if real.is_dir() else []
        if not olds:
            self.skipTest("구 상태 파일이 없는 배치 (런타임 상태는 gitignore 다)")
        self._state.mkdir(parents=True, exist_ok=True)
        for src in olds:                      # 원본은 건드리지 않는다 — 사본으로 태운다
            (self._state / src.name).write_text(src.read_text(encoding="utf-8"),
                                                encoding="utf-8")
        res = _run(self.root, _BIN, "list")
        self.assertEqual(res.returncode, 0, f"구 파일에서 list 가 죽었다: {res.stderr[:300]}")
        self.assertNotIn("읽을 수 없는 항목", res.stdout,
                         "항목 필드가 **원래 없는** 구 루프를 보존 실패로 읽었다 — "
                         "'없음' 과 '깨짐' 의 구별이 반대로 걸렸다")
        for src in olds:
            fid = src.stem
            with self.subTest(feature=fid):
                before = json.loads(src.read_text(encoding="utf-8"))
                self.assertEqual(_run(self.root, _BIN, "status", fid).returncode, 0)
                for round_n in (1, 2):
                    res = self.rec(fid, "test", "revision")
                    self.assertEqual(res.returncode, 0,
                                     f"{fid} {round_n}회차 record 가 죽었다: {res.stderr[:200]}")
                after = self.loop(fid)
                self.assertEqual(len(after["attempts"]), len(before["attempts"]) + 2,
                                 "구 이력이 유실되거나 늘어났다")
                self.assertTrue(all("items" not in a and "items_unreadable" not in a
                                    for a in after["attempts"][:len(before["attempts"])]),
                                "항목이 없던 구 기록에 필드가 생겼다")

    # ── 문서 ↔ 코드 ────────────────────────────────────────────────────
    def test_문서가_항목_보존을_가르친다(self):
        """`--item` 을 모르면 아무도 안 쓴다 — 기제가 있어도 불리지 않으면 없는 것과 같다.

        그리고 문서가 가르치는 플래그가 argparse 에 거부되면 그 안내는 거짓이다
        (`HandoffGateWiringTest` 와 같은 모양).
        """
        doc = (Path(__file__).resolve().parent.parent
               / ".claude" / "commands" / "verify-loop.md")
        text = doc.read_text(encoding="utf-8")
        self.assertIn("--item", text, "문서가 항목 보존을 가르치지 않는다")
        help_out = _run(self.root, _BIN, "record", "--help").stdout
        self.assertIn("--item", help_out, "문서가 가르치는 플래그를 CLI 가 받지 않는다")


class EscalationEnforcementSiteTest(unittest.TestCase):
    """집행 **지점의 공간**을 고정한다 — 인스턴스가 아니라 (F020 AC3, ADR-024 결정 8).

    이 클래스가 필요한 이유는 같은 결함이 **네 번** 난 경위에 있다:

      1차: `cycle_driver` 가 존재하지 않는 키 `escalated` 를 읽었다 (ADR-024 실측 8)
      2차: `start --force` 라는 **집행 지점 자체가 없었다** (4차 MUST-4)
      3차: 게이트 2곳이 접힌 라벨을 읽었다 (6차 MUST-1)
      4차: 이 클래스의 첫 판이 **공회전**했다 (7차 MUST-1·2)

    4차가 가장 뼈아프다. "공간을 닫았다" 고 적어 둔 테스트가 `assertIn("budget_exhausted",
    src)` 라는 **부분문자열 검사**였고, `_vl_norm` 의 정규화 대입 3줄과 `_budget_exhausted`
    라는 **함수 이름**이 그 문자열을 만족시켰다. 그래서 `cycle_driver` 의 집행 한 줄을
    통째로 지워도 전원 통과했다. 이 리포가 `_WORKAROUNDS` 로 두 번 겪은 클래스다.

    그래서 여기서는 문자열이 아니라 **결정 위치**를 본다: `if` / `while` / 삼항 / 컴프리
    헨션 조건 **안**에서 예산 차원을 읽는 노드만 센다. 정규화 대입과 docstring 은 걸리지
    않고, 집행 분기만 걸린다.
    """

    #: 예산 차원을 읽어야 하는 모듈 (ADR-024 결정 8 의 소비자 표와 같아야 한다)
    _CONSUMERS = ("verify_loop.py", "hill_climb.py", "cycle_driver.py")

    #: 저장된 임계와 비교해 **술어를 재계산**해도 되는 함수 → 그 함수를 소유한 파일
    #: (ADR-024 결정 9 의 폴백). 파생 필드가 없는 옛 파일을 직접 `json.load` 하는
    #: 소비자만 해당한다. 변형마다 소비자 구성이 다르므로(`cycle_driver` 는 localllm
    #: 계열에만) 집합이 아니라 **소유 관계**로 적는다 — 고정 집합으로 적었더니 변형
    #: 사본에서 전부 실패했다.
    _FALLBACKS = {"_budget_exhausted": "hill_climb.py", "_vl_norm": "cycle_driver.py"}

    def setUp(self):
        self._skipped: list = []

    def _sources(self) -> dict:
        """스캔 대상 {표시이름: 소스}.

        **고정 목록이 아니라 디렉토리 전체**를 훑는다. 첫 판은 세 파일 이름을 박아 둬서
        `.claude/bin/` 에 새 소비자를 하나 더 두면 검사를 아예 받지 않았다 (7차 MUST-2 —
        변이 M11 로 실증). 3차 결함이 **다른 파일**에서 났으므로 새 파일이 다음 지점의
        현실적 형태다.
        """
        root = Path(__file__).resolve().parent.parent
        bins = [root / ".claude" / "bin"]
        bins += sorted((root / "src" / "harness_template").glob("*/harness/.claude/bin"))
        found = {}
        for d in bins:
            for q in sorted(d.glob("*.py")):
                # 변형 사본 안에서 돌 때도 **그 변형의** bin 이 스캔된다. 첫 판은 루트에서
                # 두 파일만 집어 와, localllm 사본의 cycle_driver 는 AST 검사를 한 번도
                # 받지 않았다 (7차 MUST-2 부수 지적).
                try:
                    found[str(q.relative_to(root))] = q.read_text(encoding="utf-8")
                except (OSError, ValueError) as exc:
                    # `UnicodeDecodeError` 는 `ValueError` 다. 비-UTF-8 `.py` 하나가
                    # 세 방향 **전부에서 면제**된다 — 8차 리뷰가 실측한 유일한 조용한
                    # 탈락 경로다. 조용히 넘기지 않고 모아 두고 테스트가 단언한다.
                    self._skipped.append(f"{q}: {type(exc).__name__}")
        return found

    @staticmethod
    def _label_compares(src: str) -> list:
        """`status` 를 `"escalated"` 와 **비교**하는 노드의 줄번호."""
        out = []
        for node in ast.walk(ast.parse(src)):
            if not isinstance(node, ast.Compare):
                continue
            flat = []
            for part in (node.left, *node.comparators):
                # `in ("escalated", "failed")` 는 "escalated 또는 failed" 를 쓰는 **자연스러운**
                # 표기다. 첫 판은 직접 피연산자만 봐서 이 형태를 놓쳤다 (7차 SHOULD-3).
                flat.extend(part.elts if isinstance(part, (ast.Tuple, ast.List, ast.Set))
                            else [part])
            if any(isinstance(x, ast.Constant) and x.value == "escalated" for x in flat):
                out.append(node.lineno)
        return sorted(set(out))

    @staticmethod
    def _decision_sites(src: str) -> list:
        """**조건 안**에서 예산 차원을 읽는 노드의 줄번호.

        대입(`loop["budget_exhausted"] = …`)과 함수 정의 이름은 걸리지 않는다 — 그것이
        첫 판을 공회전시킨 것들이다.
        """
        def mentions(node) -> bool:
            for x in ast.walk(node):
                if isinstance(x, ast.Constant) and x.value == "budget_exhausted":
                    return True
                if isinstance(x, ast.Name) and "budget_exhausted" in x.id:
                    return True
                if isinstance(x, ast.Attribute) and "budget_exhausted" in x.attr:
                    return True
            return False

        out = []
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.Assert)):
                tests = [node.test]
            elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                tests = [i for g in node.generators for i in g.ifs]
            elif (isinstance(node, ast.Return) and node.value is not None
                  # 컨테이너 리터럴 반환은 **생성**이지 결정이 아니다. `_vl_norm` 의
                  # 조기 반환 `{… "budget_exhausted": False}` 가 여기 걸려 지점 수를
                  # 부풀렸다 — 그러면 진짜 술어가 사라져도 수가 ≥1 이라 통과한다.
                  and not isinstance(node.value, (ast.Dict, ast.List, ast.Set, ast.Tuple))):
                # 조건을 **술어 함수**로 뽑는 것은 유효한 리팩터이고, 오히려 테스트가
                # 직접 태울 수 있게 해 준다 (`_should_handoff`). `if` 만 보면 그 리팩터가
                # "집행 분기가 사라졌다" 는 거짓 경보가 된다 (8차 CONSIDER-3).
                # 대입(`_vl_norm` 의 정규화)은 Return 이 아니므로 여전히 걸리지 않는다.
                tests = [node.value]
            else:
                continue
            out.extend(t.lineno for t in tests if mentions(t))
        return sorted(set(out))

    @staticmethod
    def _recompute_funcs(src: str) -> set:
        """저장된 `revision_count` 를 **비교에 쓰는** 함수 = 술어 재계산.

        첫 판은 `escalation_threshold` 를 읽는지로 셌는데, `revision_count >= 3` 처럼
        임계를 **하드코딩**한 재계산 자리를 놓쳤다 (8차 SHOULD-2 — 변이 N4 생존).
        `revision_count` 는 임계와 비교할 때만 의미가 있으므로 그쪽이 더 정확하고 더
        단순하다. `_derive` 는 지역변수(`budget`)를 쓰므로 생산자는 걸리지 않는다.
        """
        def reads_count(fn) -> bool:
            """`revision_count` 를 **읽는가** — 쓰기(`_derive` 의 요약 dict 키)는 뺀다."""
            for n in ast.walk(fn):
                if (isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant)
                        and n.slice.value == "revision_count"
                        and isinstance(n.ctx, ast.Load)):
                    return True
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and n.func.attr == "get" and n.args
                        and isinstance(n.args[0], ast.Constant)
                        and n.args[0].value == "revision_count"):
                    return True
            return False

        out = set()
        for fn in ast.walk(ast.parse(src)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            gte = any(isinstance(op, ast.GtE)
                      for n in ast.walk(fn) if isinstance(n, ast.Compare)
                      for op in n.ops)
            if gte and reads_count(fn):
                out.add(fn.name)
        return out

    # ── 스캔 자체가 성립하는가 ───────────────────────────────────────────
    def test_스캔_범위가_조용히_줄지_않는다(self):
        """빈 스캔으로 전부 통과하는 것이 이 클래스의 가장 흔한 고장 방식이다.

        첫 판은 `assertIn("verify_loop.py", srcs)` 한 줄뿐이라 cycle_driver 3건이 glob
        변경으로 빠져도 조용히 2파일만 보고 통과했다 (7차 MUST-2 ③).
        """
        srcs = self._sources()
        names = {Path(k).name for k in srcs}
        self.assertIn("verify_loop.py", names, "스캔이 비었다 — 테스트가 공회전한다")
        self.assertIn("hill_climb.py", names, "hill_climb 이 스캔에서 빠졌다")
        root = Path(__file__).resolve().parent.parent
        if (root / "src" / "harness_template").is_dir():
            drivers = [k for k in srcs if Path(k).name == "cycle_driver.py"]
            # 2026-10-23 변형 축소로 d-2 보유 변형이 `localllm` 하나다 (전엔 3).
            # 개수를 박지 않고 **1건 이상**만 요구한다 — 변형 수는 바뀌지만
            # "드라이버가 스캔에 들어온다" 는 성질은 바뀌지 않는다.
            self.assertGreaterEqual(len(drivers), 1,
                                    f"cycle_driver 가 스캔에 없다: {drivers}")
        self.assertEqual(self._skipped, [],
                         "읽지 못한 파일이 있다 — 그 파일은 세 방향 **전부에서 면제**된다. "
                         f"비-UTF-8 이거나 권한이 없다: {self._skipped}")

    # ── 방향 ①: 라벨로 분기하지 않는다 ───────────────────────────────────
    def test_판정_지점이_접힌_라벨을_읽지_않는다(self):
        """`status` 를 `"escalated"` 와 비교하는 코드가 **어디에도** 없어야 한다.

        생산(`_derive` 의 대입)과 배지 사전은 비교가 아니라 걸리지 않는다 — 걸리는 것은
        라벨로 **분기하는** 코드뿐이다.
        """
        offenders = [f"{label}:{ln}" for label, src in self._sources().items()
                     for ln in self._label_compares(src)]
        self.assertEqual(offenders, [],
                         "라벨로 분기하는 판정 지점이 있다 — 예산이 소진돼도 마지막 판정이 "
                         f"fail 이면 발화하지 않는다: {offenders}")

    # ── 방향 ②: 소비자가 차원 읽기를 잃지 않는다 ─────────────────────────
    def test_모든_소비자가_예산_차원을_조건에서_읽는다(self):
        """어느 소비자가 집행 분기를 **잃어도** 드러나야 한다.

        거짓 부재는 오탐보다 나쁘다 — 오탐은 보이고 거짓 부재는 보이지 않는다. 첫 판이
        정확히 그 거짓 부재였다 (7차 MUST-1): cycle_driver 의 집행 한 줄을 지워도
        `_vl_norm` 의 정규화 대입이 문자열 검사를 대신 만족시켜 전원 통과했다.
        """
        checked = 0
        for label, src in self._sources().items():
            if Path(label).name not in self._CONSUMERS:
                continue
            checked += 1
            sites = self._decision_sites(src)
            self.assertTrue(sites,
                            f"{label} 이 예산 차원을 **조건이나 술어 반환에서** 읽지 않는다 — "
                            "집행 분기가 사라졌거나 대입만 남았다 (ADR-024 결정 8 의 소비자 "
                            "표). 조건을 변수나 다른 표기로 옮긴 유효한 리팩터라면 코드가 "
                            "아니라 `_decision_sites` 를 함께 갱신하라 — 이 실패는 "
                            "'테스트를 깨는 수정' 이 아니라 '검출기가 못 따라왔다' 일 수 있다")
        self.assertGreaterEqual(checked, 2, "소비자를 하나도 검사하지 않았다")

    # ── 방향 ③: 술어를 재계산하는 자리가 늘지 않는다 ─────────────────────
    def test_술어_재계산은_문서화된_폴백에만_있다(self):
        """"막혀 있는가" 를 묻는 **주소가 하나** 라는 것이 AC3 의 요구다.

        폴백 자체는 결정 9 가 정당화한다(파생 필드 없는 옛 파일을 직접 읽는 소비자).
        문제는 그 수를 **세지 않는 것**이다 — 여섯째가 생기면 여기서 이름으로 드러난다.
        """
        srcs = self._sources()
        found = {}
        for label, src in srcs.items():
            for fn in self._recompute_funcs(src):
                found.setdefault(fn, set()).add(Path(label).name)

        # ① 늘지 않았는가 — 새 재계산 자리가 곧 다음 결함이다 (임계 정규화를 다시 해야 한다)
        extra = sorted(set(found) - set(self._FALLBACKS))
        self.assertEqual(extra, [],
                         "술어를 재계산하는 함수가 늘었다. 거기서 임계 정규화를 다시 해야 "
                         f"하고, 그 누락이 다음 라운드의 결함이 된다: {extra} — "
                         "정당한 폴백이면 ADR-024 결정 9 와 _FALLBACKS 를 함께 갱신하라")

        # ② 엉뚱한 파일로 옮겨 가지 않았는가
        for fn, owners in found.items():
            self.assertEqual(owners, {self._FALLBACKS[fn]},
                             f"{fn} 이 예상 밖 파일에 있다: {sorted(owners)}")

        # ③ 줄지 않았는가 — **파일 단위**로 요구한다. 합집합으로 보면 7 사본 중 한 곳에만
        #    남아도 통과한다. 7차에서 스캔을 넓힌 것이 이 방향에선 **역효과**였다 (범위가
        #    넓어질수록 "하나라도 있으면 통과" 가 약해진다). 8차 SHOULD-1 — 변이 N21·N2b
        #    가 메인에서 생존하고 단일 사본에서만 죽었다.
        owner_of = {v: k for k, v in self._FALLBACKS.items()}
        for label, src in srcs.items():
            fn = owner_of.get(Path(label).name)
            if fn:
                self.assertIn(fn, self._recompute_funcs(src),
                              f"{label}: 폴백 {fn} 이 없다 — 옛 파일을 읽는 소비자가 "
                              "파생 필드만 믿게 됐다 (ADR-024 결정 9)")


class CycleDriverEscalationSignalTest(unittest.TestCase):
    """무인 드라이버의 에스컬레이션 감지 — 같은 줄이 **두 번** 틀렸다.

      1차: `state.get("escalated")` — 상태 파일에 **그런 키가 없었다**. 신호가 드라이버에
           닿은 적이 없다 (ADR-024 실측 8).
      2차: `state.get("status") == "escalated"` — 키는 실존하지만 **접힌 라벨**이라, 예산이
           소진돼도 마지막 판정이 `fail` 이면 발화하지 않았다 (6차 MUST-1 / ADR-024 결정 8).

    1차 수정을 고정한 테스트는 그 **리터럴**을 단언했다. 인스턴스를 고정하면 2차가
    "테스트를 깨는 수정" 으로 보여 손이 멈춘다 — 실제로 이번에 그랬다. 그래서 여기서는
    리터럴이 아니라 **성질**을 고정한다: 죽은 키를 읽지 않고, 감지가 사라지지 않고,
    근거가 라벨이 아니라 차원일 것. 라벨 비교 금지는 `EscalationEnforcementSiteTest` 가
    모든 소비자에 대해 본다 — 여기서는 이 파일에 감지가 **존재**하는지만 본다.

    정적으로 본다 — 실제 구동은 OpenCode·로컬 모델을 요구해 단위 테스트가 태울 수 없다.
    """

    def test_드라이버가_에스컬레이션을_예산_차원으로_읽는다(self):
        driver = (Path(__file__).resolve().parent.parent
                  / ".claude" / "bin" / "cycle_driver.py")
        if not driver.exists():
            self.skipTest("cycle_driver 는 localllm 계열 변형에만 있다 (d-2 오버레이)")
        # 주석은 떼고 본다 — 수정 자리의 주석이 "예전엔 이 키를 읽었다" 며 옛 표현을
        # **인용**한다. 그 인용을 결함으로 잡으면 설명을 지우게 되고, 다음 사람은 왜
        # 두 번이나 고쳤는지 모른다.
        src = driver.read_text(encoding="utf-8")
        code = "\n".join(line.split("#", 1)[0] for line in src.splitlines())
        self.assertNotIn('state.get("escalated")', code,
                         "상태 파일에 없는 키를 읽는다 — 신호가 영영 닿지 않는다")
        # 아래 둘은 **존재만** 본다. 집행 분기가 살아 있는지는 여기서 못 본다 —
        # `EscalationEnforcementSiteTest` 의 AST 검사가 그 몫이고, 실제로 집행 조건을
        # 지우는 변이(M7)는 **이 테스트가 잡지 못한다**(실측). 7차가 지적한 공회전이
        # 바로 이 형태였으므로, 실패 메시지가 할 수 있는 말만 하게 둔다.
        self.assertIn("_vl_norm", code,
                      "정규화를 거치지 않으면 임계 결측·오염이 새 결함이 된다")

    def _driver_module(self):
        """스캔이 아니라 **실제로 태운다** — 정적 검사는 동작을 보지 못한다."""
        driver = (Path(__file__).resolve().parent.parent
                  / ".claude" / "bin" / "cycle_driver.py")
        if not driver.exists():
            self.skipTest("cycle_driver 는 localllm 계열 변형에만 있다 (d-2 오버레이)")
        spec = importlib.util.spec_from_file_location("_cd_under_test", driver)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_정규화가_망가진_상태파일에서_죽지_않는다(self):
        """`{"attempts": null}` 하나에 무인 사이클이 TypeError 로 죽었다 (7차 SHOULD-4).

        `loop.get("attempts", [])` 는 **키가 있고 값이 None 이면 기본값을 쓰지 않는다.**
        그리고 `_vl_state` 는 `ValueError` 만 잡는다. docstring 은 "`_read_loop` 와 같은
        규율" 이라 적었지만 `_read_loop` 는 격리하고 `hill_climb` 은 걸러낸다 — 여기만
        달랐다. 세 구현이 같은 입력에서 같은 규율을 지키는지는 정적으로 안 보인다.
        """
        norm = self._driver_module()._vl_norm
        for bad in ({"attempts": None}, {"attempts": "x"}, {"attempts": 7},
                    {"attempts": [1, "x", {"grader": "reviewer"}]}, {}, "notadict",
                    # 아래 넷은 **가드를 직접 건드린다**. 전엔 입력이 없어서
                    # `assertGreater(threshold, 0)` 의 메시지가 뒷받침되지 않았고,
                    # 가드를 지우는 변이가 살아남았다 (8차 SHOULD-6 — N16·N17).
                    {"escalation_threshold": 0, "attempts": []},
                    {"escalation_threshold": True, "attempts": []},
                    # 임계를 **1 로 낮춰** 관측 가능하게 만든다. 기본값 3 이면 `True`(=1)도
                    # `0` 도 `>= 3` 이 False 라 가드 유무가 결과에 안 나타난다 — 처음엔
                    # 그렇게 짜서 변이가 살아남았다 (대칭 상쇄와 같은 형태).
                    {"revision_count": True, "escalation_threshold": 1, "attempts": []},
                    {"budget_exhausted": "yes", "revision_count": 9,
                     "escalation_threshold": 3, "attempts": []}):
            with self.subTest(bad=repr(bad)[:40]):
                out = norm(bad)
                self.assertIsInstance(out["attempts"], list)
                self.assertTrue(all(isinstance(a, dict) for a in out["attempts"]))
                self.assertIsInstance(out["budget_exhausted"], bool)
                self.assertGreater(out["escalation_threshold"], 0,
                                   "임계가 0 이면 `>= 0` 이 항상 참이라 영구 wedge 가 된다")
                self.assertNotIsInstance(out["revision_count"], bool)
                self.assertNotIsInstance(out["escalation_threshold"], bool)
        # `True` 는 `int` 의 서브클래스다 — 걸러내지 않으면 카운터로 섞여 들어간다.
        self.assertFalse(norm({"revision_count": True, "escalation_threshold": 1,
                               "attempts": []})["budget_exhausted"],
                         "bool 이 카운터로 섞여 예산 소진으로 읽혔다")

    def test_인계_판정이_두_예산을_각각_본다(self):
        """정적 검사는 "차원을 읽는가" 만 보고 **방향**은 못 본다 (8차 SHOULD-4 — 변이 N1).

        조건을 반전시켜도(`if not state[...]`) AST 검사는 통과한다. 그래서 결정을
        순수 함수로 뽑고 여기서 직접 태운다. `run` 은 OpenCode 가 필요하지만 이 결정은
        그렇지 않다.

        두 예산은 **다른 것**이다 (ADR-024 결정 1) — judge revision 예산은 verify_loop 이
        이력에서 파생하고, grader 재작업은 드라이버가 센다. 하나가 다른 하나를 커버한다고
        보면 "판정 확보 실패" 라는 틀린 원인으로 끝난다.
        """
        should = self._driver_module()._should_handoff
        exhausted = {"budget_exhausted": True, "revision_count": 3, "escalation_threshold": 3}
        fresh = {"budget_exhausted": False, "revision_count": 0, "escalation_threshold": 3}

        self.assertTrue(should(exhausted, 0, 3), "judge 예산 소진인데 인계하지 않는다")
        self.assertTrue(should(fresh, 3, 3), "grader 재작업 한도인데 인계하지 않는다")
        self.assertFalse(should(fresh, 0, 3), "둘 다 여유 있는데 인계한다")
        self.assertFalse(should(fresh, 2, 3), "한도 미만인데 인계한다 — off-by-one")
        # 라벨이 failed 여도 (6차 결함의 입력) 예산 소진은 인계로 간다
        self.assertTrue(should({**exhausted, "status": "failed"}, 0, 3),
                        "라벨 failed 에 가려 인계하지 않는다")
        # 필드가 없는 옛 파일은 `_vl_norm` 이 채워 준다 — 여기서는 보수적으로 False
        self.assertFalse(should({}, 0, 3), "정보가 없는데 인계로 단정한다")

    def test_정규화가_예산_차원을_라벨에서_만들어내지_않는다(self):
        """파생 필드가 없는 옛 파일에서도 **이력 기준**으로 센다 (ADR-024 결정 9 폴백).

        라벨에서 유추하면 6차 결함이 폴백 자리에서 되살아난다 — `status: "failed"` 인데
        예산이 소진된 파일이 정확히 그 입력이다.
        """
        norm = self._driver_module()._vl_norm
        self.assertTrue(norm({"status": "failed", "revision_count": 3,
                              "escalation_threshold": 3, "attempts": []})["budget_exhausted"],
                        "라벨이 failed 라고 예산 소진을 못 본다")
        self.assertFalse(norm({"status": "escalated", "revision_count": 1,
                               "escalation_threshold": 3, "attempts": []})["budget_exhausted"],
                         "라벨이 escalated 라고 예산 소진으로 단정한다")
        # 저장된 플래그가 있으면 그것을 쓴다 (verify_loop 이 파생해 넣어 준 값)
        self.assertTrue(norm({"budget_exhausted": True, "revision_count": 0,
                              "escalation_threshold": 3, "attempts": []})["budget_exhausted"])


class HillClimbHeuristicTest(unittest.TestCase):
    """`_candidates` 의 개선후보 heuristic 5종이 **각각** 발화하는지 (F020 AC6).

    `HillClimbResilienceTest` 는 **내성**만 본다("비정형 입력에 안 죽는다"). 그래서
    heuristic 을 통째로 죽여도(`:174` 에스컬레이션, `:184` learnings-0 을 `if False:` 로)
    전 테스트가 통과했다 — ADR-014 가 "5개 발화 확인" 이라 적은 그 검증이 리포에 없었다.

    **후보 문구를 본다 — 신호 출력이 아니라.** 예를 들어 `escalated_features` 는
    후보 생성(`_candidates:174`)과 신호 출력(`cmd_analyze:205`) 두 곳에서 쓰이므로,
    `analyze` 사람용 출력에서 feature 이름만 찾으면 후보 생성을 지워도 테스트가 통과한다
    (4차 리뷰가 짚은 함정). `--json` 의 `candidates` 배열이 곧 `_candidates` 의 산출이다.

    임계가 있는 heuristic 은 **임계와 같은 값**으로 건다 — `>=` 를 `>` 로 좁히는
    off-by-one 변이까지 함께 잡힌다.
    """

    # 그 heuristic 에만 있는 후보 문구 조각 (문구를 고치면 여기도 같이 고친다 — 계약이다)
    MARKERS = {
        "escalation": "Architect 선행 검토/Feature 분해 후보",
        "revision-rate": "rubric 항목·Developer 가이드 재점검 후보",
        "big-handoff": "Surgical Changes 위반 후보",
        "repeat-feature": "반복 재작업",
        "no-learnings": "pitfall 축적 습관 후보",
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _fresh_root(self, label: str) -> Path:
        """케이스마다 **새 루트**를 쓴다 (트레이스가 서로 새지 않게)."""
        root = Path(self.tmp.name) / label
        (root / ".claude" / "rubrics").mkdir(parents=True)
        (root / ".claude" / "rubrics" / "code-review.md").write_text("# rubric", encoding="utf-8")
        (root / ".claude" / "state" / "verify-loop").mkdir(parents=True)
        return root

    def _candidates(self, root: Path) -> list:
        res = _run(root, _HILL, "analyze", "--json")
        self.assertEqual(res.returncode, 0, f"analyze 가 죽었다: {res.stderr[:300]}")
        return json.loads(res.stdout)["candidates"]

    def _jsonl(self, root: Path, name: str, rows: list) -> None:
        (root / ".claude" / "state" / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    def _loop(self, root: Path, feature: str, history: list) -> None:
        """verify_loop CLI 로 **실제** 루프를 만든다.

        hill_climb 은 `status`·`revision_count` 를 읽는데, 그 둘은 파생값이다.
        손으로 써 넣으면 "이 heuristic 이 실제 트레이스에서 발화하는가" 를 못 본다.

        judge `pass` 가 들어 있으면 **필수 결정론 게이트를 먼저 깐다** (F042 AC7).
        깔지 않으면 그 `pass` 가 기록 단계에서 거부돼 합성 트레이스가 의도와 **다른
        이력**이 된다 — 실측: `revision-rate` 음성 대조가 2/5 = 0.40 이어야 하는데
        `pass` 셋이 통째로 빠져 2/2 = 1.00 이 되어 임계 아래인데도 발화했다. 게이트
        기록은 `revision_count` 에 영향을 주지 않으므로 heuristic 의 입력은 그대로다.
        """
        if any(g in ("reviewer", "qa") and v == "pass" for g, v in history):
            for gate in _REQUIRED_GATES:
                _run(root, _BIN, "record", feature, "--grader", gate,
                     "--verdict", "pass", "--rubric", "code-review")
        for grader, verdict in history:
            _run(root, _BIN, "record", feature, "--grader", grader, "--verdict", verdict,
                 "--rubric", "code-review")

    def _handoffs(self, feature: str, n: int, files_changed: int) -> list:
        return [{"event": "handoff", "feature_id": feature, "files_changed": files_changed}] * n

    def _build(self, label: str, root: Path, *, positive: bool) -> None:
        """케이스별 합성 트레이스. positive 는 임계와 같은 값, negative 는 한 칸 아래."""
        if label == "escalation":
            # 임계 3회 = escalated / 2회 = 아직 유계 안
            self._loop(root, "F500", [("reviewer", "revision")] * (3 if positive else 2))
        elif label == "revision-rate":
            # revision율 1/2 = 0.50 (임계와 같음) vs 2/5 = 0.40
            verdicts = ["revision", "pass"] if positive else \
                       ["revision", "revision", "pass", "pass", "pass"]
            self._loop(root, "F501", [("reviewer", v) for v in verdicts])
        elif label == "big-handoff":
            self._jsonl(root, "analytics.jsonl",
                        self._handoffs("F502", 1, 30 if positive else 29))
        elif label == "repeat-feature":
            self._jsonl(root, "analytics.jsonl",
                        self._handoffs("F503", 3 if positive else 2, 1))
        elif label == "no-learnings":
            # 루프가 있어야 발화한다 ("검증 루프는 도는데 learnings 0건")
            self._loop(root, "F504", [("reviewer", "pass")])
            if not positive:
                self._jsonl(root, "learnings.jsonl", [{"type": "pitfall", "text": "한 건 있다"}])
        else:
            self.fail(f"케이스 정의 누락: {label}")

    # ── 7차 SHOULD-1·2 ───────────────────────────────────────────────────
    def test_예산_소진_루프는_라벨이_failed_여도_개선후보다(self):
        """6차가 고친 결함에 회귀 테스트가 없었다 (변이 M12 생존).

        위 `escalation` 케이스는 `revision×3`(라벨 `escalated`)만 쓴다. 예산이 소진된
        뒤 judge `fail` 이 들어오면 라벨은 `failed` 가 되는데, **그게 가장 나쁜 루프**다
        — 재작업을 다 쓰고도 거부당한 것이다. 라벨을 보던 때는 그 루프가 개선 후보에서
        조용히 빠졌다.
        """
        root = self._fresh_root("exhausted-failed")
        self._loop(root, "F505", [("reviewer", "revision")] * 3 + [("qa", "fail")])
        data = json.loads(_run(root, _HILL, "analyze", "--json").stdout)
        self.assertEqual(data["signals"]["verify_loop"]["status"].get("failed"), 1,
                         "전제가 깨졌다 — 라벨이 failed 인 루프를 쓰는 테스트다")
        self.assertIn("F505", data["signals"]["verify_loop"]["escalated_features"],
                      "예산 소진 루프가 라벨에 가려 개선 후보에서 빠졌다")
        self.assertTrue(any(self.MARKERS["escalation"] in c for c in data["candidates"]),
                        "Architect 선행 검토 후보가 발화하지 않았다")

    def test_재작업_집계는_architect_체크포인트에_지워지지_않는다(self):
        """`revision_count` 는 "마지막 architect 이후 예산" 이라 재작업 횟수가 아니다.

        architect 를 많이 쓴 루프일수록 과소보고되는 **역방향 신호**였다. 그리고 분류를
        저장된 `kind` 라벨로 하면 손으로 쓴 라벨 하나에 통계가 흔들린다 — `_derive` 는
        grader 이름으로 분류하는데 이 소비자만 라벨을 믿고 있었다 (7차 SHOULD-2).
        """
        root = self._fresh_root("reworks")
        self._loop(root, "F506",
                   [("reviewer", "revision")] * 3 + [("architect", "pass")]
                   + [("qa", "revision")] * 3 + [("architect", "pass")]
                   + [("test", "revision")])   # 결정론 재작업은 judge 재작업이 아니다
        data = json.loads(_run(root, _HILL, "analyze", "--json").stdout)
        self.assertEqual(data["signals"]["verify_loop"]["avg_reworks"], 6.0,
                         "judge 재작업 6회가 architect 재무장에 지워졌거나 "
                         "결정론 revision 이 섞였다")

    def test_재작업_집계가_손으로_쓴_kind_라벨에_흔들리지_않는다(self):
        """`_derive` 는 저장된 `kind` 를 믿지 않는데 이 소비자만 믿고 있었다 (7차 SHOULD-2).

        `test_저장된_kind_라벨로는_분류를_바꿀_수_없다` 가 `_derive` 쪽에서 그 규율을
        고정한다. 같은 리포의 다른 소비자가 반대로 가면 규율이 반쪽이 된다 — 손으로 쓴
        라벨 하나에 재작업 통계가 부풀거나 0 이 된다.

        CLI 가 만든 이력은 `kind` 가 항상 올바라 이 차이를 **드러내지 못한다**. 그래서
        이력을 직접 쓴다 (`hill_climb` 은 raw `json.load` 로 읽는다 — ADR-024 결정 9).
        """
        root = self._fresh_root("kind-label")
        (root / ".claude" / "state" / "verify-loop" / "F507.json").write_text(json.dumps({
            "feature": "F507", "status": "in-loop", "revision_count": 1,
            "escalation_threshold": 3,
            "attempts": [
                # judge 인데 라벨이 **없다** — grader 로 세면 잡히고, 라벨로 세면 빠진다
                {"n": 1, "grader": "reviewer", "verdict": "revision"},
                {"n": 2, "grader": "qa", "verdict": "revision"},
                # 결정론인데 라벨이 **judge 로 적혀 있다** — 라벨로 세면 잘못 더해진다
                {"n": 3, "grader": "test", "kind": "judge", "verdict": "revision"},
            ],
        }), encoding="utf-8")
        # 두 방식이 **다른 값**을 내도록 비대칭으로 짰다: grader 기준 2, 라벨 기준 1.
        # 1:1 로 짜면 누락과 오탐이 서로 상쇄돼 테스트가 둘을 구별하지 못한다 (실측).
        data = json.loads(_run(root, _HILL, "analyze", "--json").stdout)
        self.assertEqual(data["signals"]["verify_loop"]["avg_reworks"], 2.0,
                         "저장된 kind 라벨로 재작업을 세고 있다 — grader 이름으로 센다")

    def test_폴백이_파생필드_없는_옛_파일에서도_예산을_센다(self):
        """`_budget_exhausted` 의 **행동** 테스트가 없었다 (8차 SHOULD-3 — 변이 N2 생존).

        `HillClimbHeuristicTest` 의 다른 케이스는 CLI 로 루프를 만들어 저장된 플래그
        경로만 탄다. 파생 필드가 없는 옛 파일(결정 9 의 폴백 입력)은 한 번도 안 태웠다.
        `cycle_driver._vl_norm` 쪽은 이미 그렇게 테스트돼 있다 — 두 폴백의 대칭을 맞춘다.
        """
        root = self._fresh_root("fallback")
        state = root / ".claude" / "state" / "verify-loop"
        for feature, count in (("F510", 3), ("F511", 2)):   # 소진 / 유계 안
            (state / f"{feature}.json").write_text(json.dumps({
                "feature": feature, "status": "in-loop",     # 라벨은 일부러 무해하게
                "revision_count": count, "escalation_threshold": 3,
                "attempts": [],                              # budget_exhausted **없음**
            }), encoding="utf-8")
        esc = json.loads(_run(root, _HILL, "analyze", "--json").stdout)[
            "signals"]["verify_loop"]["escalated_features"]
        self.assertIn("F510", esc, "폴백이 예산 소진을 세지 못했다 (옛 파일)")
        self.assertNotIn("F511", esc, "임계 미만인데 소진으로 셌다 — off-by-one")

    def test_개선후보_heuristic_5종이_각각_발화한다(self):
        """5종 중 **어느 하나를 제거해도** 이 테스트가 실패하고, 어느 것이 죽었는지
        subTest 이름(`heuristic=…`)으로 드러난다."""
        for label, marker in self.MARKERS.items():
            with self.subTest(heuristic=label):
                root = self._fresh_root(f"pos-{label}")
                self._build(label, root, positive=True)
                cands = self._candidates(root)
                self.assertIn(marker, "\n".join(cands),
                              f"{label} heuristic 이 발화하지 않았다 — 후보: {cands}")

    def test_임계_아래에서는_그_후보가_발화하지_않는다(self):
        """경계 한 칸 아래. 조건을 상수 `True` 로 바꾸거나 임계를 없애는 변이를 잡는다 —
        긍정 테스트만 있으면 "항상 발화" 도 통과한다."""
        for label, marker in self.MARKERS.items():
            with self.subTest(heuristic=label):
                root = self._fresh_root(f"neg-{label}")
                self._build(label, root, positive=False)
                cands = self._candidates(root)
                self.assertNotIn(marker, "\n".join(cands),
                                 f"{label} heuristic 이 임계 아래에서 발화했다 — 후보: {cands}")

    def test_신호가_없으면_유지_후보만_남는다(self):
        """전부 조용한 트레이스. 5종이 한꺼번에 상시 발화하는 변이의 역방향 가드다."""
        root = self._fresh_root("quiet")
        self.assertEqual(self._candidates(root),
                         ["(임계 초과 신호 없음 — 현재 harness config 유지 가능)"])


class HillClimbResilienceTest(unittest.TestCase):
    """비정형 트레이스 소스가 Loop 4 집계를 죽이지 않는지 (F020 MUST-5)."""

    POISON_LOOPS = ("[1,2]", "null", '"str"', '{"attempts":"x"}',
                    '{"attempts":[1,2],"revision_count":"3"}')
    POISON_ROWS = ("42", "null", "[1,2]", '{"event":"handoff","files_changed":true}')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "state" / "verify-loop").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_비정형_소스에도_집계가_죽지_않는다(self):
        state = self.root / ".claude" / "state"
        for loop_poison in self.POISON_LOOPS:
            for row_poison in self.POISON_ROWS:
                with self.subTest(loop=loop_poison[:14], row=row_poison[:14]):
                    (state / "verify-loop" / "F0BAD.json").write_text(loop_poison, encoding="utf-8")
                    (state / "analytics.jsonl").write_text(row_poison + "\n", encoding="utf-8")
                    res = _run(self.root, _HILL, "analyze")
                    self.assertEqual(res.returncode, 0,
                                     f"analyze 가 죽었다: {res.stderr[:200]}")
                    self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
