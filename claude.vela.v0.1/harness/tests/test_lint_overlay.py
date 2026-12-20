"""LINT-CO · LINT-FREEZE — 내용 오버레이와 동결 스냅샷의 가드 (F021 / ADR-015 결정 5·6).

이 묶음이 지켜야 하는 것은 **양방향**이다:

  - 사고 재현(M1·M2·M3)이 **잡히고**
  - 정당한 편집(N1)이 **안 잡힌다**

둘 중 하나라도 뒤집히면 설계가 틀린 것이다. 특히 **N1 을 빼면 안 된다** — N1 없는
테스트 묶음은 "무조건 BLOCK 내는 검사기" 와 구별되지 않는다.

fixture 규율 (F020 이 비싸게 배운 것, `docs/reviews/F020-disposition.md`):
  - 변이와 실행은 **같은 트리**에서. 다른 트리에서 돌리면 skip 되어 "생존" 으로 보인다.
  - fixture 가 **진짜로 만들어졌는지** 먼저 단언한다. 중첩이 어긋난 fixture 에서
    기준선이 거짓 BLOCK 18건을 낸 적이 있다 — 그대로 믿었으면 결론이 통째로 틀렸다.
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re as _re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_LINT = _ROOT / ".claude" / "bin" / "lint.py"

#: fixture 변형 — **활성 셋**(2026-10-23 축소) + 동결 하나. 실제 이름이어야
#: `_CO_AXES` 멤버십이 성립한다. 축은 이제 `d2`(localllm)·`atl`(vela) 둘뿐이다.
#:
#: **이름만 적고 배치는 적지 않는다** — 배치는 `_placement` 가 실트리에서 읽는다.
_FIXTURE_VARIANTS = ("claude", "claude.loope", "claude.vela.v0.1", "localllm")

_HT_REAL = _ROOT / "src" / "harness_template"


def _placement(variant: str) -> tuple:
    """fixture 트리에서 그 변형이 살 경로 조각 — **실트리 배치를 그대로 따른다**.

    배치를 손으로 적지 않는 이유가 F042 의 사건 자체다: 2026-10-23 에 동결 트리가
    `deprecated/` 로 가자 손으로 적힌 경로가 낡았고, 그걸 지키던 fixture 는 **옛
    위치를 계속 지어** `check_freeze` 스캔 절반이 죽은 것을 못 봤다. 변이는 죽고
    테스트는 초록이었는데 그 관측이 일어난 세계가 실트리에 없었다.

    실트리를 읽으면 다음 이동에도 따라간다. 어긋나면 `tests/test_fixture_grounding.py`
    가 **그 클래스 이름으로** 보고한다.
    """
    if (_HT_REAL / "deprecated" / variant / "harness").is_dir():
        return ("deprecated", variant)
    return (variant,)


def _load_lint():
    spec = importlib.util.spec_from_file_location("_lint_under_test", _LINT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FixtureBase(unittest.TestCase):
    """실제 `lint.py` 를 fixture 루트에 복사해 **그 사본을 돌린다**.

    `_PROJECT_ROOT` 가 `__file__` 에서 파생되므로, 사본을 두면 그 트리가 프로젝트 루트가
    된다. 환경변수로 바꿀 수 없어서 이 방식이다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        self._copy_lint_with_fixture_axes()
        self.ht = self.root / "src" / "harness_template"
        for v in _FIXTURE_VARIANTS:
            (self._vroot(v) / ".claude" / "agents").mkdir(parents=True)
            (self._vroot(v) / ".claude" / "commands").mkdir(parents=True)
        (self.root / ".claude" / "agents").mkdir(parents=True)
        (self.root / ".claude" / "commands").mkdir(parents=True)
        self._write_reviewer()
        self._write_retro()
        self._write_freeze_manifest()
        # 양의 목록(`_SCOPE_REQUIRED`)을 만족시킨다 — 안 채우면 모든 케이스가
        # "경로류가 비었다" BLOCK 에 묻혀 fixture 가 아무것도 구별하지 못한다.
        for prefix in _load_lint()._SCOPE_REQUIRED:
            for v in _FIXTURE_VARIANTS:
                if v == "claude":
                    continue        # 동결 변형은 LINT-CO 참여 대상이 아니다
                self._put(v, f"{prefix}keep.md", "same\n")

    def tearDown(self):
        self.tmp.cleanup()

    def _copy_lint_with_fixture_axes(self):
        """`lint.py` 를 복사하되 **선언 목록을 fixture 가 가진 파일로** 바꾼다.

        여기서 검증하는 것은 *우리 리포의 선언이 맞는가* 가 아니라 **메커니즘**이다.
        실제 선언을 그대로 쓰면 fixture 에 없는 것들이 "선언했는데 스캔에 없다" 로
        터진다 — 그건 fixture 의 사정이지 결함이 아니다 (수를 적지 않는다: 세려면
        `len(lint._CONTENT_OVERLAY_AXES)`. 전 판의 '22종 … 20종' 은 변형 축소로 낡았다).
        실제 선언의 건전성은
        `RealTreeCoverageTest` 가 실트리에서 본다.
        """
        import re
        src = _LINT.read_text(encoding="utf-8")
        new = ('_CONTENT_OVERLAY_AXES = {\n'
               '    ".claude/agents/reviewer.md": {"d2", "atl"},\n'
               '    ".claude/commands/retro.md": {"d2"},\n'
               '}\n')
        patched, n = re.subn(r"_CONTENT_OVERLAY_AXES = \{.*?\n\}\n", new, src,
                             count=1, flags=re.S)
        assert n == 1, "선언 블록을 못 찾았다 — fixture 가 실제 선언을 쓰게 된다"
        (self.root / ".claude" / "bin" / "lint.py").write_text(patched, encoding="utf-8")

    # ── fixture 작성 ─────────────────────────────────────────────────
    def _vroot(self, variant: str) -> Path:
        """fixture 트리에서 그 변형의 `harness/` — 배치는 실트리를 따른다."""
        return self.ht.joinpath(*_placement(variant), "harness")

    def _put(self, variant: str | None, rel: str, text: str) -> Path:
        base = self.root if variant is None else self._vroot(variant)
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def _write_reviewer(self):
        """축 {d2, atl} — 살아 있는 두 축을 **모두** 쓰는 유일한 모양.

        2026-10-23 축소 후 비동결 변형은 loope·vela·localllm 셋뿐이고, 분할을 실제로
        만드는 축은 `d2`(localllm 만) 와 `atl`(vela 만) 둘뿐이다. `loop`·`pm`·`hermes` 는
        셋 모두가 가지므로 **축 밖이 비어** 아무것도 가르지 못한다 (= 죽은 축).
        """
        base = "# reviewer\nbase\n"
        self._put(None, ".claude/agents/reviewer.md", base)        # MAIN ≡ loope
        self._put("claude.loope", ".claude/agents/reviewer.md", base)
        self._put("localllm", ".claude/agents/reviewer.md", base + "상대경로 우선\n")
        self._put("claude.vela.v0.1", ".claude/agents/reviewer.md", base + "ADR-023\n")
        self._put("claude", ".claude/agents/reviewer.md", "# reviewer\nphase0\n")   # 동결

    def _write_retro(self):
        """축 {d2} — 프로필 `(base)` 가 3 보유인 유일한 파일.

        `reviewer.md` 의 `(base)` 는 {MAIN, loope} 2 보유라 "일부만 미러" 와 "미선언 축
        분기" 를 구별할 수 없다. 여기서는 (base)={MAIN, loope, vela} 라서 vela 가 혼자
        갈리는 모양(N3)이 성립한다.
        """
        base = "# retro\nbase\n"
        for v in (None, "claude.loope", "claude.vela.v0.1"):
            self._put(v, ".claude/commands/retro.md", base)
        self._put("localllm", ".claude/commands/retro.md", base + "로컬 LLM 주석\n")
        self._put("claude", ".claude/commands/retro.md", "# retro\nphase0\n")

    def _write_freeze_manifest(self):
        files = {}
        for q in sorted(self._vroot("claude").parent.rglob("*")):
            if q.is_file():
                files[str(q.relative_to(self.root))] = {
                    "sha256": hashlib.sha256(q.read_bytes()).hexdigest(),
                    "reason": "phase0"}
        (self.root / ".claude" / "freeze-manifest.json").write_text(
            json.dumps({"files": files}, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── 실행 ─────────────────────────────────────────────────────────
    def _run(self, checker: str) -> tuple:
        res = subprocess.run(
            [sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
             "check", "--only", checker],
            capture_output=True, text=True, cwd=str(self.root))
        out = res.stdout
        blocks = [ln for ln in out.splitlines() if "| BLOCK |" in ln]
        return blocks, out


class OverlayFixture(_FixtureBase):
    """사고 재현(M*)과 음성 대조(N*) — 묶음의 본체.

    fixture 는 `_FixtureBase` 가 짓는다. 분리한 이유는 **상속으로 케이스가 복제되면
    "무엇이 잡았는가" 를 이름으로 지목할 수 없기 때문**이다 (F020 이 비싸게 배운 규율).
    """

    # ── 0. fixture 자체가 성립하는가 ─────────────────────────────────
    def test_fixture_가_올바르고_기준선이_깨끗하다(self):
        """이 단언이 **먼저** 와야 한다.

        중첩이 어긋난 fixture(`harness/.claude/.claude`)에서 기준선이 거짓 BLOCK 18건을
        낸 전례가 있다. 그 상태에서 변이를 걸면 "잡혔다" 가 전부 거짓이 된다.
        """
        self.assertFalse(list(self.root.rglob(".claude/.claude")),
                         "fixture 가 중첩됐다 — 기준선이 거짓 BLOCK 을 낸다")
        self.assertTrue((self.ht / "claude.loope" / "harness" / ".claude" /
                         "agents" / "reviewer.md").is_file())
        for checker in ("LINT-CO", "LINT-FREEZE"):
            blocks, out = self._run(checker)
            self.assertEqual(blocks, [], f"{checker} 기준선이 깨끗하지 않다:\n{out}")
        out = self._run("LINT-CO")[1]
        self.assertIn("공유 파일", out, "공유 파일을 하나도 못 찾았다 — 검사기가 공회전한다")
        # 이 fixture 는 git 리포가 **아니다** → 추적 목록을 못 얻으므로 디스크로 내려간다.
        # 그 강등이 **조용하면** 안 된다 — 로컬 산출물이 섞여 거짓 BLOCK 이 날 수 있는데
        # 아무도 모른다. CONCERN 이 뜨는지 고정한다 (그걸 지우는 변이가 생존했다).
        self.assertIn("git 추적 목록 없음", out,
                      "git 없이 디스크를 훑으면서 아무 말도 하지 않았다 — 조용한 강등이다")

    def test_공유_파일이_하나도_없으면_BLOCK_이다(self):
        """검사기가 **공회전**하는 상태 — 비교할 사본이 없는데 조용히 PASS 하면 안 된다.

        위 기준선 테스트의 `assertIn("공유 파일", out)` 은 PASS 행의 문구를 볼 뿐이라
        이 판정을 **관측하지 않는다** (실측: BLOCK→INFO 변이가 생존). 공유가 0 이 되는
        현실적 경로는 변형을 전부 보관소로 옮기는 것이다 — 그러면 비교 대상이 MAIN
        하나만 남아 모든 파일의 보유가 1 이 된다.
        """
        dep = self.ht / "deprecated"
        dep.mkdir(parents=True, exist_ok=True)
        for v in _FIXTURE_VARIANTS:
            if v == "claude":
                continue            # 동결 변형은 원래 CO 참여 대상이 아니다
            (self.ht / v).rename(dep / v)
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"비교할 사본이 없는데 조용히 통과했다:\n{out}")
        self.assertIn("공유 파일을 하나도 못 찾았다", "\n".join(blocks))

    def test_git_추적_목록을_못_얻으면_CONCERN_으로_말한다(self):
        """**라벨까지** 고정한다 — 기준선 테스트는 메시지만 보므로 강등이 숨는다.

        `CONCERN`→`INFO` 변이가 실제로 생존했다. INFO 는 `--strict` 가 세지 않고
        보고서에서도 눈에 띄지 않으니, 그 상태를 "말했다" 고 할 수 없다. `LINT-SSOT`
        쪽 같은 판정(`test_git_없이_디스크를_훑으면_조용하지_않다`)과 같은 모양으로 쓴다 —
        같은 위험에 검사기마다 정책이 다르면 약한 쪽으로 샌다.
        """
        out = self._run("LINT-CO")[1]
        row = next((l for l in out.splitlines() if "git 추적 목록 없음" in l), "")
        self.assertTrue(row,
                        "git 없이 디스크를 훑으면서 아무 말도 하지 않았다 — 조용한 강등이다")
        self.assertIn("| CONCERN |", row,
                      f"강등이 INFO 로 내려가 묻혔다: {row.strip()[:120]}")

    # ── M1·M3: 2026-10-19 사고 재현 ──────────────────────────────────
    def test_M1_일괄복사가_오버레이를_지우면_잡힌다(self):
        """사고 본체 — main 사본을 전 변형에 복사하면 세 프로필이 한 내용이 된다."""
        src = (self.root / ".claude" / "agents" / "reviewer.md").read_text(encoding="utf-8")
        for v in _FIXTURE_VARIANTS:
            self._put(v, ".claude/agents/reviewer.md", src)
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"일괄 복사가 잡히지 않았다:\n{out}")
        self.assertIn("오버레이 소실", "\n".join(blocks))
        self.assertIn("reviewer.md", "\n".join(blocks))

    def test_M3_한_변형의_의도된_차이가_지워지면_잡힌다(self):
        """한 사본만 부모 내용으로 되돌리는 — 미러 사고의 실제 모양.

        원래 aif 2 사본으로 썼다. aif 가 deprecated 로 빠진 뒤 **같은 모양을 vela 로**
        옮겼다 — 되돌리는 대상이 바뀌었을 뿐 검출해야 하는 사실은 같다.
        """
        parent = (self.ht / "claude.loope" / "harness" / ".claude" / "agents" /
                  "reviewer.md").read_text(encoding="utf-8")
        self._put("claude.vela.v0.1", ".claude/agents/reviewer.md", parent)
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"오버레이 차이 소실이 잡히지 않았다:\n{out}")
        self.assertIn("오버레이 소실", "\n".join(blocks))

    # ── M2: LINT-CO 가 **못 잡는다**는 사실을 고정한다 ───────────────
    def test_M2_baseline_덮어쓰기는_CO_가_아니라_FREEZE_가_잡는다(self):
        """역할 분담을 고정한다 — 둘을 한 검사기로 합치려는 다음 사람을 위해.

        동결을 축으로 모델링하면 "baseline 은 늘 달라야 한다" 가 되어 Karpathy 동기화가
        영구 금지된다. 그래서 별도 기전이고, 그 경계가 여기서 실측으로 남는다.

        **무엇이 제외하는지 주의한다** (F042): 2026-10-23 이후 동결 변형은 `deprecated/`
        에 살고, fixture 도 실배치를 따르므로 여기서 LINT-CO 를 막는 것은 `_CO_FROZEN`
        이 아니라 **깊이**다(보관된 변형은 한 단 깊어 한 단 순회가 닿지 않는다). 즉 이
        테스트는 `_CO_FROZEN` 을 관측하지 **않는다**. 그 분기는 동결 변형이 활성 위치로
        되살아날 때만 도달하고, 그것을 고정하는 것이 `FrozenActiveLayoutTest` 다.
        """
        loop = (self.ht / "claude.loope" / "harness" / ".claude" / "agents" /
                "reviewer.md").read_text(encoding="utf-8")
        self._put("claude", ".claude/agents/reviewer.md", loop)
        co_blocks, _ = self._run("LINT-CO")
        self.assertEqual(co_blocks, [], "LINT-CO 가 동결 변형을 보고 있다 — 참여 제외여야 한다")
        fz_blocks, out = self._run("LINT-FREEZE")
        self.assertTrue(fz_blocks, f"동결 위반이 잡히지 않았다:\n{out}")
        self.assertIn("동결 파일이 바뀌었다", "\n".join(fz_blocks))

    # ── N1: 음성 대조 — 이것이 통과해야 설계가 성립한다 ──────────────
    def test_N1_모든_비동결_사본에_같은_수정은_통과한다(self):
        """**이 테스트를 빼면 안 된다.**

        기대 해시 표였다면 여기서 갈래 수만큼 틀어진다. 파생 분할을 고른 이유가
        정확히 이것이다 — `reviewer.md` 는 리뷰어 행동을 조정할 때마다 바뀐다.
        """
        for variant in (None, "claude.loope", "claude.vela.v0.1", "localllm"):
            base = self.root if variant is None else self.ht / variant / "harness"
            p = base / ".claude" / "agents" / "reviewer.md"
            p.write_text(p.read_text(encoding="utf-8") + "\n공통 규율 한 줄 추가\n",
                         encoding="utf-8")
        blocks, out = self._run("LINT-CO")
        self.assertEqual(blocks, [], f"정당한 편집이 BLOCK 됐다 — 검사기가 과하다:\n{out}")

    # ── N2·N3: 부분 미러와 미선언 축 ─────────────────────────────────
    def test_N2_부분_미러가_잡힌다(self):
        """같은 프로필`(base)`={MAIN, loope} 안에서 **한쪽만** 편집.

        수정이 갈 곳에 다 가지 않은 것 — 미러를 빠뜨렸을 때의 실제 모양이다.
        """
        p = self.root / ".claude" / "agents" / "reviewer.md"
        p.write_text(p.read_text(encoding="utf-8") + "\n여기만 고쳤다\n", encoding="utf-8")
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"부분 미러가 잡히지 않았다:\n{out}")
        self.assertIn("선언 안 된 분기", "\n".join(blocks))

    def test_선언되지_않은_파일은_축_공집합_기본값이다(self):
        """**검사기를 돌려서** 본다 — 전에는 테스트가 스스로 기본값을 계산했다.

        `self.assertEqual(_co_profile(v, _CONTENT_OVERLAY_AXES.get(rel, set())), frozenset())`
        는 동어반복이다. 테스트가 `.get(…, set())` 을 직접 넣으므로 **검사기의 기본값을
        보지 않는다**. 실제로 기본값을 fail-open(`set(_CO_AXES)`)으로 바꾸는 변이가 17건을
        전부 통과했다 (리뷰 MUST-4 / 변이 m8).

        선언 없는 파일은 축 ∅ 이어야 하므로 **모든 비동결 트리에서 같아야 한다**.
        fail-open 이면 프로필이 서로 달라져 갈려도 통과한다.
        """
        self._put("claude.vela.v0.1", ".claude/commands/handoff.md", "# handoff\nA\n")
        self._put("claude.loope", ".claude/commands/handoff.md", "# handoff\nB\n")
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"선언 없는 파일이 갈렸는데 통과했다 — 기본값이 "
                                f"fail-open 이다:\n{out}")
        self.assertIn("handoff.md", "\n".join(blocks))
        self.assertIn("선언 안 된 분기", "\n".join(blocks))

    def test_두_트리만_공유하는_파일도_검사한다(self):
        """공유 임계(`len(m) >= 2`)를 고정한다 — 임계를 올리는 변이가 생존했다.

        실트리에서 `atl`(vela 전용) 파일이 정확히 그 구간이다. fixture 에 2 트리
        공유 파일이 없으면 임계가 아무것도 막지 않는다 (리뷰 SHOULD-7 / 변이 m7).
        """
        self._put("claude.loope", ".claude/commands/two-only.md", "# two\nA\n")
        self._put("claude.vela.v0.1", ".claude/commands/two-only.md", "# two\nB\n")
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"2 트리만 공유하는 파일이 검사에서 빠졌다:\n{out}")
        self.assertIn("two-only.md", "\n".join(blocks))

    def test_죽은_축_선언이_잡힌다(self):
        """축 안·밖 중 한쪽만 파일을 보유하면 그 선언은 아무것도 제약하지 않는다.

        검사기에서 이 검출(⓪)을 지워도 실트리 커버리지 테스트는 통과했다 — 그 테스트가
        검사기 대신 **데이터를 직접** 보기 때문이다 (재리뷰: 여섯 번째 공회전 형태).
        그래서 여기서 **검사기를 돌려** 고정한다.
        """
        # 이 fixture 에 **없는** 변형만 가진 축(`nw` = productnw)을 붙인다 → 이 파일을
        # 가진 변형 중 축 안이 비어 분할이 원리적으로 불가능해진다. 리뷰어가 실트리에서
        # `nw` 로 쓴 것과 같은 변이다.
        lintpy = self.root / ".claude" / "bin" / "lint.py"
        src = lintpy.read_text(encoding="utf-8")
        old_decl = '".claude/agents/reviewer.md": {"d2", "atl"},'
        self.assertEqual(src.count(old_decl), 1, "선언을 못 찾았다")
        lintpy.write_text(
            src.replace(old_decl, '".claude/agents/reviewer.md": {"d2", "atl", "nw"},', 1),
            encoding="utf-8")
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"죽은 축 선언이 잡히지 않았다:\n{out}")
        self.assertIn("죽은 축 선언", "\n".join(blocks))

    def test_CO_AXES_에_없는_축을_선언하면_BLOCK_이다(self):
        """오타난 축은 `_co_profile` 에서 **아무 변형에도 안 걸려** 늘 ∅ 이 된다.

        그러면 그 파일은 "축 ∅ = 어디서나 같아야 함" 으로 읽혀, 의도된 오버레이가
        갈릴 때마다 거짓 BLOCK 이 나거나 선언이 조용히 무의미해진다. 데이터 쪽은
        `OverlayDeclarationTest` 가 보지만 그것은 **우리 리포의 선언**을 볼 뿐이라
        검사기의 판정을 관측하지 않는다 (BLOCK→INFO 변이가 생존).
        """
        lintpy = self.root / ".claude" / "bin" / "lint.py"
        src = lintpy.read_text(encoding="utf-8")
        old_decl = '".claude/commands/retro.md": {"d2"},'
        self.assertEqual(src.count(old_decl), 1, "선언을 못 찾았다")
        lintpy.write_text(
            src.replace(old_decl, '".claude/commands/retro.md": {"d2", "d-2"},', 1),
            encoding="utf-8")
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"`_CO_AXES` 에 없는 축이 통과했다:\n{out}")
        self.assertIn("_CO_AXES 에 없는 축을 선언했다", "\n".join(blocks))

    def test_읽지_못한_파일을_조용히_넘기지_않는다(self):
        """읽지 못한 파일은 그 트리에서 **사라져** 보유 수가 줄고 분할이 틀린 채 통과한다.

        F020 8차가 같은 모양(`UnicodeDecodeError ⊂ ValueError`)을 실측했다.
        """
        import os
        victim = self._put("claude.loope", ".claude/commands/locked.md", "x\n")
        self._put("claude.vela.v0.1", ".claude/commands/locked.md", "x\n")
        os.chmod(victim, 0o000)
        try:
            blocks, out = self._run("LINT-CO")
        finally:
            os.chmod(victim, 0o644)
        if os.geteuid() == 0:
            self.skipTest("root 는 권한을 무시해 읽기 실패를 만들 수 없다")
        self.assertTrue(blocks, f"읽지 못한 파일이 조용히 빠졌다:\n{out}")
        self.assertIn("읽지 못한 파일", "\n".join(blocks))

    def test_git_추적_밖_파일은_비교하지_않는다(self):
        """미러는 **추적되는 내용**에 대한 계약이다.

        디스크를 그대로 훑으면 로컬 산출물이 섞인다 — 실측: 메인의 gitignore 된
        `.opencode/` 가 d-2 변형들과 "갈린" 것으로 읽혀 거짓 BLOCK 8건을 냈다.
        """
        import subprocess
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": os.environ["PATH"]}
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "commit.gpgsign=false", "commit", "-qm", "t"]):
            r = subprocess.run(cmd, cwd=str(self.root), capture_output=True, env=env)
            if r.returncode != 0:
                self.skipTest(f"git 사용 불가: {r.stderr[:120]}")
        # 커밋 **뒤에** 추적되지 않은 파일을 서로 다르게 둔다
        self._put("claude.vela.v0.1", ".claude/commands/scratch.md", "A\n")
        self._put("claude.loope", ".claude/commands/scratch.md", "B\n")
        blocks, out = self._run("LINT-CO")
        self.assertEqual(blocks, [],
                         f"git 추적 밖 파일을 비교했다 — 로컬 산출물이 섞인다:\n{out}")
        self.assertNotIn("git 추적 목록 없음", out,
                         "git 리포인데 추적 목록을 못 얻었다")

    def test_N3_선언되지_않은_축으로_갈리면_잡힌다(self):
        """`retro.md` 는 축 {d2} 로 선언돼 있다. vela 만 갈리면 `atl` — 미선언 축이다."""
        self._put("claude.vela.v0.1", ".claude/commands/retro.md",
                  "# retro\nbase\nvela 전용 한 줄\n")
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"미선언 축이 잡히지 않았다:\n{out}")
        self.assertIn("retro.md", "\n".join(blocks))
        self.assertIn("선언 안 된 분기", "\n".join(blocks))


