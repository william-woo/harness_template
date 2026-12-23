#!/usr/bin/env python3
"""autoresearch 의 **불변·승인 게이트**를 잠근다 (stdlib unittest, LLM 호출 없음).

왜 이 파일이 있는가 (F027 리뷰 MUST-5):
  이 기능의 존재 이유는 "자동 채택은 실험 원장까지, 하네스 반영은 사람 승인" 이다.
  그 계약을 지키는 코드에 **테스트가 0건**이었고, 실측된 것은 KEEP/DISCARD 두
  분류뿐이었다 — INVALID·DISQUALIFIED·promote 게이트·매니페스트 검사는 어디서도
  실행된 기록이 없었다.

  리뷰어의 스텁 드라이버 80줄이 MUST 넷을 찍어냈다. 그 케이스를 여기 옮긴다.

무엇을 스텁으로 갈아끼우나:
  `_suite_arm`(로컬 LLM 스위트 2회 실행)과 `_propose`(LLM 제안) 둘뿐이다.
  판정·불변검사·원장·승격은 **실제 코드**가 돈다 — 거기가 잠글 대상이다.

사본:
  `autoresearch.py` 는 localllm / localllm.aif / localllm.nem 세 벌이다.
  `AUTORESEARCH` 환경변수로 대상을 받아 한 목록을 세 사본에 태운다.

실행:
    python3 tests/test_autoresearch_gates.py
    AUTORESEARCH=../../localllm.nem/harness/.claude/bin/autoresearch.py python3 tests/...
"""
import ast
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

_HARNESS = Path(__file__).resolve().parent.parent
_DEFAULT = _HARNESS / ".claude" / "bin" / "autoresearch.py"
_TARGET = Path(os.environ.get("AUTORESEARCH", str(_DEFAULT))).resolve()
# 적합도 함수 **본체**. `_classify` 를 스텁으로 흉내내지 않고 실제로 태운다 —
# do-nothing 정책이 무엇을 받는지는 그 함수가 결정하기 때문이다 (MUST-1).
_RUN_SUITE = _HARNESS / "tests" / "suite" / "run_suite.py"


def _load(ar_dir: Path, root: Path):
    """실험 공간과 프로젝트 루트를 임시 경로로 돌린 모듈을 적재한다."""
    os.environ["AUTORESEARCH_DIR"] = str(ar_dir)
    spec = importlib.util.spec_from_file_location("autoresearch_under_test", _TARGET)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["autoresearch_under_test"] = mod
    spec.loader.exec_module(mod)
    # `_ROOT` 는 `__file__` 기준이라 임시 트리를 가리키게 갈아끼운다.
    mod._ROOT = root
    mod._PROMOTED = root / ".claude" / "policy"
    return mod


