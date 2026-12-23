#!/usr/bin/env python3
"""`LINT-FL` 의 관측 — 원장 **어휘**와 판정 분기가 실제로 갈리는지 본다 (F051).

## 왜 이것이 있나

2026-12-23 실측: `grep -rl "LINT-FL\\|check_feature_list" tests/` → **0건**.
이 검사기는 원장(`feature_list.json`)의 유일한 기계 가드인데 **아무도 보고 있지
않았다.** 그래서 선언만 있고 배선되지 않은 어휘 목록(`status_order` — 선언 1건,
사용 0건)이 오래 살아남았고, 결과는 이랬다:

    사본 원장에서 `"review"` → `"reviw"` (오타 한 글자)
      ① `passes=false & status != done` 이라 `passes×status 정합성 OK` **PASS**
      ② 의존성 순서 CONCERN 은 `("in-progress","review","qa","done")` 튜플에 없어 침묵
      → LINT-FL 요약 CONCERN 15 → 14, **exit 0**

판정이 **줄어드는데 초록이 짙어졌다.** 게이트가 꺼진 것을 게이트 자신이 통과로
보고한 것이고, 그것이 이 리포가 반복해서 배운 실패 형태다("모름을 괜찮음으로
읽는다"). 테스트의 무게는 전부 그 방향에 있다 — **침묵하면 안 되는 곳에서
침묵하는가**.

## 무엇을 태우는가 — 실제 원장이 아니라 **사본 원장**

`check_fl` 은 `_FEATURE_LIST`(= 리포 루트의 `feature_list.json`)를 읽는다. 그 경로는
`Path(__file__).resolve().parents[2]` 에서 나온다. 그래서 모듈 상수를 바꿔치기하는
대신 **그 배치를 그대로 짓는다** — 임시 트리에 `.claude/bin/lint.py` 사본을 두면
검사기가 **자기 힘으로** 임시 트리의 원장을 찾는다 (`tests/test_parallel.py` 의
`_sandbox` 와 같은 처방).

주입이 아니라 배치를 쓰는 이유는 이 리포에 **죽은 배선**의 전례가 있어서다
(`SCHEMA_CHECK` — 출력에는 쓰이고 실제 읽기에는 안 쓰였다). 여기서는 바꿔치기할
변수가 없고, 그래도 혹시 모르니 `IsolationTest` 가 "사본만 읽었다" 를 직접 단언한다.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_LINT = _PROJECT_ROOT / ".claude" / "bin" / "lint.py"


def _load(path: Path):
    """사본 `lint.py` 를 **그 자리에서** 적재한다 — 경로 해석이 사본 기준이 된다."""
    spec = importlib.util.spec_from_file_location("_lint_fl_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _feat(fid: str, *, status: str = "todo", passes: bool = False,
          deps=None, **extra) -> dict:
    """테스트용 feature 한 건. INFO 가 섞이지 않게 선택 필드까지 채운다."""
    f = {"id": fid, "title": f"{fid} 제목", "status": status, "passes": passes,
         "priority": "medium", "estimated_sessions": 1,
         "dependencies": list(deps or [])}
    f.update(extra)
    return f


class _FlCase(unittest.TestCase):
    """사본 원장을 짓고 `check_fl()` 을 태우는 공통 바탕."""

    def run_fl(self, features=None, *, raw: str = None, ledger: bool = True) -> list:
        """
        Args:
            features: 원장에 넣을 feature 목록 (JSON 으로 직렬화).
            raw: 직렬화 대신 그대로 쓸 본문 (깨진 JSON 관측용).
            ledger: False 면 원장 파일을 **만들지 않는다**.

        Returns:
            list[dict]: `check_fl()` 결과.
        """
        td = tempfile.TemporaryDirectory(prefix="lint-fl-")
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        (root / ".claude" / "bin").mkdir(parents=True)
        shutil.copy(_LINT, root / ".claude" / "bin" / "lint.py")
        if ledger:
            body = raw if raw is not None else json.dumps(features or [],
                                                          ensure_ascii=False)
            (root / "feature_list.json").write_text(body, encoding="utf-8")
        self.root = root
        self.mod = _load(root / ".claude" / "bin" / "lint.py")
        return self.mod.check_fl()

    # ── 단언 보조 ─────────────────────────────────────────────────────────
    @staticmethod
    def labels(results, target: str = None) -> list:
        return [r["label"] for r in results
                if target is None or r["target"] == target]

    @staticmethod
    def messages(results, label: str = None, target: str = None) -> list:
        return [r["message"] for r in results
                if (label is None or r["label"] == label)
                and (target is None or r["target"] == target)]

    def assertBlocks(self, results, target, needle):
        """`target` 에 `needle` 을 담은 BLOCK 이 있어야 한다."""
        got = self.messages(results, "BLOCK", target)
        self.assertTrue(any(needle in m for m in got),
                        f"{target} 에 {needle!r} BLOCK 이 없다 — 실제: {got}")


# ---------------------------------------------------------------------------
# AC1 — 어휘가 한 곳에서 정의되고 **실제로 강제된다**
# ---------------------------------------------------------------------------

class VocabularyTest(_FlCase):

    def test_어휘에_없는_status_는_BLOCK(self):
        res = self.run_fl([_feat("F001", status="reviw")])
        self.assertBlocks(res, "F001", "어휘에 없다")

    def test_어휘에_없는_status_는_정합성_PASS_를_받지_못한다(self):
        """재현된 거짓말 그대로 — 오타인데 `passes×status 정합성 OK` 가 찍혔다."""
        res = self.run_fl([_feat("F001", status="reviw")])
        self.assertNotIn("PASS", self.labels(res, "F001"),
                         f"오타 status 가 PASS 를 받았다: {self.messages(res, 'PASS', 'F001')}")

    def test_오타가_의존성_순서_CONCERN_을_지우면_그_자리에_BLOCK_이_남는다(self):
        """판정이 **줄어드는데 초록이 짙어지는** 통로를 막는다."""
        ok = self.run_fl([_feat("F001"), _feat("F002", status="review", deps=["F001"])])
        self.assertIn("CONCERN", self.labels(ok, "F002"))

        typo = self.run_fl([_feat("F001"), _feat("F002", status="reviw", deps=["F001"])])
        self.assertNotIn("CONCERN", self.labels(typo, "F002"))
        self.assertIn("BLOCK", self.labels(typo, "F002"),
                      "CONCERN 이 사라졌는데 아무 판정도 남지 않았다 — 게이트가 꺼졌다")

    def test_status_가_None_이어도_어휘_밖이라_BLOCK(self):
        """키는 있는데 값이 `null` — 전엔 `continue` 로 **모든 판정을 건너뛰었다**."""
        res = self.run_fl([_feat("F001", status=None)])
        self.assertBlocks(res, "F001", "어휘에 없다")

    def test_어휘_전체가_BLOCK_없이_통과한다(self):
        """`retired` 를 포함한 어휘 6종이 **실제로 허용**되는지 — 정의 지점의 관측."""
        self.run_fl([])                        # 사본 모듈을 적재한다
        vocab = self.mod._STATUS_VOCAB
        self.assertIn("retired", vocab)
        for status in vocab:
            with self.subTest(status=status):
                res = self.run_fl([_feat("F001", status=status,
                                         passes=(status == "done"))])
                self.assertEqual([], self.messages(res, "BLOCK", "F001"))

    def test_passes_가_bool_이_아니면_BLOCK(self):
        """문자열 `"true"` 는 값이 아니다 — 전엔 else 로 떨어져 PASS 였다."""
        res = self.run_fl([_feat("F001", passes="true")])
        self.assertBlocks(res, "F001", "true/false 가 아니다")
        self.assertNotIn("PASS", self.labels(res, "F001"))


# ---------------------------------------------------------------------------
# AC2 — passes × status 판정 분기
# ---------------------------------------------------------------------------

class PassesStatusTest(_FlCase):

    def test_passes_true_인데_status_가_done_이_아니면_BLOCK(self):
        res = self.run_fl([_feat("F001", status="review", passes=True)])
        self.assertBlocks(res, "F001", "done 이어야 함")

    def test_status_done_인데_passes_false_면_BLOCK(self):
        res = self.run_fl([_feat("F001", status="done", passes=False)])
        self.assertBlocks(res, "F001", "passes=true 이어야 함")

    def test_정합하면_PASS_가_찍힌다(self):
        res = self.run_fl([_feat("F001", status="done", passes=True)])
        self.assertIn("PASS", self.labels(res, "F001"))
        self.assertEqual([], self.messages(res, "BLOCK", "F001"))

    def test_필수_필드가_없으면_BLOCK(self):
        for field in ("passes", "status", "id"):
            with self.subTest(field=field):
                feat = _feat("F001")
                feat.pop(field)
                res = self.run_fl([feat])
                target = "F001" if field != "id" else "UNKNOWN"
                self.assertBlocks(res, target, f"필수 필드 누락: {field}")


# ---------------------------------------------------------------------------
# AC3 — `retired` 의 의미 고정
# ---------------------------------------------------------------------------

class RetiredTest(_FlCase):
    """`retired` 의 세 가지 뜻을 하나씩 고정한다.

    셋째(은퇴한 것을 의존하면 어떻게 되는가)의 선택은 **BLOCK** 이다. 근거는
    `lint.py` 의 그 판정 자리에 적어 뒀고, 요지는: 침묵은 이 Feature 가 고발하는
    결함 자체이고, 순서 CONCERN 재사용은 문구("아직 passes=false")가 거짓인 데다
    영영 빠지지 않아 상시 CONCERN 이 된다. BLOCK 은 선언이 실제로 생겼을 때만
    울리고 출구가 둘(의존을 끊는다 / 은퇴를 되돌린다) 다 원장 한 줄이다.
    """

    def test_retired_인데_passes_true_면_BLOCK(self):
        res = self.run_fl([_feat("F001", status="retired", passes=True)])
        self.assertBlocks(res, "F001", "done 이어야 함")

    def test_retired_는_의존성_순서_CONCERN_의_대상이_아니다(self):
        """진행 중이 아니므로 '선행이 아직 미완료' 가 성립하지 않는다."""
        res = self.run_fl([_feat("F001"),
                           _feat("F002", status="retired", deps=["F001"])])
        self.assertNotIn("CONCERN", self.labels(res, "F002"))
        self.assertEqual([], self.messages(res, "BLOCK", "F002"))

    def test_열려있는_feature_가_은퇴한_선행을_의존하면_BLOCK(self):
        for status in ("todo", "in-progress", "review", "qa"):
            with self.subTest(status=status):
                res = self.run_fl([_feat("F001", status="retired"),
                                   _feat("F002", status=status, deps=["F001"])])
                self.assertBlocks(res, "F002", "영영 passes=true 가 되지 않는다")

    def test_은퇴한_선행은_선행_미완료_CONCERN_으로_보고되지_않는다(self):
        """문구가 거짓이 되는 길을 막는다 — '아직' 은 곧 된다는 뜻으로 읽힌다."""
        res = self.run_fl([_feat("F001", status="retired"),
                           _feat("F002", status="review", deps=["F001"])])
        self.assertEqual([], self.messages(res, "CONCERN", "F002"))

    def test_이미_끝난_feature_의_은퇴한_선행은_INFO_로_남는다(self):
        """선행은 은퇴 **전에** 소용을 다했다 — 끝난 이력을 고치라고 막지 않는다."""
        res = self.run_fl([_feat("F001", status="retired"),
                           _feat("F002", status="done", passes=True, deps=["F001"])])
        self.assertEqual([], self.messages(res, "BLOCK", "F002"))
        self.assertTrue(any("retired" in m for m in self.messages(res, "INFO", "F002")),
                        f"기록이 남지 않았다: {self.messages(res, 'INFO', 'F002')}")

    def test_은퇴한_것끼리의_의존은_막지_않는다(self):
        """둘 다 포기된 선언이라 사람이 정할 것이 없다."""
        res = self.run_fl([_feat("F001", status="retired"),
                           _feat("F002", status="retired", deps=["F001"])])
        self.assertEqual([], self.messages(res, "BLOCK", "F002"))


# ---------------------------------------------------------------------------
# AC2 — 의존성 분기
# ---------------------------------------------------------------------------

class DependencyTest(_FlCase):

    def test_존재하지_않는_의존_ID_는_BLOCK(self):
        res = self.run_fl([_feat("F001", deps=["F999"])])
        self.assertBlocks(res, "F001", "존재하지 않는 ID 참조: F999")

    def test_선행이_아직_passes_false_면_CONCERN(self):
        for status in ("in-progress", "review", "qa", "done"):
            with self.subTest(status=status):
                res = self.run_fl([_feat("F001"),
                                   _feat("F002", status=status,
                                         passes=(status == "done"), deps=["F001"])])
                self.assertTrue(
                    any("아직 passes=false" in m
                        for m in self.messages(res, "CONCERN", "F002")),
                    f"{status} 인데 선행 미완료 CONCERN 이 없다")

    def test_아직_시작하지_않은_todo_는_선행_CONCERN_대상이_아니다(self):
        res = self.run_fl([_feat("F001"), _feat("F002", status="todo", deps=["F001"])])
        self.assertEqual([], self.messages(res, "CONCERN", "F002"))

    def test_선행에_passes_가_없으면_충족으로_읽지_않는다(self):
        """`.get("passes", True)` 였다 — 모름을 '충족' 으로 읽던 자리."""
        dep = _feat("F001")
        dep.pop("passes")
        res = self.run_fl([dep, _feat("F002", status="review", deps=["F001"])])
        self.assertTrue(
            any("아직 passes=false" in m for m in self.messages(res, "CONCERN", "F002")),
            "선행의 passes 가 없는데 CONCERN 이 침묵했다")


# ---------------------------------------------------------------------------
# AC2 — 원장을 **읽지 못한** 경우 (모름은 괜찮음이 아니다)
# ---------------------------------------------------------------------------

class LedgerReadTest(_FlCase):

    def test_원장이_없으면_BLOCK(self):
        res = self.run_fl(ledger=False)
        self.assertBlocks(res, "feature_list.json", "존재하지 않")

    def test_깨진_JSON_은_BLOCK_이지_INFO_가_아니다(self):
        res = self.run_fl(raw="{ 이건 JSON 이 아니다")
        self.assertBlocks(res, "feature_list.json", "읽지 못했다")
        self.assertEqual([], self.messages(res, "INFO", "feature_list.json"))

    def test_최상위가_배열이_아니면_BLOCK(self):
        res = self.run_fl(raw=json.dumps({"features": []}))
        self.assertBlocks(res, "feature_list.json", "배열이 아니다")


# ---------------------------------------------------------------------------
# 격리 배선이 **죽은 배선이 아님**을 직접 단언한다
# ---------------------------------------------------------------------------

class IsolationTest(_FlCase):

    def test_검사기는_실트리가_아니라_사본_원장을_읽는다(self):
        res = self.run_fl([_feat("FZZZ")])
        self.assertEqual(self.mod._FEATURE_LIST, self.root / "feature_list.json")
        targets = {r["target"] for r in res}
        self.assertEqual({"FZZZ"}, targets,
                         "사본 밖의 feature 가 섞였다 — 실제로는 리포 원장을 읽고 있다")

    def test_사본_원장을_고치면_판정이_따라_바뀐다(self):
        """읽는 시늉만 하는 배선이면 이 두 판정이 같아진다."""
        clean = self.run_fl([_feat("F001", status="review")])
        dirty = self.run_fl([_feat("F001", status="reviw")])
        self.assertEqual([], self.messages(clean, "BLOCK", "F001"))
        self.assertNotEqual([], self.messages(dirty, "BLOCK", "F001"))


# ---------------------------------------------------------------------------
# 판정이 **종료 코드까지** 간다 (게이트 배선)
# ---------------------------------------------------------------------------

class CliTest(_FlCase):

    def _cli(self, features) -> int:
        self.run_fl(features)          # 사본 트리를 짓는다
        proc = subprocess.run(
            [sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
             "check", "--only=LINT-FL", "--strict"],
            cwd=self.root, capture_output=True, text=True)
        self.out = proc.stdout
        return proc.returncode

    def test_어휘를_어긴_원장은_strict_에서_exit_1(self):
        self.assertEqual(1, self._cli([_feat("F001", status="reviw")]), self.out)

    def test_어휘를_지킨_원장은_strict_에서_exit_0(self):
        self.assertEqual(0, self._cli([_feat("F001", status="retired")]), self.out)


class InfoTest(_FlCase):

    def test_priority_와_estimated_sessions_누락은_INFO(self):
        feat = _feat("F001")
        feat.pop("priority")
        feat.pop("estimated_sessions")
        res = self.run_fl([feat])
        infos = self.messages(res, "INFO", "F001")
        self.assertTrue(any("priority" in m for m in infos), infos)
        self.assertTrue(any("estimated_sessions" in m for m in infos), infos)


if __name__ == "__main__":
    unittest.main()