class DeprecatedStoreTest(_FixtureBase):
    """`deprecated/` 보관소가 **스캔에 들어오지 않는다**.

    제외를 두 겹으로 나눠 적는다 — **둘이 막는 모양이 다르기 때문**이다. 처음엔 하나로
    적고 behavioral 테스트 하나를 붙였는데, `_CO_NON_VARIANT_DIRS = ()` 변이에서
    **그 테스트가 생존**했다. 보관소가 빠지는 진짜 이유가 상수가 아니라 **깊이**였기
    때문이다 (`_HT.iterdir()` 는 한 단, 보관된 변형은 `deprecated/<이름>/harness` 로 두 단).
    상수만 적고 끝냈으면 **아무것도 막지 않는 가드**를 가드라고 부를 뻔했다.

      깊이 (아래 A)  — 보관된 변형은 한 단 깊어 한 단 순회가 닿지 않는다.
                       뒤집는 변경: 변형 탐색을 재귀로 바꾸는 것.
      선언 (아래 B)  — `deprecated/harness/` 라는 퇴화형만은 깊이가 못 막는다.
                       뒤집는 변경: `_CO_NON_VARIANT_DIRS = ()`.
    """

    def _dep(self, rel: str, text: str):
        p = self.ht / "deprecated" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def test_A_보관된_변형은_한_단_깊어_스캔에_닿지_않는다(self):
        """실제 보관 모양 — `deprecated/<이름>/harness/`."""
        self._dep("claude.gstack/harness/.claude/agents/reviewer.md",
                  "# reviewer\n보관소에 남은 옛 내용\n")
        blocks, out = self._run("LINT-CO")
        self.assertEqual(blocks, [], f"보관소를 스캔했다:\n{out}")
        self.assertNotIn("deprecated", out, "보관소가 검사 대상에 올라왔다")

    def test_B_보관소가_변형_모양이어도_선언이_막는다(self):
        """퇴화형 — `deprecated/harness/`. 깊이로는 못 막는 유일한 배치다.

        있을 법하지 않은 모양이라 넘길 수도 있었지만, 넘기면 `_CO_NON_VARIANT_DIRS` 는
        **아무 변이에도 죽지 않는 선언**이 된다. 가드를 적었으면 그 가드가 막는 입력이
        최소 하나는 테스트에 있어야 한다.
        """
        self._dep("harness/.claude/agents/reviewer.md", "# reviewer\n퇴화형\n")
        blocks, out = self._run("LINT-CO")
        self.assertEqual(blocks, [], f"퇴화형 보관소를 스캔했다:\n{out}")
        self.assertNotIn("deprecated", out, "보관소가 검사 대상에 올라왔다")