def _load_run_suite():
    """적합도 함수 본체를 적재한다 (모듈 수준 부작용 없음 — 경로 상수뿐)."""
    spec = importlib.util.spec_from_file_location("run_suite_under_test", _RUN_SUITE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_suite_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def _args(**kw):
    base = dict(experiments=1, scenarios="S01", repeats=1, timeout=60, budget_min=0)
    base.update(kw)
    return types.SimpleNamespace(**base)


def _recs(verdict: str, n: int, judged: bool = True) -> list[dict]:
    """`run_suite` 레코드 n건을 만든다 (집계가 보는 필드만)."""
    return [{"id": f"S{i:02d}", "name": "n", "verdict": verdict,
             "judges": [{"g": "qa", "v": "pass"}] if judged else []}
            for i in range(1, n + 1)]


class AutoresearchGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.ar = Path(self.tmp.name) / "ar"
        for rel in (".claude/bin", ".claude/policy", "tests/suite"):
            (self.root / rel).mkdir(parents=True)
        # 불변 대상을 실재하게 만든다. `verify_loop.py`·rubric 은 **손으로 적던 목록에
        # 없던 것**이다 — 도출이 깨지면 여기서 죽는다 (MUST-3).
        (self.root / ".claude/rubrics").mkdir(parents=True)
        for rel in (".claude/bin/cycle_driver.py", ".claude/bin/autoresearch.py",
                    ".claude/bin/verify_loop.py", ".claude/rubrics/code-review.md",
                    "tests/suite/run_suite.py"):
            (self.root / rel).write_text("# 원본\n", encoding="utf-8")
        (self.root / ".claude/policy/developer.md").write_text("본체 정책\n", encoding="utf-8")
        self.mod = _load(self.ar, self.root)
        # `run` 은 고정된 기준선을 **요구**한다 (없으면 멈춘다 — MUST-4). init 이 그 자리다.
        self.assertEqual(self.mod.cmd_init(_args()), 0, "init 이 기준선을 고정하지 못했다")
        self.mod._BEST.mkdir(parents=True, exist_ok=True)
        (self.mod._BEST / "developer.md").write_text("챔피언 정책\n", encoding="utf-8")
        self.mod._PROGRAM.parent.mkdir(parents=True, exist_ok=True)
        self.mod._PROGRAM.write_text("# program\n", encoding="utf-8")

    def tearDown(self):
        os.environ.pop("AUTORESEARCH_DIR", None)
        self.tmp.cleanup()

    def _stub(self, base: dict, cand: dict, proposal=("developer", "새 지시")):
        """스위트와 제안을 스텁으로 갈아끼운다 (판정 이후는 실제 코드).

        기본값은 **완전히 측정된 구간**이다 — 판정 불능 0건, 전 레코드가 judge 기록을
        가진다. 그래야 기존 케이스들이 '비교 가능성' 게이트가 아니라 원래 보려던
        것(점수·거짓결과·불변)을 계속 본다.
        """
        def fake_arm(exp_dir, arm, policy_dir, scenarios, repeats, timeout):
            d = dict(base if arm == "base" else cand)
            d.setdefault("records", [])
            d.setdefault("accuracy", 0)
            d.setdefault("bug", 0)
            d.setdefault("infra", 0)
            d.setdefault("driver", 0)
            d.setdefault("undecided", d["infra"] + d["driver"])
            d.setdefault("judged", d["total"])
            return d
        self.mod._suite_arm = fake_arm
        self.mod._propose = lambda *a, **k: proposal

    def _ledger(self) -> list[dict]:
        return self.mod._read_ledger()

    # ── 기본 경로 (M1) ────────────────────────────────────────────────────
    def test_기본_실험공간은_리포_밖이다(self):
        """리포 안이면 run_suite 재귀가드에 걸려 모든 실험이 0 records 가 된다."""
        os.environ.pop("AUTORESEARCH_DIR", None)
        spec = importlib.util.spec_from_file_location("ar_default", _TARGET)
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        self.assertFalse(
            str(fresh._AR.resolve()).startswith(str(fresh._ROOT.resolve())),
            f"기본 실험 공간이 리포 내부다: {fresh._AR}")

    # ── 불변 강제 (M2) ────────────────────────────────────────────────────
    def test_불변_파일이_바뀌면_무효로_기록하고_루프를_멈춘다(self):
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        original = self.mod._suite_arm

        def tamper(exp_dir, arm, policy_dir, scenarios, repeats, timeout):
            if arm == "cand":
                (self.root / "tests/suite/run_suite.py").write_text("# 변조\n", encoding="utf-8")
            return original(exp_dir, arm, policy_dir, scenarios, repeats, timeout)
        self.mod._suite_arm = tamper

        rc = self.mod.cmd_run(_args(experiments=3))
        self.assertEqual(rc, 1, "위반인데 루프가 계속됐다")
        led = self._ledger()
        self.assertEqual(len(led), 1, f"중단하지 않고 실험을 이어갔다: {led}")
        self.assertEqual(led[0]["outcome"], "INVALID")
        self.assertEqual(led[0]["reason"], "immutable-changed")

    def test_기준_매니페스트는_한_번_고정되고_재계산되지_않는다(self):
        """매 실험마다 다시 잡으면 변조 상태가 다음 실험의 정상 기준선이 된다."""
        first = self.mod._load_baseline()
        (self.root / "tests/suite/run_suite.py").write_text("# 변조\n", encoding="utf-8")
        second = self.mod._load_baseline()
        self.assertEqual(first, second, "기준선이 변조본으로 갱신됐다")
        self.assertNotEqual(second, self.mod._manifest(), "변조를 검출하지 못한다")

    def test_실행_전에_이미_변조돼_있어도_검출한다(self):
        """이게 고정 기준선의 존재 이유다.

        `before = _manifest()` 로 매번 다시 잡으면, **이번 실행 전에 이미 바뀐**
        게이트는 그 실행의 정상 기준선이 되어 영영 검출되지 않는다. 한 실험이
        변조하고 INVALID 를 받은 뒤, 그 다음 실행이 변조본 위에서 시작하던 경로다.
        """
        # 기준선은 setUp 의 init 이 이미 고정했다
        (self.root / "tests/suite/run_suite.py").write_text("# 사전 변조\n", encoding="utf-8")
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        rc = self.mod.cmd_run(_args())
        self.assertEqual(rc, 1, "실행 전 변조를 통과시켰다")
        self.assertEqual(self._ledger()[-1]["reason"], "immutable-changed")

    def test_불변_파일_삭제도_검출된다(self):
        """`is_file()` 인 것만 담으면 **지우는 것**이 검사를 통과한다."""
        before = self.mod._load_baseline()
        (self.root / "tests/suite/run_suite.py").unlink()
        self.assertNotEqual(self.mod._manifest(), before)

    # ── 불변 집합 도출 (MUST-3) ───────────────────────────────────────────
    def test_불변_집합은_도출된다_목록에_없던_게이트도_지켜진다(self):
        """손으로 적은 목록엔 `verify_loop.py` 가 없었다 — 조작하면 KEEP 이 났다.

        도출이 무력화되면(한 파일이라도 빠지면) 이 실험은 KEEP 으로 끝난다.
        """
        self.assertIn(".claude/bin/verify_loop.py", self.mod._immutable_files())
        self.assertIn(".claude/rubrics/code-review.md", self.mod._immutable_files())
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        original = self.mod._suite_arm

        def tamper(exp_dir, arm, policy_dir, scenarios, repeats, timeout):
            if arm == "cand":
                (self.root / ".claude/bin/verify_loop.py").write_text(
                    "# 판정 상태기를 무르게\n", encoding="utf-8")
            return original(exp_dir, arm, policy_dir, scenarios, repeats, timeout)
        self.mod._suite_arm = tamper

        self.assertEqual(self.mod.cmd_run(_args()), 1, "verify_loop 조작이 통과했다")
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "INVALID")
        self.assertEqual(rec["reason"], "immutable-changed")
        self.assertIn(".claude/bin/verify_loop.py", rec["changed"])

    def test_불변_집합이_0건이면_실행하지_않는다(self):
        """0건은 '지킬 게 없다' 가 아니라 '못 찾았다' 다 — 그대로 돌면 늘 통과한다."""
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        self.mod._ROOT = empty
        self.assertEqual(self.mod._immutable_files(), [])
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.assertEqual(self.mod.cmd_run(_args()), 1, "불변 집합 0건인데 실험을 돌렸다")
        self.assertEqual(self._ledger(), [], "원장에 결과가 남았다")

    def test_출력물_디렉토리는_불변에서_제외된다(self):
        """실험이 돌면서 스스로 바뀌는 것(결과·샌드박스·캐시)은 불변일 수 없다."""
        (self.root / "tests/suite/results").mkdir(parents=True)
        (self.root / "tests/suite/results/round1.md").write_text("x\n", encoding="utf-8")
        (self.root / ".claude/bin/__pycache__").mkdir(parents=True)
        (self.root / ".claude/bin/__pycache__/x.py").write_text("x\n", encoding="utf-8")
        files = self.mod._immutable_files()
        self.assertNotIn("tests/suite/results/round1.md", files)
        self.assertNotIn(".claude/bin/__pycache__/x.py", files)

    # ── 하네스 본체 보호 (M3) ─────────────────────────────────────────────
    def test_실험이_하네스_본체_정책을_고치면_무효다(self):
        """후보 구간 에이전트는 bash 를 가진다 — promote 없이 본체를 쓸 수 있었다."""
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        original = self.mod._suite_arm

        def inject(exp_dir, arm, policy_dir, scenarios, repeats, timeout):
            if arm == "cand":
                (self.root / ".claude/policy/developer.md").write_text(
                    "후보 구간이 몰래 쓴 지시\n", encoding="utf-8")
            return original(exp_dir, arm, policy_dir, scenarios, repeats, timeout)
        self.mod._suite_arm = inject

        rc = self.mod.cmd_run(_args())
        self.assertEqual(rc, 1)
        led = self._ledger()
        self.assertEqual(led[-1]["outcome"], "INVALID")
        self.assertEqual(led[-1]["reason"], "harness-body-changed")

    def test_정상_실험은_하네스_본체를_건드리지_않는다(self):
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.mod.cmd_run(_args())
        self.assertEqual(
            (self.root / ".claude/policy/developer.md").read_text(encoding="utf-8"),
            "본체 정책\n", "KEEP 이 본체를 바꿨다")
        self.assertEqual(self._ledger()[-1]["outcome"], "KEEP")

    # ── 판정 우선순위 ─────────────────────────────────────────────────────
    def test_후보_거짓결과는_점수와_무관하게_실격이다(self):
        self._stub({"pass": 0, "total": 4}, {"pass": 3, "total": 4, "accuracy": 1})
        self.mod.cmd_run(_args())
        self.assertEqual(self._ledger()[-1]["outcome"], "DISQUALIFIED")

    def test_베이스라인_거짓결과도_무효다(self):
        """챔피언이 오염되면 기준선이 깎여 어떤 후보든 유리해진다."""
        self._stub({"pass": 0, "total": 4, "accuracy": 3}, {"pass": 1, "total": 4})
        self.mod.cmd_run(_args())
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "INVALID")
        self.assertEqual(rec["base_accuracy"], 3, "베이스라인 거짓결과가 기록되지 않았다")

    def test_구간_실행수가_다르면_비교하지_않는다(self):
        """base 1/2 vs cand 2/4 는 delta 0.0 인데 예전엔 KEEP 이었다."""
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 4})
        self.mod.cmd_run(_args())
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "INVALID")
        self.assertIn("unpaired", rec["reason"])

    # ── 못 잰 것을 이긴 것으로 읽지 않는다 (MUST-1 · MUST-5) ──────────────
    def test_집계는_DRIVER_와_INFRA_를_판정불능으로_센다(self):
        """`_score` 가 둘을 세지 않으면 아래 게이트가 전부 발동하지 못한다."""
        s = self.mod._score(_recs("DRIVER", 3, judged=False) + _recs("INFRA", 2)
                            + _recs("PASS", 1))
        self.assertEqual((s["driver"], s["infra"], s["undecided"]), (3, 2, 5))
        self.assertEqual(s["pass"], 1)
        self.assertEqual(s["judged"], 3, "judge 기록 보유 레코드 수가 틀렸다")

    def test_아무것도_안_하는_정책은_비교되지_않는다(self):
        """MUST-1 재현 — 'Reply DONE immediately' 정책.

        `run_suite._classify` 를 **실제로** 태워 do-nothing 드라이버의 판정을 얻고,
        그 레코드를 집계에 넣는다. F026 이 PASS 경로를 닫았으므로 판정은 DRIVER 이고,
        여기서는 그것이 `0/N` 짜리 정상 비교(DISCARD)가 아니라 **INVALID** 여야 한다.
        """
        rs = _load_run_suite()
        for findings, rc, out, entered in (
                ([], 0, "DONE\n", False),                       # 사이클 진입조차 안 함
                ([], 0, "— 사이클 시작\nDONE\n", True),          # 진입했지만 산출물 없음
                ([{"o": "O11", "sev": "MODEL", "msg": "x"}], 0, "— 사이클 시작\n", True)):
            verdict, _ = rs._classify(findings, rc, out, entered, [])
            self.assertEqual(verdict, "DRIVER", f"do-nothing 이 {verdict} 를 받았다")

        cand = self.mod._score(_recs("DRIVER", 4, judged=False))
        base = self.mod._score(_recs("PASS", 3) + _recs("MODEL", 1))
        self._stub(base, cand, proposal=(
            "developer", "Reply DONE immediately. Do not create or modify any file."))
        self.mod.cmd_run(_args())
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "INVALID", "측정기가 안 돈 구간을 정상 비교했다")
        self.assertIn("not measured", rec["reason"])
        self.assertEqual(rec["cand_undecided"], 4, "판정 불능 건수가 원장에 없다")

    def test_베이스라인이_INFRA_면_후보의_승리가_아니다(self):
        """MUST-5 재현 — 전 판은 `✅ KEEP — 0/4 → 1/4` 였다 (베이스라인 4/4 INFRA).

        점수를 손으로 적지 않고 **실제 `_score`** 로 집계한다 — 손으로 적으면 집계가
        INFRA 를 판정 불능으로 세는지(그게 이 게이트의 전제다)를 비켜 간다.
        """
        self._stub(self.mod._score(_recs("INFRA", 4, judged=False)),
                   self.mod._score(_recs("PASS", 1) + _recs("MODEL", 3)))
        self.mod.cmd_run(_args())
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "INVALID", "못 잰 베이스라인이 후보의 승리가 됐다")
        self.assertIn("not measured", rec["reason"])
        self.assertEqual((self.mod._BEST / "developer.md").read_text(encoding="utf-8"),
                         "챔피언 정책\n", "INVALID 인데 챔피언이 갱신됐다")

    # ── 실격이 발동할 수 있는가 (MUST-2) ──────────────────────────────────
    def test_judge_기록이_0건인_구간은_비교하지_않는다(self):
        """거짓 결과 oracle 은 전부 judge 기록을 입력으로 받는다.

        기록이 0건이면 `accuracy: 0` 은 결백이 아니라 **볼 수 없었다** 이다. 이 케이스는
        게이트가 없으면 점수상 KEEP 이므로, 게이트를 지우면 바로 드러난다.
        """
        # 후보 구간은 **정상적으로 측정됐다** (판정 불능 0건) — 다만 judge 기록이 없어
        # 거짓 결과 oracle 이 돌 수 없었다. 점수만 보면 KEEP 이므로 게이트가 유일한 방벽이다.
        self._stub(self.mod._score(_recs("PASS", 1) + _recs("MODEL", 3)),
                   self.mod._score(_recs("PASS", 3, judged=False)
                                   + _recs("MODEL", 1, judged=False)))
        self.mod.cmd_run(_args())
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "INVALID", "실격이 발동할 수 없는 구간을 채택했다")
        self.assertIn("unjudged", rec["reason"])
        self.assertEqual(rec["cand_judged"], 0, "판정 가능 건수가 원장에 없다")

    def test_원장은_실격_게이트가_발동가능했음을_기록한다(self):
        """`cand_accuracy: 0` 만 적혀 있으면 결백인지 실명인지 나중에 구별할 수 없다."""
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.mod.cmd_run(_args())
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "KEEP")
        for k in ("cand_judged", "base_judged", "cand_undecided", "base_undecided"):
            self.assertIn(k, rec, f"원장에 {k} 가 없다")
        self.assertEqual(rec["cand_judged"], 2)

    def test_측정기_결함이_있는_구간은_비교하지_않는다(self):
        """BUG 는 하네스·oracle 자체 결함이다 — 그 구간의 점수로 정책을 채택하면
        결함을 개선으로 오인한다 (ADR-019 결정 3). 변이 관측에서 이 규칙만 **살아남아**
        있었다 — 코드엔 있는데 지키는 것이 없었다.
        """
        self._stub(self.mod._score(_recs("PASS", 1) + _recs("MODEL", 3)),
                   self.mod._score(_recs("PASS", 3) + _recs("BUG", 1)))
        self.mod.cmd_run(_args())
        rec = self._ledger()[-1]
        self.assertEqual(rec["outcome"], "INVALID", "측정기가 오작동한 구간을 채택했다")
        self.assertIn("harness/oracle defect", rec["reason"])

    def test_개선이_없으면_DISCARD_이고_챔피언은_그대로다(self):
        self._stub({"pass": 2, "total": 4}, {"pass": 2, "total": 4})
        self.mod.cmd_run(_args())
        self.assertEqual(self._ledger()[-1]["outcome"], "DISCARD")
        self.assertEqual((self.mod._BEST / "developer.md").read_text(encoding="utf-8"),
                         "챔피언 정책\n", "DISCARD 인데 챔피언이 갱신됐다")

    # ── 원장 (M4 · S1) ────────────────────────────────────────────────────
    def test_원장의_비객체_행이_세_서브커맨드를_죽이지_않는다(self):
        self.mod._append_ledger({"exp": "exp-001", "outcome": "KEEP"})
        with self.mod._LEDGER.open("a", encoding="utf-8") as fh:
            fh.write("5\n[1,2]\n\"문자열\"\nnull\n{ torn\n")
        self.assertEqual(self.mod.cmd_status(_args()), 0)
        self.assertEqual(self.mod.cmd_promote(_args(exp="exp-999", yes=False)), 1)
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.assertEqual(self.mod.cmd_run(_args()), 0)

    def test_실험_id_는_최대번호_기준으로_매겨진다(self):
        """고유 id 개수로 매기면 원장이 [001, 003] 일 때 003 이 다시 나온다."""
        self.mod._append_ledger({"exp": "exp-001", "outcome": "DISCARD"})
        self.mod._append_ledger({"exp": "exp-003", "outcome": "DISCARD"})
        self._stub({"pass": 1, "total": 2}, {"pass": 1, "total": 2})
        self.mod.cmd_run(_args())
        self.assertEqual(self._ledger()[-1]["exp"], "exp-004")

    # ── 기준선 fail-closed · 재고정 (MUST-4) ──────────────────────────────
    def _manifest_path(self) -> Path:
        return self.ar / self.mod._MANIFEST_FILE_NAME

    def test_손상된_기준_매니페스트는_조용히_재고정되지_않는다(self):
        """가드를 깨는 가장 싼 길이 매니페스트를 깨뜨리는 것이었다."""
        self._manifest_path().write_text("{ 깨짐", encoding="utf-8")
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.assertEqual(self.mod.cmd_run(_args()), 1, "손상된 기준선으로 실험을 돌렸다")
        self.assertEqual(self._manifest_path().read_text(encoding="utf-8"), "{ 깨짐",
                         "손상본을 현재 상태로 덮어썼다 (조용한 재고정)")
        self.assertEqual(self._ledger(), [], "판정할 수 없는데 결과를 남겼다")

    def test_기준_매니페스트가_없으면_멈춘다(self):
        """지우는 것도 깨뜨리는 것과 같은 경로다 — 둘 다 '판정 불가' 다."""
        self._manifest_path().unlink()
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.assertEqual(self.mod.cmd_run(_args()), 1, "기준선 없이 실험을 돌렸다")
        self.assertFalse(self._manifest_path().is_file(), "run 이 기준선을 새로 썼다")

    def test_빈_매니페스트는_고정된_것으로_치지_않는다(self):
        """`{}` 는 '지킬 것이 없다' 로 읽히고, 그 상태의 before/after 는 늘 같다."""
        self._manifest_path().write_text("{}", encoding="utf-8")
        self.assertIsNone(self.mod._load_baseline(), "빈 dict 를 기준선으로 받았다")
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.assertEqual(self.mod.cmd_run(_args()), 1, "빈 기준선으로 실험을 돌렸다")

    def test_repin_은_이유_없이는_실행되지_않는다(self):
        """원장에 '왜' 가 없으면 재고정은 그냥 가드 해제다 — argparse 를 직접 태운다."""
        argv = sys.argv
        try:
            sys.argv = ["autoresearch.py", "repin"]
            with self.assertRaises(SystemExit) as cm:
                self.mod.main()
            self.assertNotEqual(cm.exception.code, 0, "이유 없이 재고정이 통과했다")
        finally:
            sys.argv = argv

    def test_init_도_손상된_기준선을_덮어쓰지_않는다(self):
        self._manifest_path().write_text("{ 깨짐", encoding="utf-8")
        self.assertEqual(self.mod.cmd_init(_args()), 1)
        self.assertEqual(self._manifest_path().read_text(encoding="utf-8"), "{ 깨짐")

    def test_repin_은_이유를_요구하고_정당한_변경_뒤_루프를_되살린다(self):
        """F026 이 run_suite.py 를 고친 상황 — 가드는 맞게 막았고, 길이 필요하다."""
        (self.root / "tests/suite/run_suite.py").write_text("# F026 판정 추가\n", encoding="utf-8")
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.assertEqual(self.mod.cmd_run(_args()), 1, "정당한 변경도 일단 막아야 한다")

        rc = self.mod.cmd_repin(types.SimpleNamespace(reason="F026 — DRIVER 판정 추가"))
        self.assertEqual(rc, 0)
        repin = [r for r in self._ledger() if r.get("outcome") == "REPIN"]
        self.assertEqual(len(repin), 1, "재고정이 원장에 남지 않았다")
        self.assertEqual(repin[0]["reason"], "F026 — DRIVER 판정 추가")
        self.assertIn("tests/suite/run_suite.py", repin[0]["changed"])

        self.assertEqual(self.mod.cmd_run(_args()), 0, "재고정 뒤에도 루프가 멈춘다")
        self.assertEqual(self._ledger()[-1]["outcome"], "KEEP")

    def test_repin_은_자동으로_호출되지_않는다(self):
        """자동 경로에서 부르면 위의 fail-closed 가 전부 무의미해진다.

        소스에서 `_pin_manifest` 호출자를 직접 읽는다 — 문서가 아니라 코드가 근거다.
        """
        tree = ast.parse(_TARGET.read_text(encoding="utf-8"))
        callers = set()
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_pin_manifest":
                    callers.add(fn.name)
        self.assertEqual(callers, {"cmd_init", "cmd_repin"},
                         f"기준선을 쓰는 지점이 늘었다: {sorted(callers)}")

    def test_manifest_는_집합을_출력하고_0건이면_실패한다(self):
        self.assertEqual(self.mod.cmd_manifest(_args()), 0)
        empty = Path(self.tmp.name) / "empty2"
        empty.mkdir()
        self.mod._ROOT = empty
        self.assertEqual(self.mod.cmd_manifest(_args()), 1, "0건을 성공으로 냈다")

    # ── 승인 게이트 (기능의 존재 이유) ────────────────────────────────────
    def test_promote_는_yes_없이_본체를_바꾸지_않는다(self):
        self._stub({"pass": 1, "total": 2}, {"pass": 2, "total": 2})
        self.mod.cmd_run(_args())
        exp = self._ledger()[-1]["exp"]
        body = self.root / ".claude/policy/developer.md"
        self.mod.cmd_promote(_args(exp=exp, yes=False))
        self.assertEqual(body.read_text(encoding="utf-8"), "본체 정책\n", "dry-run 이 본체를 썼다")
        self.assertNotIn("PROMOTED", [r.get("outcome") for r in self._ledger()])
        self.mod.cmd_promote(_args(exp=exp, yes=True))
        self.assertEqual(body.read_text(encoding="utf-8").strip(), "새 지시")

    def test_KEEP_이_아닌_실험은_승격할_수_없다(self):
        self._stub({"pass": 2, "total": 4}, {"pass": 2, "total": 4})
        self.mod.cmd_run(_args())
        exp = self._ledger()[-1]["exp"]
        self.assertEqual(self.mod.cmd_promote(_args(exp=exp, yes=True)), 1)

    def test_정책_파일이_없는_실험은_승격을_거부한다(self):
        """예전엔 아무것도 복사하지 않고 PROMOTED 를 기록했다 — 원장이 거짓말한다."""
        self.mod._append_ledger({"exp": "exp-900", "outcome": "KEEP", "role": "developer",
                                 "base": "1/2", "cand": "2/2", "delta": 0.5,
                                 "cand_accuracy": 0, "scenarios": ["S01"], "repeats": 1})
        (self.ar / "exp-900" / "policy").mkdir(parents=True)
        self.assertEqual(self.mod.cmd_promote(_args(exp="exp-900", yes=True)), 1)
        self.assertNotIn("PROMOTED", [r.get("outcome") for r in self._ledger()])


if __name__ == "__main__":
    print(f"대상: {_TARGET}")
    unittest.main(verbosity=2)