class FrozenActiveLayoutTest(_FixtureBase):
    """`_CO_FROZEN` 이 막는 **유일한 입력** — 동결 변형이 **활성 위치**에 있을 때.

    이 클래스는 실트리에 **없는 배치**를 일부러 짓는다. 그래서 아래
    `INTENTIONAL_LAYOUT` 으로 **스스로 신고**한다 (ADR-025 결정 3 — 선언은 중앙 목록이
    아니라 짓는 클래스에 둔다. 중앙에 두면 '어떤 테스트가 무엇을 짓는가' 에 목록이
    둘이 된다). 선언을 지우면 `tests/test_fixture_grounding.py` 가 이 클래스 이름으로
    보고하고, 반대로 fixture 를 실배치로 고치면 **선언이 낡았다고** 보고한다.

    **왜 비실재를 짓는가** (F042 AC2): 2026-10-23 축소 이후 `_CO_FROZEN` 은 실배치에서
    **도달 불가**다 — 동결 변형은 `deprecated/` 에 살고, `_co_collect` 는 보관소를 그보다
    **먼저** 건너뛴다(`_CO_NON_VARIANT_DIRS`). 즉 `and d.name not in _CO_FROZEN` 절은
    실트리에서 한 번도 평가되지 않는다. 그 분기를 살아 있게 **보이게** 하던 것이 정확히
    옛 fixture 의 비실재 배치였고, 그것이 이 Feature 가 연 사건이다.

    그래서 둘 중 하나를 골라야 했다 — 절을 지우거나, 도달하는 입력을 **선언하고** 두거나.
    지우지 않은 이유: 동결 변형을 활성 위치로 되살리는 절차가 실재한다
    (`src/harness_template/deprecated/README.md`). 되살리는 순간 LINT-CO 가 baseline 을
    비교 대상으로 삼고, 그러면 "baseline 은 늘 달라야 한다" 가 되어 Karpathy 동기화가
    영구 금지된다 — `_CO_FROZEN` 이 막는 것이 바로 그것이다. 되살릴 때 터지는 가드를
    지금 지우면 되살리는 사람이 그 사실을 알 길이 없다.
    """

    #: 의도적 **비실재** 배치 → 사유 (ADR-025 결정 3). `tests/test_fixture_grounding.py`
    #: 가 양방향으로 본다 — 선언 없는 어긋남도, 짓지 않는 선언도 보고한다.
    INTENTIONAL_LAYOUT = {
        "claude": "동결 변형을 **활성 위치로 되살리는** 절차"
                  "(src/harness_template/deprecated/README.md)의 선행 동작을 고정한다. "
                  "실트리에 그 배치는 없지만 복귀하면 생긴다 — `_CO_FROZEN` 이 막는 "
                  "유일한 입력이고, 이 fixture 가 없으면 그 분기는 어느 변이에도 죽지 않는다.",
    }

    def _vroot(self, variant: str) -> Path:
        """`claude` 만 **활성 위치**로 — 나머지는 실배치."""
        if variant == "claude":
            return self.ht / "claude" / "harness"
        return super()._vroot(variant)

    def _differ(self, variant: str, text: str):
        """축 ∅ 파일(`keep.md`)을 그 변형에서만 갈라 놓는다."""
        for prefix in _load_lint()._SCOPE_REQUIRED:
            self._put(variant, f"{prefix}keep.md", text)

    def test_fixture_가_동결_변형을_활성_위치에_짓는다(self):
        """선언이 가리키는 **그 배치**를 실제로 짓는지 먼저 단언한다.

        fixture 가 진짜로 만들어졌는지 묻지 않으면 아래 두 단언이 무엇에 대한
        단언인지 알 수 없다 (F020 이 비싸게 배운 규율).
        """
        self.assertTrue((self.ht / "claude" / "harness").is_dir(),
                        "활성 위치에 동결 트리를 짓지 못했다 — 선언이 가리키는 배치가 아니다")
        self.assertFalse((self.ht / "deprecated" / "claude").exists(),
                         "보관 위치에도 지었다 — 입력이 둘이면 무엇을 관측했는지 모른다")

    def test_활성_위치의_동결_변형은_CO_에서_제외된다(self):
        """변이 `_CO_FROZEN = ()` 가 이 테스트를 죽인다."""
        self._differ("claude", "# keep\nphase0 라 원래 다르다\n")
        blocks, out = self._run("LINT-CO")
        self.assertEqual(blocks, [], f"LINT-CO 가 동결 변형을 비교 대상에 넣었다:\n{out}")

    def test_같은_자리의_비동결_변형은_잡힌다(self):
        """**공회전 방지** — 위 단언의 `[]` 가 '아무것도 스캔하지 않았다' 가 아님을 보인다.

        이것이 없으면 스캔을 통째로 죽이는 변이에서 위 테스트가 함께 초록이 된다.
        """
        self._differ("claude.vela.v0.1", "# keep\n혼자 갈렸다\n")
        blocks, out = self._run("LINT-CO")
        self.assertTrue(blocks, f"활성 변형의 차이도 못 잡는다 — 스캔이 비었다:\n{out}")


class RealTreeCoverageTest(unittest.TestCase):
    """AC3 의 **"미분류 0건"** 을 실트리에서 직접 단언한다.

    fixture 테스트는 "이 모양이 잡히는가" 를 본다. 그것만으로는 **범위를 좁혀** 통과하는
    것을 막지 못한다 — 실제로 처음 판은 `.claude/`·`docs/adr/` 만 훑어서, 바깥의 진짜
    drift(`docs/poc/measurements/06-harness-e2e.md`)와 미가드 내용 오버레이(`.opencode/`
    렌더 산출물 등 9종)를 못 봤다 (리뷰 MUST-2).

    그래서 여기서는 **실트리의 git 추적 공유 파일 전부**가 A(축 ∅ — 어디서나 동일) /
    B(`_CONTENT_OVERLAY_AXES`) / C(`_CO_VARIANT_LOCAL`) 중 하나로 설명되는지 본다.
    설명되지 않는 파일이 곧 "53번째 파일" 이다.
    """

    def setUp(self):
        self.lint = _load_lint()
        if not (_ROOT / "src" / "harness_template").is_dir():
            self.skipTest("템플릿 트리가 없는 변형 사본 — 실트리 검사 대상 아님")

    def test_공유_파일이_전부_A_B_C_중_하나로_분류된다(self):
        files, _, unread, untracked, links = self.lint._co_collect()
        self.assertEqual(unread, [], "읽지 못한 파일이 있다 — 그만큼 분류에서 빠진다")
        self.assertEqual(links, [], "미러에 심볼릭 링크가 있다 — 사본이 늘 같아 보인다")
        self.assertEqual(untracked, [],
                         "git 추적 목록 없이 디스크를 훑었다 — 로컬 산출물이 섞인다")
        shared = {rel: m for rel, m in files.items() if len(m) >= 2}
        # 하한을 적지 않는다 — 옛 범위(110)도 통과하던 숫자였다. 범위 축소는 아래
        # "선언했는데 스캔에 없다" 와 검사기의 같은 BLOCK 이 잡는다 (재리뷰 SHOULD-7).
        self.assertEqual(sorted(set(self.lint._CONTENT_OVERLAY_AXES) - set(files)), [],
                         "선언한 파일이 스캔에 없다 — 범위가 좁혀졌다")

        declared = set(self.lint._CONTENT_OVERLAY_AXES)
        unexplained = []
        for rel, obs in shared.items():
            if len(set(obs.values())) == 1:
                continue                      # (A) 어디서나 동일
            if rel in declared:
                continue                      # (B) 축 선언됨
            unexplained.append(rel)           # (C) 는 `_co_collect` 가 이미 제외한다
        self.assertEqual(sorted(unexplained), [],
                         "내용이 갈렸는데 A·B·C 어디에도 없다 — AC3 의 '미분류 0건' 위반. "
                         "의도된 오버레이면 `_CONTENT_OVERLAY_AXES` 에, 변형 로컬이면 "
                         "`_CO_VARIANT_LOCAL` 에 **사유와 함께** 등재하라")

    def test_경로류_목록이_관측과_일치한다(self):
        """**아홉 번째 공회전 형태** — 표는 데이터가 됐는데 지키는 쪽은 손 목록이다.

        `_SCOPE_REQUIRED` 가 8개만 적혀 있을 때 `rules/`·`rubrics/`·`.opencode/*` 를
        제외로 지워도 56 테스트와 `lint --strict` 가 전부 통과했다 (실측 M2r·M3r·M8).
        데이터가 늘면 목록은 조용히 낡는다.

        그래서 **양방향**이다 — 새 경로류가 생기면 여기서 등재를 강제하고, 등재된
        경로류가 비면 검사기가 BLOCK 한다. (사라지는 방향은 검사기 몫이라 여기서
        단언하지 않는다 — 두 곳에 같은 로직을 두면 여섯 번째 형태가 된다.)
        """
        files, *_ = self.lint._co_collect()
        observed = {self.lint._scope_class(r) for r, m in files.items() if len(m) >= 2}
        self.assertEqual(sorted(observed - set(self.lint._SCOPE_REQUIRED)), [],
                         "관측되는 경로류가 `_SCOPE_REQUIRED` 에 없다 — 등재하라. "
                         "등재하지 않으면 그 경로류는 제외로 통째로 지워져도 조용하다")

    def test_제외가_사유와_가드_없이_늘지_않는다(self):
        """제외는 곧 *어떤 검사도 보지 않는 파일*을 만드는 일이다 (ADR-015 결정 2).

        구조는 `ScopeRuleTableTest` 가 보고, 여기서는 **실트리에서 실제로 쓰이는**
        규칙만 추려 사유·가드를 다시 본다 — 죽은 행은 아래 테스트가 따로 잡는다.
        """
        for rule in self.lint._SCOPE_RULES:
            with self.subTest(pattern=rule["pattern"]):
                self.assertGreaterEqual(len(rule["reason"]), 10)
                self.assertGreaterEqual(len(rule["guard"]), 5)

    def test_선언된_축이_전부_살아_있다(self):
        """죽은 선언은 "여기는 갈려도 된다" 는 **거짓 신호**를 남긴다."""
        files, *_ = self.lint._co_collect()
        dead = []
        for rel, axes in self.lint._CONTENT_OVERLAY_AXES.items():
            obs = files.get(rel)
            if not obs:
                dead.append(f"{rel}: 파일이 없다")
                continue
            members = {("claude.loope" if v == "MAIN" else v) for v in obs}
            for axis in axes:
                inside = members & set(self.lint._CO_AXES[axis])
                if not inside or inside == members:
                    dead.append(f"{rel}: 축 '{axis}'")
        self.assertEqual(dead, [], f"죽은 축 선언: {dead}")


class FreezeManifestTest(unittest.TestCase):
    """`LINT-FREEZE` 의 사유 검증 — 해시만으로는 사유 날조를 못 본다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        shutil.copy2(_LINT, self.root / ".claude" / "bin" / "lint.py")
        # 배치는 실트리를 따른다 (F042) — 손으로 적은 `claude/harness` 는 2026-10-23
        # 이후 실트리에 없는 세계였고, 그 세계에서 죽은 변이는 관측이 아니었다.
        self.target = (self.root / "src" / "harness_template").joinpath(
            *_placement("claude"), "harness", ".claude", "agents", "developer.md")
        self.target.parent.mkdir(parents=True)
        self.target.write_text("# developer\n## Simplicity First\n본문\n", encoding="utf-8")
        self._manifest("karpathy")

    def tearDown(self):
        self.tmp.cleanup()

    def _manifest(self, reason: str, sha: str | None = None):
        (self.root / ".claude" / "freeze-manifest.json").write_text(json.dumps({
            "files": {str(self.target.relative_to(self.root)): {
                "sha256": sha or hashlib.sha256(self.target.read_bytes()).hexdigest(),
                "reason": reason}}}, ensure_ascii=False), encoding="utf-8")

    def _blocks(self) -> list:
        res = subprocess.run(
            [sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
             "check", "--only", "LINT-FREEZE"],
            capture_output=True, text=True, cwd=str(self.root))
        return [ln for ln in res.stdout.splitlines() if "| BLOCK |" in ln]

    def test_기준선은_통과한다(self):
        self.assertEqual(self._blocks(), [])

    def test_허용되지_않은_사유는_거부된다(self):
        self._manifest("because-i-said-so")
        self.assertIn("사유가 허용값이 아니다", "\n".join(self._blocks()))

    def test_karpathy_사유인데_4원칙이_없으면_거부된다(self):
        """사유가 거짓인 경우 — 해시만 보면 통과한다.

        `must_contain` 앵커라 리워딩되면 **시끄럽게** 실패한다. `must_not_contain`
        이었다면 조용히 vacuous 가 됐을 것이다.
        """
        self.target.write_text("# developer\n아무 원칙도 없다\n", encoding="utf-8")
        self._manifest("karpathy")
        self.assertIn("4원칙 제목이 하나도 없다", "\n".join(self._blocks()))

    def test_동결_파일이_사라지면_BLOCK_이다(self):
        """매니페스트는 그대로인데 파일만 빠져나간 모양 — 해시 대조가 **할 일이 없어진다**.

        옮기기(`git mv`)로 재현한다. 파일이 없으면 해시 비교 자체가 성립하지 않으므로
        "바뀌었다" 판정이 이 경우를 덮어 주지 않는다 — 별도 판정이고, 그래서 별도
        테스트가 필요하다 (BLOCK→INFO 변이가 생존했다).
        """
        self.target.rename(self.root / "moved-away.md")
        self.assertFalse(self.target.exists(), "fixture 가 이동을 재현하지 못했다")
        blocks = self._blocks()
        self.assertTrue(blocks, "동결 파일이 사라졌는데 통과했다")
        self.assertIn("동결 파일이 사라졌다", "\n".join(blocks))

    def test_동결_트리에_심볼릭_링크가_있으면_BLOCK_이다(self):
        """링크는 해시 대조를 **우회**한다 — 가리키는 곳을 바꾸면 내용이 따라 바뀐다.

        `LINT-SSOT`·`LINT-CO` 와 정책을 통일한 판정이다 (같은 위험에 검사기마다 정책이
        다르면 약한 쪽으로 샌다). 메시지를 이름으로 못 박는 이유: 링크 판정을 지우면
        `is_file()` 이 링크를 따라가 "매니페스트에 없는 파일" 로 **다른** BLOCK 이 나므로,
        "BLOCK 이 있다" 만 보면 이 판정이 사라진 것을 구별하지 못한다.
        """
        (self.target.parent / "linked.md").symlink_to(self.target)
        blocks = self._blocks()
        self.assertIn("심볼릭 링크", "\n".join(blocks),
                      "동결 트리의 링크가 조용히 지나갔다 — 해시 대조를 우회한다")

    def test_매니페스트에_없는_동결_파일이_있으면_거부된다(self):
        """새로 들어온 파일은 동결 밖이라 아무 가드도 보지 않는다."""
        (self.target.parent / "slipped-in.md").write_text("몰래", encoding="utf-8")
        self.assertIn("매니페스트에 없는 파일", "\n".join(self._blocks()))

    def test_동결_밀반입은_중간_디렉토리_이름으로_숨을_수_없다(self):
        """같은 bare-name 구멍이 `LINT-SSOT`·`LINT-CO`·`LINT-FREEZE` 에 **각각** 났다.

        각자 손으로 적었기 때문이고, 그래서 하나의 표로 모았다. 실측: 전에는
        `agents/evil.md` 는 BLOCK 인데 그 아래 `state/`·`node_modules/`·
        `.pytest_cache/` 를 한 겹 끼우면 전부 **0 BLOCK** 이었다.
        """
        base = self.target.parent
        for mid in ("", "state/", "node_modules/", ".pytest_cache/"):
            with self.subTest(mid=mid or "(루트)"):
                d = base / mid if mid else base
                d.mkdir(parents=True, exist_ok=True)
                (d / "slipped.md").write_text("몰래", encoding="utf-8")
                try:
                    self.assertIn("매니페스트에 없는 파일", "\n".join(self._blocks()),
                                  f"'{mid}' 를 끼우니 밀반입이 숨었다")
                finally:
                    (d / "slipped.md").unlink()

    def test_보관소로_옮겨도_동결은_계속_강제된다(self):
        """**보관과 동결은 서로 끄지 않는다.**

        2026-10-23 에 baseline 을 `deprecated/` 로 옮기면서 이 검사기를 "동결 대상이
        활성 트리에 없다" 는 이유로 INFO 로 내렸다. **틀린 판단이었다** — 매니페스트
        53 경로의 해시가 접두만 바꾸면 53/53 그대로 맞았다. 공짜 가드를 버린 것이다.

        보관소가 면제받는 것은 **drift 검사**("뒤처졌는가")뿐이고, 동결은 반대 방향의
        사실("바뀌면 안 된다")이다. 아무도 손대지 않을 곳일수록 그 가드는 싸다.

        변이: `check_freeze` 에 "활성 트리에 없으면 INFO 로 조기 반환" 을 되돌리면
        이 테스트가 떨어진다.

        **F042 이후**: 전 판은 fixture 를 활성 위치에 짓고 테스트 안에서 `deprecated/`
        로 옮겼다. 지금은 `setUp` 이 처음부터 실배치(보관)로 짓는다 — 재현하려는 조건
        ("동결 트리가 활성 위치에 **없다**") 이 곧 실트리의 조건이기 때문이다. 옮기는
        동작을 테스트 본문에 두면 그 배치는 `test_fixture_grounding` 의 관측 밖이고
        (그 파일이 `setUp` 만 본다), 무엇보다 **실트리에 없는 출발점**을 다시 만든다.
        """
        ht = self.root / "src" / "harness_template"
        self.assertFalse((ht / "claude").exists(),
                         "fixture 가 동결 트리를 활성 위치에 지었다 — 실배치가 아니다")
        self.assertTrue(self.target.is_file(), "보관 배치에 동결 파일이 없다")
        self.assertEqual(self._blocks(), [], "보관소의 동결 파일을 검사하지 않았다")

        # 그리고 **그 자리에서 바뀌면 여전히 BLOCK 이어야** 한다 — 위 단언만으로는
        # "아무것도 안 보고 통과" 와 구별되지 않는다 (기준선이 깨끗한 것과 같은 모양).
        self.target.write_text("# developer\n## Simplicity First\n누가 손댔다\n",
                               encoding="utf-8")
        blocks = self._blocks()
        self.assertTrue(blocks, "보관소 안의 동결 파일이 바뀌었는데 통과했다")
        self.assertIn("동결 파일이 바뀌었다", "\n".join(blocks))

    def test_매니페스트가_비었으면_공회전하지_않는다(self):
        (self.root / ".claude" / "freeze-manifest.json").write_text(
            json.dumps({"files": {}}), encoding="utf-8")
        self.assertIn("공회전", "\n".join(self._blocks()))


class FreezeArchivedLayoutTest(unittest.TestCase):
    """보관 배치에서 **스캔**이 닿는가 (F021 QA 차단 1).

    `FreezeManifestTest.test_보관소로_옮겨도_동결은_계속_강제된다` 는 이동 후 **해시**가
    계속 맞는지만 본다. 그래서 2026-10-23 이후 **스캔 절반이 죽어 있는 것을 못 봤다** —
    "매니페스트에 없는 파일"·symlink 스캔의 루트가 `(_HT/"claude"/"harness",
    _HT/"openai"/"harness")` 리터럴 쌍이라, 트리가 `deprecated/` 로 가자 `is_dir()` 이
    False 가 되어 `continue` 로 조용히 빠졌다. 실측: 보관된 baseline 에 loop 오버레이
    파일과 symlink 를 넣어도 `lint --strict` 가 **exit 0**.

    그걸 지키던 테스트가 초록이었던 이유는 **fixture 를 옛 위치에 지었기** 때문이다.
    변이가 죽어도 fixture 가 실배치와 다르면 "관측됐다" 는 거짓이다 (rubric Q3).
    그래서 이 클래스는 처음부터 **보관 배치로** 짓는다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        shutil.copy2(_LINT, self.root / ".claude" / "bin" / "lint.py")
        self.base = (self.root / "src" / "harness_template" / "deprecated" /
                     "claude" / "harness" / ".claude" / "agents")
        self.base.mkdir(parents=True)
        self.target = self.base / "developer.md"
        self.target.write_text("# developer\n## Simplicity First\n본문\n", encoding="utf-8")
        self._write_manifest()

    def tearDown(self):
        self.tmp.cleanup()

    def _write_manifest(self, extra: dict | None = None):
        files = {str(self.target.relative_to(self.root)): {
            "sha256": hashlib.sha256(self.target.read_bytes()).hexdigest(),
            "reason": "karpathy"}}
        files.update(extra or {})
        (self.root / ".claude" / "freeze-manifest.json").write_text(
            json.dumps({"files": files}, ensure_ascii=False), encoding="utf-8")

    def _blocks(self) -> list:
        res = subprocess.run(
            [sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
             "check", "--only", "LINT-FREEZE"],
            capture_output=True, text=True, cwd=str(self.root))
        return [ln for ln in res.stdout.splitlines() if "| BLOCK |" in ln]

    def test_보관_배치의_기준선은_통과한다(self):
        """음성 대조 — 보관 배치 자체가 BLOCK 을 내지는 않는다."""
        self.assertEqual(self._blocks(), [])

    def test_보관된_동결_트리의_새_파일이_BLOCK_이다(self):
        """스캔 루트가 옛 리터럴이면 이 파일이 **보이지 않는다**."""
        (self.base / "evil.md").write_text("smuggled\n", encoding="utf-8")
        self.assertIn("매니페스트에 없는 파일", "\n".join(self._blocks()))

    def test_보관된_동결_트리의_symlink_가_BLOCK_이다(self):
        (self.base / "linked.md").symlink_to("developer.md")
        self.assertIn("심볼릭 링크", "\n".join(self._blocks()))

    def test_루트를_하나도_도출하지_못하면_BLOCK_이다(self):
        """스캔이 **통째로 비는** 경우 — 조용히 0 BLOCK 이 되면 안 된다.

        루트는 경로에서 `harness` 세그먼트를 찾아 도출한다. 매니페스트가 비지 않았는데
        그 세그먼트를 가진 경로가 하나도 없으면 `roots` 가 공집합이 되고, 그러면
        "매니페스트에 없는 파일" 가드가 **아무것도 보지 않는다**. 해시 검사는 그대로
        통과하므로 겉보기 PASS 가 된다 — 이 사건의 원형(해시는 맞고 스캔은 죽음)이
        도출로 바꾼 뒤에도 같은 모양으로 재현될 수 있는 자리다.

        이 테스트가 없던 동안 `mutation_guard --base <리뷰 base>` 가 생존 1 · exit 1 이었다
        (F021 4차 에스컬레이션 진단). fail-open 을 닫으려고 넣은 fail-closed 판정 자신이
        무관측이었다.
        """
        target = self.root / "frozen.md"
        target.write_text("# frozen\n", encoding="utf-8")
        (self.root / ".claude" / "freeze-manifest.json").write_text(json.dumps({
            "files": {"frozen.md": {
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "reason": "phase0"}}}, ensure_ascii=False), encoding="utf-8")
        out = "\n".join(self._blocks())
        self.assertIn("동결 트리 루트를 도출하지 못했다", out,
                      f"스캔 루트가 공집합인데 조용하다 — 가드가 0 이 된다:\n{out}")

    def test_매니페스트가_가리키는_트리가_없으면_건너뛰지_않고_BLOCK_이다(self):
        """못 읽은 것을 '깨끗하다' 로 읽지 않는다 (rubric M3).

        전 판의 `if not base.is_dir(): continue` 한 줄이 가드를 통째로 끈 지점이다.
        """
        self._write_manifest({
            "src/harness_template/deprecated/ghost/harness/.claude/agents/x.md":
                {"sha256": "0" * 64, "reason": "phase0"}})
        out = "\n".join(self._blocks())
        self.assertIn("동결 트리가 디렉토리가 아니다", out,
                      f"매니페스트가 없는 트리를 가리키는데 조용하다:\n{out}")


class ScopeRuleTableTest(unittest.TestCase):
    """제외 **규칙 표**를 순회한다 — F021 AC6 의 본체.

    세 라운드 연속 같은 모양의 결함이 난 원인은 테스트를 덜 써서가 아니라, **규칙이
    흩어진 상수·조건문으로만 존재해서** 테스트가 언제나 "직전에 고친 그 규칙 하나" 만
    겨냥할 수 있었던 것이다. 그래서 다음 규칙이 추가되면 또 구멍이 났다
    (mC·mD·mH·mT2 가 전부 그 모양).

    여기서는 **규칙이 자기 증인을 들고** 있고 테스트가 표를 순회한다 — 행을 추가하면
    테스트가 **자동으로 따라온다**. 그것이 "제외 규칙이 하나 늘 때 테스트가 따라오는가"
    라는 판단 기준에 대한 답이다.
    """

    def setUp(self):
        self.lint = _load_lint()

    def test_모든_제외규칙이_증인과_가드를_갖는다(self):
        """증인 없는 행은 그 자체로 결함이다 — 아무것도 고정하지 않으면서 범위만 줄인다."""
        for rule in self.lint._SCOPE_RULES:
            with self.subTest(pattern=rule.get("pattern")):
                for field in ("kind", "pattern", "scope", "reason", "guard",
                              "inside", "outside"):
                    self.assertIn(field, rule, f"필수 필드 누락: {field}")
                self.assertIn(rule["kind"], ("exact", "prefix", "anydir", "suffix"))
                self.assertTrue(rule["scope"] <= {"ssot", "co", "freeze"},
                                f"알 수 없는 scope: {rule['scope']}")
                self.assertTrue(rule["scope"], "scope 가 비었다 — 아무 데도 적용되지 않는다")
                self.assertGreaterEqual(len(rule["reason"]), 10, "사유가 너무 짧다")
                self.assertGreaterEqual(len(rule["guard"]), 5, "가드 서술이 없다")
                self.assertTrue(rule["inside"], "inside 증인이 없다")
                self.assertTrue(rule["outside"], "outside 증인이 없다")

    def test_증인이_의도한_행에_걸린다(self):
        """**부울이 아니라 매칭된 행의 정체**를 단언한다.

        부울만 보면 다른 행에 흡수된 **죽은 행**이 조용히 통과한다.
        """
        for rule in self.lint._SCOPE_RULES:
            for scope in sorted(rule["scope"]):
                for path in rule["inside"]:
                    with self.subTest(scope=scope, rule=rule["pattern"], inside=path):
                        hit = self.lint._scope_match(path, scope)
                        self.assertIsNotNone(hit, "이 행이 제외해야 하는데 안 한다")
                        self.assertEqual(hit["pattern"], rule["pattern"],
                                         f"다른 행({hit['pattern']})이 흡수했다 — "
                                         "이 행은 죽은 행이다")
                for path in rule["outside"]:
                    with self.subTest(scope=scope, rule=rule["pattern"], outside=path):
                        hit = self.lint._scope_match(path, scope)
                        self.assertIsNone(
                            hit, f"이웃 경로가 제외됐다 — 통로가 한 칸 넓다 "
                                 f"(걸린 행: {hit['pattern'] if hit else None})")

    def test_anydir_는_캐시와_VCS_에만_쓴다(self):
        """내용 디렉토리를 `anydir` 로 두면 전혀 다른 경로가 함께 사라진다.

        `docs/design/` 이 `design` 이라는 이름 하나로 통째로 빠진 것이 그 사고였고,
        같은 결함이 `LINT-SSOT`·`LINT-CO`·`LINT-FREEZE` 에 **각각** 났다.
        """
        allowed = {"__pycache__", ".git", "node_modules", ".pytest_cache",
                   ".venv", ".mypy_cache"}
        for rule in self.lint._SCOPE_RULES:
            if rule["kind"] == "anydir":
                self.assertIn(rule["pattern"], allowed,
                              f"'{rule['pattern']}' 는 캐시·VCS 가 아니다 — "
                              "루트 상대 `prefix` 로 쓰라")

    def test_필수_경로류가_제외와_겹치지_않는다(self):
        """양의 목록과 음의 목록이 모순이면 둘 중 하나는 거짓이다."""
        for prefix in self.lint._SCOPE_REQUIRED:
            with self.subTest(prefix=prefix):
                hit = self.lint._scope_match(prefix + "sample.md", "co")
                self.assertIsNone(hit, f"필수 경로류가 제외된다 (행: "
                                       f"{hit['pattern'] if hit else None})")


class ScopeWiringTest(unittest.TestCase):
    """**여덟 번째 공회전 형태** — 표가 자기 소비자를 *선언만* 하고 검증하지 않는다.

    `scope` 열은 "이 행을 누가 읽는가" 의 **주장**이다. 증인 테스트는 그 주장을
    `_scope_match` 라는 뷰에 대해서만 확인한다. **뷰를 아무도 안 부르면 증인은 전부
    참이면서 아무것도 지키지 않는다.**

    실측으로 그렇게 됐다: `scope={"ssot"}` 행 4개를 두었는데 `_ssot_excluded` 는
    여전히 옛 상수를 읽고 있었고, `_scope_match(…, "ssot")` 호출은 **0곳**이었다.
    표는 `.claude/state/*/README.md` 를 ssot 의 `outside` 증인(=제외하면 안 됨)으로
    들고 있었는데 실제 함수는 True 를 냈다 — 증인이 **아무도 호출하지 않는 뷰**에
    대해 증언한 것이다. 그래서 3차에서 잡은 mH 가 방향만 바꿔(CO→SSOT) 생존했다.

    닫는 방법은 "scope 값 ↔ 실제 호출" 을 **scope 이름으로** 확인하는 것이고,
    그러면 행 추가뿐 아니라 **scope 추가**에도 배선이 강제된다.
    """

    def setUp(self):
        self.lint = _load_lint()
        self.src = _LINT.read_text(encoding="utf-8")

    def _scope_match_args(self) -> set:
        """소스에서 `_scope_match(…, "<scope>")` 의 두 번째 인자 리터럴을 모은다."""
        found = set()
        for node in ast.walk(ast.parse(self.src)):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
            if name != "_scope_match" or len(node.args) < 2:
                continue
            arg = node.args[1]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                found.add(arg.value)
        return found

    def test_선언된_scope_는_전부_실제로_호출된다(self):
        """선언만 하고 배선하지 않으면 그 행들은 **아무것도 지키지 않는다**."""
        declared = {sc for r in self.lint._SCOPE_RULES for sc in r["scope"]}
        called = self._scope_match_args()
        self.assertEqual(sorted(declared - called), [],
                         "이 scope 를 선언한 행이 있는데 `_scope_match` 를 그 scope 로 "
                         "부르는 코드가 없다 — 증인이 아무도 안 쓰는 뷰에 증언한다")

    def test_scope_인자는_전부_리터럴이다(self):
        """`_scope_match_args` 는 **리터럴만** 센다 — 그 한계를 명시한다.

        변수나 f-string 으로 부르면 선언 집합이 안 덮여 위 테스트가 실패하므로
        보수적(안전한) 방향이지만, 한계를 적어 두지 않으면 다음 사람이 "왜 안 잡히지"
        를 묻게 된다. 리터럴이 아닌 호출이 생기면 **여기서** 먼저 알린다.
        """
        bad = []
        for node in ast.walk(ast.parse(self.src)):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
            if name != "_scope_match" or len(node.args) < 2:
                continue
            if not (isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)):
                bad.append(node.lineno)
        self.assertEqual(bad, [],
                         "scope 인자가 리터럴이 아니다 — 배선 검증이 그 호출을 못 본다. "
                         f"리터럴로 쓰거나 검증기를 확장하라: 줄 {bad}")

    def test_호출되는_scope_는_전부_표에_선언돼_있다(self):
        """반대 방향 — 오타난 scope 로 부르면 **항상 None** 이라 조용히 통과한다."""
        declared = {sc for r in self.lint._SCOPE_RULES for sc in r["scope"]}
        self.assertEqual(sorted(self._scope_match_args() - declared), [],
                         "표에 없는 scope 로 부른다 — 그 호출은 영원히 아무것도 제외하지 "
                         "않는다(오타의 전형적 증상)")

    def test_제외_판정이_표_밖의_조건을_쓰지_않는다(self):
        """표가 **통로를 전부 열거**한다는 주장을 소스에서 확인한다.

        `src/` 접두는 주석만 달고 표 밖에 있었다 — `("src/", "docs/design/")` 로 한 칸
        넓혀도 아무 테스트도 죽지 않았다 (4차 MUST-1b).
        """
        # 수집기 이름을 **박지 않는다** — 세 번째 수집기(F038 존재 축)가 생기면
        # 손 목록은 조용히 낡는다. 아홉 번째 공회전 형태의 전형이라, 수집기를
        # "`_co_tracked` 를 부르는 함수" 로 **도출**한다 (둘 다 그걸 부른다).
        tree = ast.parse(self.src)
        collectors = {
            fn.name for fn in ast.walk(tree)
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any(getattr(c.func, "id", getattr(c.func, "attr", None)) == "_co_tracked"
                    for c in ast.walk(fn) if isinstance(c, ast.Call))
        }
        self.assertGreaterEqual(len(collectors), 2,
                                f"수집기를 못 찾았다 — 도출이 공회전한다: {collectors}")
        offenders = []
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if fn.name not in collectors:
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                attr = getattr(node.func, "attr", None)
                if attr == "startswith" and node.args:
                    seg = ast.get_source_segment(self.src, node) or ""
                    offenders.append(f"{fn.name}: {seg[:60]}")
        self.assertEqual(offenders, [],
                         "수집기가 표를 거치지 않고 직접 경로 접두를 검사한다 — "
                         f"`_SCOPE_RULES` 에 행으로 올려라: {offenders}")


class ScopeWitnessFixtureTest(unittest.TestCase):
    """증인 경로를 **실제 검사기**에 태운다 — 데이터 순회만으로는 동작을 못 본다."""

    #: 두 변형이면 분할 비교가 성립한다 — **활성** 둘이어야 한다 (F042).
    #: 전 판은 `claude.gstack` 를 썼는데 그것은 2026-10-23 부터 `deprecated/` 에 살고,
    #: 보관된 변형은 한 단 깊어 `_co_collect` 의 한 단 순회가 **닿지 않는다**. 활성
    #: 위치에 지어 놓고 "검사기에 태웠다" 고 적고 있었던 셈이다.
    _V = ("claude.loope", "claude.vela.v0.1")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        shutil.copy2(_LINT, self.root / ".claude" / "bin" / "lint.py")
        self.lint = _load_lint()
        self.ht = self.root / "src" / "harness_template"
        for v in self._V:
            (self.ht / v / "harness").mkdir(parents=True)
        # 양의 목록을 만족시킨다 — 안 그러면 모든 케이스가 그 BLOCK 에 묻힌다
        for prefix in self.lint._SCOPE_REQUIRED:
            self._put_all(f"{prefix}keep.md", "same\n", "same\n")

    def tearDown(self):
        self.tmp.cleanup()

    def _put_all(self, rel: str, a: str, b: str):
        for v, body in zip(self._V, (a, b)):
            q = self.ht / v / "harness" / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(body, encoding="utf-8")

    def _blocks(self) -> str:
        res = subprocess.run(
            [sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
             "check", "--only", "LINT-CO"],
            capture_output=True, text=True, cwd=str(self.root))
        return "\n".join(l for l in res.stdout.splitlines() if "| BLOCK |" in l)

    @staticmethod
    def _targets(out: str) -> set:
        """BLOCK 행의 **항목 열**만 뽑는다.

        부분문자열로 보면 `README.md` 증인이 `.claude/state/orch/README.md` 의 BLOCK 에
        걸린다 — 실제로 그렇게 거짓 실패가 났다. 증인 판정은 정확 일치여야 한다.
        """
        out_set = set()
        for line in out.splitlines():
            parts = [c.strip() for c in line.split("|")]
            if len(parts) > 4 and parts[2] == "BLOCK":
                out_set.add(parts[3])
        return out_set

    def test_증인_경계가_실제_검사에서_지켜진다(self):
        """`inside` 는 제외되고 `outside` 는 **갈리면 BLOCK** 이어야 한다.

        규칙마다 돌린다 — 행을 추가하면 이 테스트가 자동으로 그 행을 태운다.
        """
        for rule in self.lint._SCOPE_RULES:
            if "co" not in rule["scope"]:
                continue
            if rule["pattern"] == ".git":
                continue        # fixture 에 가짜 .git 을 만들면 git 경계가 흔들린다
            for path in rule["inside"]:
                with self.subTest(rule=rule["pattern"], inside=path):
                    self._put_all(path, "A\n", "B\n")
                    self.assertNotIn(path, self._targets(self._blocks()),
                                     "제외되어야 할 경로가 BLOCK 됐다")
            for path in rule["outside"]:
                with self.subTest(rule=rule["pattern"], outside=path):
                    self._put_all(path, "A\n", "B\n")
                    self.assertIn(path, self._targets(self._blocks()),
                                  "제외하면 안 되는 이웃인데 BLOCK 이 안 났다 — "
                                  "통로가 한 칸 넓다")

    def test_범위_필수_경로류가_전부_살아_있다(self):
        """제외가 넓어져 경로류가 통째로 비면 `lint --strict` 가 막아야 한다.

        실측(mH): 파생으로 `hooks/` 가 빠졌을 때 37 테스트와 `lint --strict` 가
        **전부 통과**했다. 테스트만으로는 못 막는다.
        """
        out = self._blocks()
        for prefix in self.lint._SCOPE_REQUIRED:
            self.assertNotIn(f"| {prefix} |", out, f"{prefix} 가 비었다")
        # 경로류 하나를 지우면(=파일을 다른 데로 옮기면) BLOCK 이 나야 한다
        victim = ".claude/hooks/"
        for v in self._V:
            (self.ht / v / "harness" / victim / "keep.md").unlink()
        self.assertIn(victim, self._blocks(),
                      "경로류가 비었는데 BLOCK 이 안 났다")

    def _patch_axes(self, body: str):
        """fixture 의 `lint.py` 선언을 갈아끼운다 — 메커니즘 검증이다."""
        import re
        q = self.root / ".claude" / "bin" / "lint.py"
        src = q.read_text(encoding="utf-8")
        patched, n = re.subn(r"^_CONTENT_OVERLAY_AXES = \{.*?\n\}\n", body, src,
                             count=1, flags=re.S | re.M)
        self.assertEqual(n, 1, "선언 블록을 못 찾았다")
        q.write_text(patched, encoding="utf-8")

    def test_선언했는데_스캔에_없으면_BLOCK_이다(self):
        """범위가 좁아지면 `lint --strict` **단독**으로 막혀야 한다.

        전에는 테스트에서만 잡히고 게이트는 열려 있었다 (재리뷰 SHOULD-5).
        """
        self._patch_axes('_CONTENT_OVERLAY_AXES = {\n'
                         '    ".claude/commands/nowhere.md": {"loop"},\n'
                         '}\n')
        out = self._blocks()
        self.assertIn("nowhere.md", out, "선언한 파일이 없는데 통과했다")
        self.assertIn("스캔에 없다", out)

    def test_사본이_하나뿐인_파일은_내용_오버레이가_아니다(self):
        """보유 1 은 `shared`(≥2)·`missing`(0) 어디에도 없어 **둘 다에서 빠졌다**.

        그래서 테스트는 빨간데 `lint --strict` 는 exit 0 이었다 — 여섯 번째 공회전
        형태의 역상(검사기가 테스트보다 덜 안다). 내용 오버레이는 사본이 둘 이상일
        때만 성립하는 개념이므로 **정의상** BLOCK 이다.
        """
        only = self.ht / self._V[0] / "harness" / ".claude" / "commands" / "solo.md"
        only.parent.mkdir(parents=True, exist_ok=True)
        only.write_text("only here\n", encoding="utf-8")
        self._patch_axes('_CONTENT_OVERLAY_AXES = {\n'
                         '    ".claude/commands/solo.md": {"loop"},\n'
                         '}\n')
        out = self._blocks()
        self.assertIn("solo.md", out, "단일 보유 선언이 통과했다")
        self.assertIn("사본이 하나뿐", out)

    def test_symlink_은_스캔에서_조용히_빠지지_않는다(self):
        """실측 mS3: 변형 사본을 main 으로 링크하면 부분 미러가 BLOCK 1 → **0** 이었다."""
        self._put_all(".claude/commands/x.md", "A\n", "B\n")
        self.assertIn("x.md", self._blocks(), "전제가 깨졌다")
        tgt = self.ht / self._V[1] / "harness" / ".claude" / "commands" / "x.md"
        tgt.unlink()
        tgt.symlink_to(self.ht / self._V[0] / "harness" / ".claude" / "commands" / "x.md")
        out = self._blocks()
        self.assertIn("symlink", out,
                      "링크가 조용히 빠졌다 — 사본이 늘 같아 보여 부분 미러가 사라진다")


class SsotWitnessFixtureTest(unittest.TestCase):
    """`scope={"ssot"}` 행을 **실제 `check_ssot` 에** 태운다.

    4차 리뷰: co 행만 fixture 가 태우고 ssot 전용 행은 어느 실제 검사기도 지나지
    않았다. 증인이 `_scope_match` 라는 뷰에 대해서만 참이면, 그 뷰를 아무도 안 부를 때
    **전부 참이면서 아무것도 지키지 않는다** (여덟 번째 공회전 형태).
    `ScopeWiringTest` 가 "불리는가" 를 정적으로 보고, 여기서는 "불러서 맞는가" 를 본다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        shutil.copy2(_LINT, self.root / ".claude" / "bin" / "lint.py")
        self.lint = _load_lint()
        self.loope = (self.root / "src" / "harness_template" / "claude.loope"
                      / "harness" / ".claude")
        self.loope.mkdir(parents=True)
        (self.loope / "bin").mkdir(parents=True, exist_ok=True)
        shutil.copy2(_LINT, self.loope / "bin" / "lint.py")
        self.lhar = self.loope.parent        # …/claude.loope/harness
        for base in (self.root, self.lhar):
            (base / "CLAUDE.md").write_text("# h\n\n## 공통\n같다\n", encoding="utf-8")
        for base in (self.root / "docs" / "adr", self.lhar / "docs" / "adr"):
            base.mkdir(parents=True, exist_ok=True)
            (base / "ADR-001-x.md").write_text("# x\n", encoding="utf-8")
        # 양의 목록이 지키는 경로류를 fixture 가 실제로 갖게 한다 — 없으면 "제외가
        # 통째로 떨궜다" 를 **테스트에서** 재현할 수 없고 실트리 lint 에만 의존한다.
        for cls in ("rules", "rubrics", "agents"):
            self._put_pair(f"{cls}/keep.md", "same\n", "same\n")

    def tearDown(self):
        self.tmp.cleanup()

    #: fixture 자신이 돌리는 바이너리 — 증인으로 덮으면 검사기가 빈 파일이 되어
    #: **출력이 통째로 사라진다**. 실제로 그렇게 13건이 "BLOCK 이 안 났다" 로 보였다.
    _SELF = "bin/lint.py"

    def _put_pair(self, rel_under_claude: str, a: str, b: str):
        self.assertNotEqual(rel_under_claude, self._SELF, "fixture 자신을 덮었다")
        for base, body in ((self.root / ".claude", a), (self.loope, b)):
            q = base / rel_under_claude
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(body, encoding="utf-8")

    def _blocks(self) -> str:
        res = subprocess.run(
            [sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
             "check", "--only", "LINT-SSOT"],
            capture_output=True, text=True, cwd=str(self.root))
        return "\n".join(l for l in res.stdout.splitlines() if "| BLOCK |" in l)

    def test_기준선이_깨끗하다(self):
        self.assertEqual(self._blocks(), "", "fixture 기준선이 더럽다")

    def test_git_추적_밖_파일은_SSOT_비교에서도_빠진다(self):
        """CO 와 **같은 경계**다 — 안 그러면 한쪽을 고칠 때 다른 쪽이 터진다.

        실측: `_ssot_excluded` 를 표에 배선하는 순간 gitignored 31건(`*.lock`·
        `sessions.db`·`backup-last.json` …)이 "main 에만 존재" 로 쏟아졌다. 그런데
        이 경계를 **테스트가 한 번도 태우지 않았다** — SSOT fixture 가 전부 비-git
        디렉토리라 `tracked=None` 경로만 돌았다 (5차 MUST-2b).
        """
        import subprocess as sp
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
               "PATH": os.environ["PATH"]}
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "commit.gpgsign=false", "commit", "-qm", "t"]):
            r = sp.run(cmd, cwd=str(self.root), capture_output=True, env=env)
            if r.returncode != 0:
                self.skipTest(f"git 사용 불가: {r.stderr[:120]}")
        self.assertEqual(self._blocks(), "", "git 리포 기준선이 더럽다")
        # 커밋 **뒤에** main 에만 둔 미추적 파일 → 비교 대상이 아니다
        (self.root / ".claude" / "state").mkdir(parents=True, exist_ok=True)
        (self.root / ".claude" / "state" / "runtime.lock").write_text("x", encoding="utf-8")
        self.assertEqual(self._blocks(), "",
                         "git 추적 밖 파일이 'main 에만 존재' 로 잡혔다")
        # 같은 파일을 **추적시키면** 잡혀야 한다
        r = sp.run(["git", "add", "-f", ".claude/state/runtime.lock"],
                   cwd=str(self.root), capture_output=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr[:200])
        self.assertIn("runtime.lock", self._blocks(),
                      "추적되는데도 비교에서 빠졌다 — 경계가 너무 넓다")

    def test_ssot_제외가_경로류를_통째로_떨구면_BLOCK_이다(self):
        """양의 목록이 **SSOT 에도** 있어야 한다.

        전엔 `check_content_overlay` 에서만 썼고, 그래서 ssot 제외를 한 칸 넓혀
        `rules/`·`rubrics/` 를 통째로 지워도 56 테스트와 `lint --strict` 가 전부
        통과했다 (실측 M2r·M3rb). `rules/` 에는 F021 1차 리뷰가 drift 로 지목했던
        `coding-standards.md` 가 있다.
        """
        lintpy = self.root / ".claude" / "bin" / "lint.py"
        src = lintpy.read_text(encoding="utf-8")
        old = '    return _scope_match(full, "ssot") is not None'
        self.assertEqual(src.count(old), 1, "배선 지점을 못 찾았다")
        lintpy.write_text(
            src.replace(old, old + ' or full.startswith(".claude/rules/")', 1),
            encoding="utf-8")
        out = self._blocks()
        self.assertIn(".claude/rules/", out,
                      "ssot 제외가 경로류를 통째로 떨궜는데 조용하다")
        self.assertIn("통째로 떨궜다", out)

    def test_표를_거치지_않는_우회도_양의_목록이_잡는다(self):
        """**가드가 감시 대상의 자기 신고에 의존하면 안 된다** (열 번째 공회전 형태).

        위 테스트는 제외를 **표에 배선해서** 넓힌다 — 그러면 `_SSOT_DROPPED` 장부에
        기록이 남아 장부 기반 판정도 잡았다. 그러나 표를 **건너뛰고** 직접 `continue`
        하면 장부는 비고, 판정은 "떨군 게 없으니 결함도 없다" 로 조용히 통과했다
        (6차 MUST-1 / 61 테스트·lint 전부 침묵).

        그래서 판정의 비교항을 장부가 아니라 **git 모집단**으로 바꿨다. git 추적 목록은
        검사기가 못 건드리는 독립 사실이라 이 통로가 막힌다.

        변이: 모집단을 다시 `_SSOT_DROPPED` 로 돌리면 이 테스트가 떨어진다.
        """
        import subprocess as sp
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
               "PATH": os.environ["PATH"]}
        self._put_pair("rules/coding-standards.md", "같다\n", "같다\n")
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "commit.gpgsign=false", "commit", "-qm", "t"]):
            r = sp.run(cmd, cwd=str(self.root), capture_output=True, env=env)
            if r.returncode != 0:
                self.skipTest(f"git 사용 불가: {r.stderr[:120]}")
        self.assertEqual(self._blocks(), "", "git 리포 기준선이 더럽다")

        lintpy = self.root / ".claude" / "bin" / "lint.py"
        src = lintpy.read_text(encoding="utf-8")
        anchor = "        if _ssot_excluded(rel, scoped):"
        self.assertEqual(src.count(anchor), 1, "우회를 꽂을 지점을 못 찾았다")
        lintpy.write_text(src.replace(
            anchor,
            '        if scoped and rel.startswith("rules/"):\n'
            '            continue\n' + anchor, 1), encoding="utf-8")
        out = self._blocks()
        self.assertIn(".claude/rules/", out,
                      "표를 거치지 않는 우회가 경로류를 통째로 비웠는데 조용하다 — "
                      "판정이 다시 자기 신고에 의존한다")
        self.assertIn("통째로 떨궜다", out)

    def test_label_과_같은_경로류도_양의_목록에_든다(self):
        """`docs/adr` 쌍은 `prefix == label` 이라 목록 **전체**가 skip 됐었다.

        그 한 조각 때문에 ADR 23건을 통째로 제외해도 "0 파일 OK" PASS 가 났다
        (6차 MUST-1 의 두 번째 구멍). 장부 의존과 **겹쳐서** 이중으로 죽어 있었다.

        변이: `if not prefix.startswith(label)` 에 `or prefix == label` 을 되돌리면
        이 테스트가 떨어진다.
        """
        import subprocess as sp
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
               "PATH": os.environ["PATH"]}
        for side in (self.root, self.lhar):   # main 루트 ↔ …/claude.loope/harness
            p = side / "docs" / "adr" / "ADR-001-x.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("# ADR-001\n같다\n", encoding="utf-8")
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "commit.gpgsign=false", "commit", "-qm", "t"]):
            r = sp.run(cmd, cwd=str(self.root), capture_output=True, env=env)
            if r.returncode != 0:
                self.skipTest(f"git 사용 불가: {r.stderr[:120]}")
        self.assertEqual(self._blocks(), "", "git 리포 기준선이 더럽다")

        lintpy = self.root / ".claude" / "bin" / "lint.py"
        src = lintpy.read_text(encoding="utf-8")
        old = "    out = {}\n    if not root.exists():\n        return out"
        self.assertEqual(src.count(old), 1, "수집기를 못 찾았다")
        lintpy.write_text(src.replace(
            old, "    out = {}\n    if not root.exists() or not scoped:\n        return out",
            1), encoding="utf-8")
        out = self._blocks()
        self.assertIn("docs/adr/", out,
                      "docs/adr 를 통째로 떨궜는데 조용하다 — "
                      "`prefix == label` 경로류가 양의 목록 밖이다")

    def test_SSOT_에_symlink_가_있으면_BLOCK_이다(self):
        """양쪽에 **같은** 링크를 둬도 BLOCK 이어야 한다.

        sentinel digest 로만 두면 양쪽 값이 같아 drift 가 0 BLOCK 으로 사라진다
        (실측). 메시지는 "미러에 심볼릭 링크 금지" 인데 동작은 "비대칭이면 금지"
        였던 적이 있다 — CO·FREEZE 와 정책을 통일한 것이 이 판정이다.

        6차 MUST-3 이 "테스트 0건" 으로 지목한 둘 중 하나다. 손으로 찾은 것을
        `tests/mutation_guard.py` 가 변경 귀속 범위에서 **자동으로** 다시 찾았다.
        """
        for base in (self.root / ".claude", self.loope):
            (base / "linked.md").symlink_to(base / "keep-target.md")
            (base / "keep-target.md").write_text("같다\n", encoding="utf-8")
        out = self._blocks()
        self.assertIn("symlink", out,
                      "양쪽에 같은 링크를 뒀더니 조용하다 — 값 비교로 퇴화했다")
        self.assertIn("심볼릭 링크를 두지 않는다", out)

    def test_git_없이_디스크를_훑으면_조용하지_않다(self):
        """강등을 **말한다**. CO 는 CONCERN 을 내는데 SSOT 만 침묵하면 같은 위험에
        정책이 둘이 된다 (5차 SHOULD-1). 이 fixture 는 git 리포가 아니므로 늘 강등이다.

        6차 MUST-3 이 지목한 둘 중 나머지.
        """
        res = subprocess.run(
            [sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
             "check", "--only", "LINT-SSOT"],
            capture_output=True, text=True, cwd=str(self.root))
        row = next((l for l in res.stdout.splitlines() if "git 추적 목록 없음" in l), "")
        self.assertTrue(row,
                        "git 없이 디스크를 훑으면서 아무 말도 하지 않았다 — 조용한 강등이다")
        # **라벨까지 본다.** 메시지만 단언하면 `CONCERN`→`INFO` 강등이 통과한다 —
        # 실제로 `tests/mutation_guard.py` 가 그 변이의 생존을 잡아냈다. INFO 는
        # 보고서에서 눈에 띄지 않으므로 "말했다" 고 하기 어렵다.
        self.assertIn("| CONCERN |", row,
                      f"강등이 INFO 로 내려가 묻혔다: {row.strip()[:120]}")

    def test_ssot_증인_경계가_실제_검사에서_지켜진다(self):
        """`inside` 는 drift 해도 조용하고, `outside` 는 drift 하면 BLOCK 이다."""
        checked = 0
        for rule in self.lint._SCOPE_RULES:
            if "ssot" not in rule["scope"]:
                continue
            for path in rule["inside"]:
                if not path.startswith(".claude/"):
                    continue        # `check_ssot` 의 `.claude/` 쌍이 보는 범위만
                rel = path[len(".claude/"):]
                if rel == self._SELF:
                    continue        # fixture 가 돌리는 바이너리 — 위 주석 참조
                with self.subTest(rule=rule["pattern"], inside=path):
                    self._put_pair(rel, "A\n", "B\n")
                    self.assertNotIn(path, ScopeWitnessFixtureTest._targets(self._blocks()),
                                     "제외되어야 할 경로가 BLOCK 됐다")
                    checked += 1
            for path in rule["outside"]:
                if not path.startswith(".claude/"):
                    continue
                rel = path[len(".claude/"):]
                if rel == self._SELF:
                    continue        # fixture 가 돌리는 바이너리 — 위 주석 참조
                with self.subTest(rule=rule["pattern"], outside=path):
                    self._put_pair(rel, "A\n", "B\n")
                    self.assertIn(path, ScopeWitnessFixtureTest._targets(self._blocks()),
                                  "제외하면 안 되는 이웃인데 BLOCK 이 안 났다 — "
                                  "ssot 통로가 한 칸 넓다")
                    checked += 1
        self.assertGreater(checked, 0, "ssot 증인을 하나도 안 태웠다 — 공회전이다")


class GateFailureTest(unittest.TestCase):
    """**검사기가 죽으면 어떻게 되는가** — 다섯 번째 공회전 형태 (재리뷰 MUST-3).

    runner 는 예외를 INFO 로 강등했고 `--strict` 는 INFO 를 세지 않았다. 그래서 검사기를
    죽이는 입력 하나가 게이트를 통째로 여는 통로였다. 동작은 고쳤는데 **테스트가 0건**
    이어서 그 수정 자체가 회귀에 무방비였다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        self.lint = self.root / ".claude" / "bin" / "lint.py"
        shutil.copy2(_LINT, self.lint)

    def tearDown(self):
        self.tmp.cleanup()

    def _inject_raise(self, func: str):
        src = self.lint.read_text(encoding="utf-8")
        marker = f"def {func}() -> list:\n"
        self.assertEqual(src.count(marker), 1, f"{func} 를 못 찾았다")
        self.lint.write_text(
            src.replace(marker, marker + '    raise RuntimeError("죽었다")\n', 1),
            encoding="utf-8")

    def _run(self, checker: str) -> tuple:
        res = subprocess.run([sys.executable, str(self.lint), "check",
                              "--only", checker, "--strict"],
                             capture_output=True, text=True, cwd=str(self.root))
        return res.returncode, res.stdout

    #: 게이트여야 하는 검사기 — **여기 적는 것이 계약이다.** 코드의 `_GATE_CHECKERS`
    #: 와 양방향으로 대조하므로, 한쪽만 고치면 이 이름으로 실패한다.
    _EXPECTED_GATES = {"LINT-SSOT", "LINT-MR", "LINT-CO", "LINT-FREEZE",
                       "LINT-ATL", "LINT-DOC"}

    def test_게이트_집합이_계약과_같다(self):
        """집합이 **조용히** 줄면 그 검사기는 죽어도 통과한다.

        전엔 아래 테스트가 검사기 **이름 둘을 박아** 두었고, 그래서 `LINT-DOC` 을
        집합에서 빼도 56건이 전부 통과했다(실측 M7b). "`GateFailureTest` 가 집합을
        순회하므로 자동으로 따라온다" 고 적은 것은 **거짓이었다** — 아홉 번째 공회전
        형태(표는 데이터가 됐는데 지키는 쪽은 손으로 적은 이름 목록)의 실례다.
        """
        self.assertEqual(set(_load_lint()._GATE_CHECKERS), self._EXPECTED_GATES)

    def test_게이트_검사기는_전부_죽으면_strict_가_막는다(self):
        """**집합을 순회**한다 — 게이트가 하나 늘면 이 테스트가 자동으로 따라온다."""
        lint = _load_lint()
        for checker_id in sorted(self._EXPECTED_GATES):
            fn = lint._CHECKERS.get(checker_id)
            self.assertIsNotNone(fn, f"{checker_id} 가 등록부에 없다")
            with self.subTest(checker=checker_id):
                shutil.copy2(_LINT, self.lint)       # 매번 깨끗한 사본에서
                self._inject_raise(fn[1].__name__)
                code, out = self._run(checker_id)
                self.assertEqual(code, 1, f"{checker_id} 가 죽었는데 통과했다:\n{out}")
                self.assertIn("| BLOCK |", out)
                self.assertIn("검사기 실행 실패", out)

    def test_비게이트_검사기는_죽어도_INFO_다(self):
        """훅의 관용은 훅의 것이지 게이트 검사기의 것이 아니다 — 경계를 고정한다."""
        self._inject_raise("check_learn")
        code, out = self._run("LINT-LEARN")
        self.assertEqual(code, 0, f"비게이트 검사기가 게이트처럼 막았다:\n{out}")
        self.assertIn("| INFO |", out)


class FreezeManifestShapeTest(unittest.TestCase):
    """매니페스트 **손상 3종** — 문법이 맞아도 모양이 틀리면 전면 거부다 (ADR-015 결정 6).

    `[]` 는 전에 `.get()` 에서 AttributeError 를 냈고, 그것이 INFO 로 강등돼 `--strict`
    가 **exit 0** 이었다. 두 수정(형태 검사 · 게이트 예외 BLOCK)이 서로를 가리므로
    **메시지 수준**으로 각각 고정한다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        shutil.copy2(_LINT, self.root / ".claude" / "bin" / "lint.py")
        # 배치는 실트리를 따른다 (F042) — 동결 트리는 2026-10-23 부터 `deprecated/` 다
        (self.root / "src" / "harness_template").joinpath(
            *_placement("claude"), "harness").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _check(self) -> tuple:
        """매니페스트를 **쓰지 않고** 돌린다 — 파일 부재 자체가 입력인 경우가 있다."""
        res = subprocess.run([sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
                              "check", "--only", "LINT-FREEZE", "--strict"],
                             capture_output=True, text=True, cwd=str(self.root))
        return res.returncode, res.stdout

    def _run(self, body: str) -> tuple:
        (self.root / ".claude" / "freeze-manifest.json").write_text(body, encoding="utf-8")
        return self._check()

    def test_매니페스트가_없으면_BLOCK_이다(self):
        """손상 3종의 **0번째** — 파일이 아예 없는 경우.

        나머지 케이스는 전부 매니페스트를 쓰고 시작하므로 이 경로를 한 번도 태우지
        않았다 (BLOCK→INFO 변이가 생존). 매니페스트가 없으면 동결은 **강제되지 않는
        채로** 조용해진다 — 비었을 때(`{"files": {}}`)를 공회전으로 막는 것과 같은 이유로
        부재도 BLOCK 이다.
        """
        self.assertFalse((self.root / ".claude" / "freeze-manifest.json").exists(),
                         "fixture 가 이미 매니페스트를 썼다 — 부재를 재현하지 못한다")
        code, out = self._check()
        self.assertEqual(code, 1, f"매니페스트가 없는데 통과했다:\n{out}")
        self.assertIn("동결 매니페스트가 없다", out)

    def test_최상위가_dict_가_아니면_모양_오류로_거부된다(self):
        code, out = self._run("[]")
        self.assertEqual(code, 1, f"`[]` 손상이 통과했다:\n{out}")
        self.assertIn("매니페스트 모양이 틀렸다", out)

    def test_files_가_dict_가_아니면_거부된다(self):
        code, out = self._run('{"files": []}')
        self.assertEqual(code, 1)
        self.assertIn("매니페스트 모양이 틀렸다", out)

    def test_깨진_JSON_은_읽기_실패로_거부된다(self):
        code, out = self._run("{broken")
        self.assertEqual(code, 1)
        self.assertIn("읽지 못했다", out)

    def test_비었으면_공회전하지_않는다(self):
        code, out = self._run('{"files": {}}')
        self.assertEqual(code, 1)
        self.assertIn("공회전", out)


class DocSymbolTest(unittest.TestCase):
    """`LINT-DOC` — 문서가 코드를 인용하되 복제하지 않는가 (ADR-015 결정 8).

    숫자·심볼 인용이 낡은 것이 **네 번째**였고, "세는 명령을 적는다" 는 규율은 사람의
    기억에 의존해 네 번 다 실패했다. 기계가 볼 수 있는 만큼만 기계에 맡긴다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "bin").mkdir(parents=True)
        shutil.copy2(_LINT, self.root / ".claude" / "bin" / "lint.py")
        (self.root / "docs" / "adr").mkdir(parents=True)
        (self.root / "CLAUDE.md").write_text("# h\n", encoding="utf-8")
        self.adr = self.root / "docs" / "adr" / "ADR-001-x.md"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, body: str) -> tuple:
        self.adr.write_text(body, encoding="utf-8")
        res = subprocess.run([sys.executable, str(self.root / ".claude" / "bin" / "lint.py"),
                              "check", "--only", "LINT-DOC", "--strict"],
                             capture_output=True, text=True, cwd=str(self.root))
        return res.returncode, res.stdout

    def test_실재하는_심볼_인용은_통과한다(self):
        code, out = self._run("`_SCOPE_RULES` 가 SSOT 다.\n")
        self.assertEqual(code, 0, f"실재 심볼인데 막혔다:\n{out}")

    def test_없는_심볼을_인용하면_BLOCK_이다(self):
        """개명 리팩터가 문서를 끌고 가게 하는 장치다 — `_CO_SKIP_DIRS` 가 그렇게 남았다."""
        code, out = self._run("`_CO_SKIP_DIRS` 와 아래 둘뿐이다.\n")
        self.assertEqual(code, 1, f"유령 심볼이 통과했다:\n{out}")
        self.assertIn("_CO_SKIP_DIRS", out)

    def test_숫자는_출처를_달면_기계가_맞춘다(self):
        code, _ = self._run("규칙 <!-- lint:len _SCOPE_RULES -->99<!-- /lint --> 행.\n")
        self.assertEqual(code, 1, "틀린 숫자가 통과했다")
        import importlib.util
        spec = importlib.util.spec_from_file_location("_l", _LINT)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        n = len(mod._SCOPE_RULES)
        code, out = self._run(f"규칙 <!-- lint:len _SCOPE_RULES -->{n}<!-- /lint --> 행.\n")
        self.assertEqual(code, 0, f"맞는 숫자가 막혔다:\n{out}")

    def test_lint_len_의_심볼이_코드에_없으면_BLOCK_이다(self):
        """출처 주석은 **인용 검사를 통과하지 않는다** — 백틱이 없어 `cited` 가 못 본다.

        그래서 유령 심볼에 출처를 달면 "인용했는데 없다" 쪽이 아니라 **이 판정**이
        잡아야 하고, 이 판정이 없으면 숫자가 아무 근거도 없이 통과한다 (BLOCK→INFO
        변이가 생존). 위 `test_숫자는_출처를_달면_기계가_맞춘다` 는 실재 심볼만 쓰므로
        이 경로를 태우지 않는다.
        """
        code, out = self._run("행 <!-- lint:len _GHOST_SYMBOL -->3<!-- /lint --> 개.\n")
        self.assertEqual(code, 1, f"없는 심볼에 출처를 달았는데 통과했다:\n{out}")
        self.assertIn("의 심볼이 코드에 없다", out)

    def test_다른_모듈의_심볼은_길이를_잴_수_없어_BLOCK_이다(self):
        """존재 검사는 `.claude/bin/**` 전체, 길이는 `lint.py` 자신 — 그 **비대칭**이 입력이다.

        다른 모듈의 컨테이너는 존재 검사를 통과하므로 위 판정에 걸리지 않고, 길이도
        잴 수 없다. 둘 사이로 빠지는 이 구간을 막지 않으면 숫자가 검사되지 않은 채
        출처만 달고 있게 된다 (BLOCK→INFO 변이가 생존).
        """
        (self.root / ".claude" / "bin" / "helper.py").write_text(
            "_HELPER_ROWS = [1, 2, 3]\n", encoding="utf-8")
        code, out = self._run("행 <!-- lint:len _HELPER_ROWS -->3<!-- /lint --> 개.\n")
        self.assertEqual(code, 1, f"잴 수 없는 심볼의 숫자가 통과했다:\n{out}")
        self.assertIn("길이를 잴 수 없다", out)

    def test_환경변수_같은_비코드_심볼은_허용된다(self):
        code, out = self._run("`CLAUDE_PROJECT_DIR` 아래에서 돈다.\n")
        self.assertEqual(code, 0, f"허용 목록이 동작하지 않는다:\n{out}")


class OverlayDeclarationTest(unittest.TestCase):
    """선언 자체의 규율 — 표가 낡는 경로를 막는다."""

    def setUp(self):
        self.lint = _load_lint()

    def test_CO_AXES_는_기존_상수를_재나열하지_않고_참조한다(self):
        """재나열하면 두 목록이 갈라지고, 그것이 지금 고치는 결함 그 자체다."""
        expected = {
            "design": "_VARIANTS_WITH_DESIGN", "wiki": "_VARIANTS_WITH_WIKI",
            "orch": "_VARIANTS_WITH_ORCH", "d2": "_VARIANTS_WITH_D2",
            "hermes": "_VARIANTS_WITH_HERMES", "pm": "_VARIANTS_WITH_PM",
            "nw": "_VARIANTS_WITH_NW", "loop": "_VARIANTS_WITH_LOOP",
            "aif": "_VARIANTS_WITH_AIF", "atl": "_VARIANTS_WITH_ATLASSIAN",
            "model_nem": "_VARIANTS_WITH_MODEL_NEM",
        }
        self.assertEqual(set(self.lint._CO_AXES), set(expected))
        for axis, const in expected.items():
            self.assertIs(self.lint._CO_AXES[axis], getattr(self.lint, const),
                          f"축 '{axis}' 가 {const} 를 **참조**하지 않고 재나열했다")


    def test_MAIN_은_loope_프로필로_환산된다(self):
        """ADR-015: main ≡ loope. 환산하지 않으면 main 이 늘 '(base)' 로 읽힌다."""
        # loope 는 d2·atl 어디에도 없다 → MAIN 도 그래야 한다
        self.assertEqual(self.lint._co_profile("MAIN", {"d2", "atl"}), frozenset())
        self.assertEqual(self.lint._co_profile("localllm", {"d2", "atl"}),
                         frozenset({"d2"}))
        self.assertEqual(self.lint._co_profile("claude.vela.v0.1", {"d2", "atl"}),
                         frozenset({"atl"}))

    def test_동결_변형은_CO_에_참여하지_않는다(self):
        self.assertEqual(set(self.lint._CO_FROZEN), {"claude", "openai"})

    def test_선언된_축은_전부_CO_AXES_에_있다(self):
        used = {a for ax in self.lint._CONTENT_OVERLAY_AXES.values() for a in ax}
        self.assertEqual(used - set(self.lint._CO_AXES), set())


if __name__ == "__main__":
    unittest.main()


class MirrorCommandTest(unittest.TestCase):
    """`CLAUDE.md` 의 미러 명령이 **검사기와 같은 집합**을 복사하는가 (6차 MUST-2).

    전 판은 `--exclude` 패턴을 출력했고, 그 패턴으로는 "git 이 추적하는 것만" 이라는
    경계를 **표현할 수 없었다**. 그래서 rsync 가 113 파일을 복사하는 동안 검사기는 83
    파일만 비교했고, 차집합 30건(`sessions.db`·`verify-loop/*.json`·`.F0xx.lock` 등)이
    미러 계약 밖에서 흘러 다녔다. 5차 MUST-1 과 같은 클래스 — 그때는 Atlassian 2건만
    닫고 **메커니즘은 남겼다**.

    **문서의 명령을 실제로 실행한다.** 상수끼리 비교하면 "둘 다 같은 함수를 부른다" 는
    동어반복이 되고, 문서가 낡아도 통과한다 (여덟 번째 공회전 형태). 여기서는
    `CLAUDE.md` 에서 명령을 **뽑아** rsync 를 돌리고, 도착한 파일 집합을 본다.
    """

    def setUp(self):
        self.lint = _load_lint()
        if shutil.which("rsync") is None:
            self.skipTest("rsync 없음")

    def _documented_command(self) -> str:
        """`CLAUDE.md` 의 미러 명령을 **문서에서 뽑는다** — 테스트가 다시 적지 않는다."""
        text = (_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        for block in text.split("```bash")[1:]:
            body = block.split("```")[0]
            if "mirror-files" in body and "rsync" in body:
                return "\n".join(l for l in body.splitlines()
                                 if l.strip() and not l.lstrip().startswith("#"))
        self.fail("CLAUDE.md 에 mirror-files 를 쓰는 rsync 명령이 없다 — "
                  "문서가 코드와 갈렸거나 명령이 사라졌다")

    def test_문서의_미러_명령이_검사기와_같은_집합을_복사한다(self):
        cmd = self._documented_command()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "mirror" / ".claude"
            dest.mkdir(parents=True)
            # 문서의 목적지를 임시 디렉토리로 바꾼다 — 진짜 loope 를 건드리지 않는다
            run = cmd.replace("src/harness_template/claude.loope/harness/.claude/",
                              str(dest) + "/")
            self.assertIn(str(dest), run, "목적지 치환 실패 — 문서의 경로가 바뀌었다")
            r = subprocess.run(["bash", "-c", run], cwd=str(_ROOT),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"문서의 명령이 실패했다:\n{r.stderr[:600]}")
            copied = {str(q.relative_to(dest)) for q in dest.rglob("*") if q.is_file()}

        expected = set(self.lint._ssot_rel_files(self.lint._CLAUDE_DIR, True))
        self.assertTrue(expected, "검사기 비교 집합이 비었다 — 대조가 공회전이다")
        self.assertEqual(copied, expected,
                         f"문서의 명령과 검사기의 경계가 다르다 — "
                         f"명령만 복사 {sorted(copied - expected)[:5]} / "
                         f"검사기만 비교 {sorted(expected - copied)[:5]}")

    def test_미러_대상에_머신_로컬_파일이_없다(self):
        """경계가 같아도 **그 경계가 틀렸으면** 소용없다.

        5차 MUST-1 이 지목한 구체적 위험을 이름으로 고정한다 — 머신 로컬 Atlassian
        허용 목록이 loope 로 복사되면 3-C 철칙(허락한 대상에만 쓴다)이 깨진다.

        단언 대상은 **명령의 출력**이지 `_ssot_rel_files` 의 반환이 아니다 (7차 MUST-1·
        SHOULD-5). 전 판은 함수를 직접 불러서, 명령이 제외를 끄는 인자를 갖고 있어도
        아무것도 보지 못했다 — 실측으로 `--scope co` 가 83 → 132 줄을 냈고 그 안에
        `atlassian-targets.json` 이 있었는데 이 테스트는 초록이었다. 사람이 돌리는 것은
        함수가 아니라 명령이다.
        """
        r = subprocess.run([sys.executable, str(_ROOT / ".claude/bin/lint.py"),
                            "mirror-files"], cwd=str(_ROOT),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"mirror-files 가 실패했다:\n{r.stderr[:400]}")
        files = {ln for ln in r.stdout.splitlines() if ln.strip()}
        self.assertTrue(files, "미러 목록이 비었다 — 대조가 공회전이다")
        for leak in ("atlassian-targets.json", "settings.json", "settings.local.json",
                     "host.json", "bin/live_status.sh"):
            self.assertNotIn(leak, files, f"머신 로컬 파일이 미러 대상이다: {leak}")
        self.assertEqual(files,
                         set(self.lint._ssot_rel_files(self.lint._CLAUDE_DIR, True)),
                         "명령의 출력이 검사기의 비교 집합과 다르다 — 경계가 둘이 됐다")

    #: 구분자(백틱·코드 펜스) **안쪽**의 `lint.py` 호출. 닫는 구분자 / `#` 주석 / 파이프
    #: 앞까지를 인자로 본다 — **positional 도 포함**한다 (9차 SHOULD-1).
    #:
    #: 뒤쪽 lookbehind 가 `plan_lint.py` 를 **갈라낸다**. 없던 때는 기획 검사기의
    #: 명령이 개발 `lint.py` 의 파서로 넘어갔고, 그동안 안 터진 것은 인용된 것이
    #: `check --strict` 뿐이라 **양쪽 파서에서 우연히 둘 다 유효**했기 때문이다
    #: (2026-12-19, `plan_lint.py shared` 를 문서에 적다가 드러났다).
    #: 좁히기만 하면 기획 쪽 인용이 아무 파서에도 안 걸리므로, 갈라내고 **각자의
    #: 파서로 보낸다** — 가드를 줄이지 않고 옳은 곳에 붙인다.
    _CLI = _re.compile(r"(?<![\w.-])lint\.py\s+([^`#|)\n]*)")
    _PLAN_CLI = _re.compile(r"plan_lint\.py\s+([^`#|)\n]*)")

    def _plan_lint(self):
        """기획 검사기를 적재한다 — 없으면 `None`(다운스트림엔 기획 하네스가 없다)."""
        found = sorted((_ROOT / "planning-harness").glob(".*/bin/plan_lint.py"))
        if len(found) != 1:
            return None
        spec = importlib.util.spec_from_file_location("plan_lint_doc_check", found[0])
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _documented_docs(self) -> list:
        """미러 정책을 서술하는 문서 목록 — **활성 변형에서 도출**한다.

        손으로 적지 않으므로 변형이 늘거나 줄면 따라온다. `CLAUDE.md` 는 사본마다 내용이
        다르고(변형별 오버레이) **어느 검사기도 지키지 않으므로** 사본마다 따로 읽어야 한다.
        """
        docs = [_ROOT / "CLAUDE.md", _ROOT / "docs/adr/ADR-015-main-loope-ssot.md"]
        for variant in sorted((_ROOT / "src/harness_template").glob("*/harness")):
            if "deprecated" in str(variant):
                continue
            docs += [variant / "CLAUDE.md",
                     variant / "docs/adr/ADR-015-main-loope-ssot.md"]
        return [d for d in docs if d.is_file()]

    def _documented_cli_calls(self) -> list:
        """문서들에서 `lint.py` 호출을 뽑는다 — **줄 전체**를 보고 구분자에서 끊는다.

        한때 "백틱 스팬과 ```bash 펜스 안쪽만" 으로 좁혔다가 **테스트를 약화시켰다**:
        `ADR-015` 의 명령은 `> python3 … lint.py mirror-files   # …` 처럼 **블록인용**
        안에 있어서 백틱에도 펜스에도 들어 있지 않다. 좁힌 판에서는 9차 SHOULD-1 의
        반례(`mirror-files co`)와 없는 서브커맨드(`mirror-excludes`)가 **둘 다 생존**했다.
        경계를 좁히는 것이 곧 안전은 아니다 — 여기서는 범위 축소가 무신호였다.

        그래서 줄 전체를 보되 닫는 백틱 / `#` 주석 / 파이프 / 괄호에서 끊는다. 산문에
        백틱 없이 쓴 명령은 조사가 인자로 들어가 **거짓 실패**가 날 수 있는데, 그쪽이
        막는 방향이고 실패 메시지가 백틱을 쓰라고 알려 준다.
        """
        out = []
        for doc in self._documented_docs():
            rel = str(doc.relative_to(_ROOT))
            for line_no, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
                for 검사기, rx in (("lint", self._CLI), ("plan_lint", self._PLAN_CLI)):
                    for mt in rx.finditer(line):
                        toks = mt.group(1).split()
                        if toks:
                            out.append((rel, line_no, 검사기, toks))
        return out

    def test_문서가_인용한_lint_명령은_전부_파싱된다(self):
        """문서가 **실행되지 않는 명령**을 가르치지 않는다 (8차 MUST-1).

        7차에서 `mirror-files` 의 `--scope` 를 없앴는데, 인용 지점이 **8곳**(CLAUDE.md 4 +
        ADR-015 4)인데 4곳만 고쳤다. `test_문서의_미러_명령이…` 는 `CLAUDE.md` 하나만
        읽으므로 ADR 쪽은 터지지 않았고, `lint --strict` 는 0 BLOCK 이었다 — 같은 결함이
        "그 지적을 고친 커밋에서" 깨진 **다섯 번째**다. 기제는 매번 같았다: **문서에서
        명령을 뽑는 테스트가 문서 하나만 읽는다.** 그래서 인스턴스가 아니라 기제를 닫는다.

        실행이 아니라 **파싱만** 본다 (`_build_parser`) — `regenerate-index` 를 실행하면
        트리를 건드리고, 그 부담이 전 판에서 확인 범위를 한 명령으로 좁힌 이유였다.
        """
        docs = self._documented_docs()
        calls = self._documented_cli_calls()
        # 공회전 방지: 하한을 **문서 수에서 도출**한다 (9차 CONSIDER-1 — 손으로 적은 '8'
        # 은 변형이 줄면 낡는다). 문서마다 최소 1건은 인용하고 있어야 한다.
        self.assertGreaterEqual(
            len(calls), len(docs),
            f"문서 {len(docs)}개에서 뽑은 lint 호출이 {len(calls)}건뿐이다 — "
            "추출 패턴이나 문서 목록이 깨졌을 수 있다 (공회전)")
        plan = self._plan_lint()
        parsers = {"lint": self.lint._build_parser()}
        if plan is not None:
            parsers["plan_lint"] = plan._build_parser()
            # 공회전 방지: 갈라내기만 하고 못 줍고 있으면, 기획 쪽 인용은 **아무
            # 파서에도 안 걸린 채** 초록이 된다 — 좁히기가 곧 구멍이 되는 자리다.
            self.assertTrue(
                [c for c in calls if c[2] == "plan_lint"],
                "기획 검사기를 적재했는데 문서에서 뽑은 plan_lint 인용이 0건이다 — "
                "_PLAN_CLI 가 갈라내기만 하고 줍지 못하고 있다")
        bad = []
        for rel, line_no, 검사기, toks in calls:
            parser = parsers.get(검사기)
            if parser is None:          # 기획 하네스가 없는 트리 — 검사할 파서가 없다
                continue
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    parser.parse_args(toks)
            except SystemExit:
                bad.append(f"{rel}:{line_no} — `{검사기}.py {' '.join(toks)}`")
        self.assertEqual(bad, [],
                         "문서가 인용한 명령을 argparse 가 거부한다 (문서가 코드보다 "
                         "앞서갔거나 인자가 사라졌다). 산문에 백틱 없이 쓴 명령이라면 "
                         "조사가 인자로 들어간 것일 수 있으니 백틱으로 감싸라:\n  "
                         + "\n  ".join(bad))

    def test_가이드에_규칙_범위_번호가_없다(self):
        """`MR-1~13` 같은 **범위 리터럴**은 규칙이 늘면 반드시 낡는다 (F021 AC4).

        main·loope 는 "규칙 번호·개수는 적지 않는다 (세려면 `grep -c …`)" 로 고쳐졌는데
        **그 수정이 localllm·vela 사본에 가지 않았다** — localllm 은 `MR-1~13` 인데 같은
        트리의 `lint.py` 는 MR-15 였다 (F021 QA 차단 2). `CLAUDE.md` 는 변형별로 내용이
        달라 **LINT-CO 가 보지 않으므로**, 사본마다 읽는 테스트가 없으면 아무도 모른다.
        같은 클래스가 이 Feature 에서 **여섯 번** 재발했고 전부 "사본 일부에만 갔다" 였다.

        `docs/adr/` 는 대상이 아니다 — ADR-015 는 이 리터럴을 **반례로** 인용한다
        ("`LINT-MR-1~13` 은 MR-14·15 가 생긴 날 낡았다"). 금지하려는 것은 인용이 아니라
        **현행 규칙을 범위로 적는 것**이다.
        """
        pat = _re.compile(r"MR-\d+\s*~\s*\d+")
        guides = [d for d in self._documented_docs() if d.name == "CLAUDE.md"]
        self.assertGreaterEqual(len(guides), 2,
                                f"읽은 가이드가 {len(guides)}개뿐이다 — 사본 탐색이 깨졌다 (공회전)")
        bad = []
        for doc in guides:
            rel = str(doc.relative_to(_ROOT))
            for line_no, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
                if pat.search(line):
                    bad.append(f"{rel}:{line_no} — {line.strip()[:90]}")
        self.assertEqual(bad, [],
                         "가이드가 규칙 범위 번호를 적었다 — 규칙이 늘면 낡는다. "
                         "수를 적지 말고 세는 명령을 적어라 "
                         "(`grep -c \"MR-[0-9]*:\" .claude/bin/lint.py`):\n  "
                         + "\n  ".join(bad))

    def test_미러_명령은_경계를_고를_인자를_받지_않는다(self):
        """고를 수 없으면 **틀리게 고를 수도 없다** (7차 MUST-1 종료 조건).

        `--scope co` 는 `_ssot_rel_files` 의 `scoped: bool` 에 False 를 넘겨 제외를
        통째로 껐다. 인자가 하나라도 생기면 조합마다 위 단언이 필요해지므로, 조합이
        하나임을 여기서 고정한다.

        **usage 줄 전체**를 본다 (8차 SHOULD-1). 전 판은 `options:` 아래의 대시 옵션만
        세서, `add_argument('scope', nargs='?')` 처럼 **positional** 로 같은 버그를
        되살린 변이가 200 테스트를 전부 통과했다 — 그 사본에서 `mirror-files co` 가
        `atlassian-targets.json`·`settings.json` 을 냈다. 금지하려는 것은 "대시 옵션"
        이 아니라 **경계를 고를 수 있다는 사실** 자체다.
        """
        r = subprocess.run([sys.executable, str(_ROOT / ".claude/bin/lint.py"),
                            "mirror-files", "--help"], cwd=str(_ROOT),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        usage = " ".join(r.stdout.split("usage:", 1)[-1].split("\n\n", 1)[0].split())
        self.assertTrue(usage.endswith("mirror-files [-h]"),
                        f"mirror-files 가 인자를 받는다 — usage: {usage!r}. "
                        "대시 옵션이든 positional 이든, 경계를 고를 수 있으면 "
                        "틀리게 고를 수 있다 (7차 MUST-1 · 8차 SHOULD-1)")
