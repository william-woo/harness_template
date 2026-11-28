#!/usr/bin/env python3
"""
test_plan_lint.py — `plan_lint.py` 의 판정이 **관측되는지** 확인한다.

세 층으로 되어 있고, 각 층이 다른 실패 모양을 잡는다:

    1. 기준선      깨끗한 문서가 0 BLOCK 인가 (거짓 차단을 잡는다)
    2. 결함 도출   기준 문서에서 **결함 하나씩을 도출**해 그 검사기가 그 문구로
                   막는가 (거짓 통과를 잡는다)
    3. 변이 관측   `plan_lint.py` 의 BLOCK 판정을 하나씩 INFO 로 낮춰 보고,
                   **낮춘 것을 알아채는 기대가 있는가** (관측되지 않는 판정을 잡는다)

3층이 이 파일의 핵심이다. 1·2층만 있으면 "지금 초록" 과 "아무것도 보지 않음" 이
구별되지 않는다 — 메인 하네스의 `tests/mutation_guard.py` 가 하는 일을, 그 도구가
`lint.py` 전용(`_LINT_REL` 하드코딩)이라 여기서 자립적으로 한다 (ADR-026 결정 9).

결함 fixture 를 **파일로 손수 두지 않는다.** 손 목록은 기준 문서가 바뀌면 조용히
낡는다 — 그래서 기준 문서 하나에서 도출하고, 도출이 실제로 적용됐는지를 **양방향으로**
확인한다 (적용 안 된 변환은 깨끗한 문서를 그대로 통과시켜 거짓 성공이 된다).

    python3 -m unittest discover -s planning-harness/tests -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import tempfile
import unittest
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
_HARNESS_ROOT = _TESTS_DIR.parent
_PLAN_LINT = _HARNESS_ROOT / ".claude" / "bin" / "plan_lint.py"
_CLEAN = _TESTS_DIR / "fixtures" / "clean-brief.md"


def _load(path: Path):
    """`.claude/` 는 점으로 시작해 패키지가 못 되므로 경로로 직접 적재한다."""
    spec = importlib.util.spec_from_file_location(f"plan_lint_{id(path)}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pl = _load(_PLAN_LINT)


# ---------------------------------------------------------------------------
# 결함 도출 — 기준 문서에서 하나씩
# ---------------------------------------------------------------------------

def _sub(old: str, new: str, count: int = 1):
    """문자열 치환 변환. 적용되지 않으면 테스트가 **변환 이름으로** 실패한다."""
    def apply(text: str) -> str:
        """기준 문서의 `old` 를 `new` 로 바꾼 본문을 돌려준다."""
        return text.replace(old, new, count)
    return apply


def _drop_line(needle: str):
    """`needle` 을 포함한 줄을 지운다."""
    def apply(text: str) -> str:
        """`needle` 을 포함한 줄을 뺀 본문을 돌려준다."""
        return "\n".join(line for line in text.splitlines() if needle not in line)
    return apply


#: (이름, 변환, 기대 검사기, 기대 라벨, 기대 문구)
#: 문구까지 묶는 이유는 3층(변이 관측) 때문이다 — 검사기 이름만 보면 그 검사기가
#: 내는 **다른** BLOCK 이 기대를 대신 충족시켜, 낮춘 판정을 못 알아챈다.
DEFECTS = [
    ("중복_ID",
     _sub("### R2 — 모호한 대상이면 후보를 제시한다",
          "### R1 — 모호한 대상이면 후보를 제시한다"),
     "PLAN-ID", pl.BLOCK, "같은 ID 가 두 번 이상"),

    ("제목이_빈_노드",
     _sub("### A2 — 분류기의 정확도가 안내를 쓸 수 있을 만큼 높다", "### A2 — "),
     "PLAN-ID", pl.BLOCK, "제목이 비었다"),

    ("절_없음",
     _drop_line("## 2. 가치 가설"),
     "PLAN-SEC", pl.BLOCK, "2절 '가치 가설' 이 없다"),

    ("절이_비었다",
     _sub("## 2. 가치 가설\n\n[P1] 의 원인은", "## 2. 가치 가설\n\n## 9. 치워둔 것\n\n[P1] 의 원인은"),
     "PLAN-SEC", pl.BLOCK, "절이 비었다"),

    ("요구사항_형식_깨짐",
     lambda text: re.sub(r"^### R(\d+) — ", r"### R\1: ", text, flags=re.MULTILINE),
     "PLAN-PARSE", pl.BLOCK, "요구사항 항목을 0 건 읽었다"),

    ("지표_열_부족",
     _sub("| M1 | 음성 세션당 재시도율 | 23% | 12% 이하 |",
          "| M1 | 음성 세션당 재시도율 | 23% |"),
     "PLAN-PARSE", pl.BLOCK, "행의 열이"),

    ("status_모르는_값",
     _sub("status: review", "status: 검토중"),
     "PLAN-PARSE", pl.BLOCK, "아는 값은"),

    ("frontmatter_없음",
     lambda text: text[text.index("# 제품 brief"):],
     "PLAN-PARSE", pl.BLOCK, "frontmatter 를 읽지 못했다"),

    ("기한이_서술",
     _sub("| 2027-06-30 |", "| 3분기 내 |"),
     "PLAN-MET", pl.BLOCK, "`YYYY-MM-DD` 가 아니다"),

    ("단위_불일치",
     _sub("| 23% | 12% 이하 |", "| 23% | 0.12 이하 |"),
     "PLAN-MET", pl.BLOCK, "단위 '%' 와 목표값의 단위"),

    ("목표값에_수치가_없다",
     _sub("| 23% | 12% 이하 |", "| 23% | 낮춘다 |"),
     "PLAN-MET", pl.BLOCK, "에 수치가 없다"),

    ("측정수단_공백",
     _sub("| 텔레메트리 `voice.retry_rate` 주간 집계 (대시보드 VOICE-7) |", "|  |"),
     "PLAN-MET", pl.BLOCK, "측정수단이 비었다"),

    ("agreed_인데_미측정_기준선",
     lambda text: text.replace("status: review", "status: agreed")
                      .replace("| 23% | 12% 이하 |", "| 미측정 | 12% 이하 |"),
     "PLAN-MET", pl.BLOCK, "`미측정` 이다"),

    ("지표에_안_닿는_요구사항",
     _sub("- 성공지표: [M1]\n- 우선순위: Must\n\n### R2", "- 우선순위: Must\n\n### R2"),
     "PLAN-TRACE", pl.BLOCK, "어떤 성공지표도 가리키지 않는다"),

    # M2 를 가리키는 요구사항이 **둘**이라, 하나만 끊으면 고아가 되지 않는다.
    # 첫 판에서 R2 만 끊고 R3 의 본문 인용을 놓쳤다 — 이 테스트가 그걸 잡았다.
    ("아무도_안_가리키는_지표",
     lambda text: text.replace("- 성공지표: [M2]", "- 성공지표: [M1]")
                      .replace("[M1]·[M2] 를", "[M1] 을"),
     "PLAN-TRACE", pl.BLOCK, "어떤 요구사항도 이 지표를"),

    ("해소되지_않는_참조",
     _sub("각각 다른 안내 문구를 재생한다.", "각각 다른 안내 문구를 재생한다. [R9] 와 함께 간다."),
     "PLAN-TRACE", pl.BLOCK, "그런 항목이 없다"),

    # 귀속은 **항목 머리**의 참조가 정한다 — 산문으로 "비범위이기도 하다" 라고
    # 적는 것으로는 겹치지 않는다. 비범위 버킷에 실제 항목을 넣어야 한다.
    ("범위가_겹친다",
     _sub("- 다국어 안내 문구 — 사유:", "- [R3] 텔레메트리 적재 — 사유:\n- 다국어 안내 문구 — 사유:"),
     "PLAN-SCOPE", pl.BLOCK, "양쪽에 있다"),

    ("어느_범위에도_없다",
     _drop_line("- [R3] 텔레메트리 적재"),
     "PLAN-SCOPE", pl.BLOCK, "MVP 에도 비범위에도 없다"),

    ("가정에_상태줄이_없다",
     _drop_line("- 상태: 해소(근거: 2026-09 사내 사용성 테스트"),
     "PLAN-ASSUME", pl.BLOCK, "`상태:` 줄이 없다"),

    ("근거_없는_해소",
     _sub("- 상태: 해소(근거: 오프라인 평가에서 3분류 정확도 0.87 — 측정 노트 ASR-EVAL-11)",
          "- 상태: 해소"),
     "PLAN-ASSUME", pl.BLOCK, "근거가 없다"),

    ("agreed_인데_미해결_가정",
     lambda text: text.replace("status: review", "status: agreed")
                      .replace("- 상태: 해소(근거: 오프라인 평가에서 3분류 정확도 0.87"
                               " — 측정 노트 ASR-EVAL-11)", "- 상태: 미해결"),
     "PLAN-ASSUME", pl.BLOCK, "status 가 `agreed` 다"),

    ("모호한_가치_서술",
     _sub("[P1] 의 원인은", "이 기능은 사용자 친화적이다. [P1] 의 원인은"),
     "PLAN-VAGUE", pl.CONCERN, "측정할 수 없는 서술"),

    # ↓ 아래 다섯은 변이 관측이 **생존**으로 지목해서 더한 것이다. 덮지 않은
    #   판정이 있으면 그 판정은 꺼져 있어도 아무도 모른다 (rubric M1).
    ("형식을_통째로_못_읽는다",
     lambda text: re.sub(r"^###", "####", text, flags=re.MULTILINE)
                    .replace("\n| M", "\n! M"),
     "PLAN-PARSE", pl.BLOCK, "형식을 못 읽은 문서"),

    ("지표_표_형식_깨짐",
     lambda text: text.replace("\n| M1 |", "\n* M1 |").replace("\n| M2 |", "\n* M2 |"),
     "PLAN-PARSE", pl.BLOCK, "표 행을 0 건 읽었다"),

    ("현재값에_수치가_없다",
     _sub("| 23% | 12% 이하 |", "| 높음 | 12% 이하 |"),
     "PLAN-MET", pl.BLOCK, "현재값 '높음' 에 수치가 없다"),

    ("MVP_에_참조가_없다",
     _sub("- [R1] 실패 사유 3분류 + 안내 문구\n- [R2] 모호 대상 후보 제시\n"
          "- [R3] 텔레메트리 적재", "- 위에 적은 것 전부"),
     "PLAN-SCOPE", pl.BLOCK, "MVP 절에서 요구사항 참조를 0 건 읽었다"),

    ("모르는_가정_상태",
     lambda text: re.sub(r"- 상태: 해소\(근거: 2026-09[^\n]*", "- 상태: 보류", text),
     "PLAN-ASSUME", pl.BLOCK, "아는 값은 '미해결' 과"),

    # ↓ 아래 일곱은 F044 리뷰 MUST-1·MUST-3 과 '부분 미판독' 관찰로 더한 것이다.
    #   '전부 못 읽음'(0건) 만 덮으면 **한 항목만** 어긋난 경우가 조용히 사라지고,
    #   덮지 않은 조항은 되돌려도 아무것도 실패하지 않는다.
    ("지표_행_부분_미판독",
     _sub("| M2 | 재시도 후 미완료율",
          "| M3x | ID 가 어긋난 행 | 높음 | 낮춘다 |  | 분기 내 |\n"
          "| M2 | 재시도 후 미완료율"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    ("요구사항_헤딩_부분_미판독",
     _sub("## 4. 성공지표", "### R4 - 하이픈을 쓴 요구사항\n\n## 4. 성공지표"),
     "PLAN-PARSE", pl.BLOCK, "를 항목으로 읽지 못했다"),

    ("사용자_형식_깨짐",
     _sub("### U1 — 출퇴근 운전자", "### U1: 출퇴근 운전자"),
     "PLAN-PARSE", pl.BLOCK, "사용자 항목을 0 건 읽었다"),

    ("문제_형식_깨짐",
     _sub("### P1 — 명령이 실패하면", "### P1 - 명령이 실패하면"),
     "PLAN-PARSE", pl.BLOCK, "문제 항목을 0 건 읽었다"),

    ("가정_형식_깨짐",
     lambda text: re.sub(r"^### A(\d) — ", r"### A\1: ", text, flags=re.MULTILINE),
     "PLAN-PARSE", pl.BLOCK, "가정 항목을 0 건 읽었다"),

    ("지표_ID_중복",
     _sub("| M2 | 재시도 후 미완료율", "| M1 | 재시도 후 미완료율"),
     "PLAN-ID", pl.BLOCK, "같은 ID 가 두 번 이상"),

    ("모르는_접두",
     _sub("### A1 — 실패 사유를", "### Z1 — 모르는 접두\n\n### A1 — 실패 사유를"),
     "PLAN-ID", pl.BLOCK, "모르는 접두를 썼다"),

    # ↓ 재리뷰에서 더한 것. 열 이름은 새 판정이라 변이가 생존했고(~381행),
    #   1·6절의 부분 미판독은 결함 도출이 3절 하나뿐이라 루프를 좁혀도 안 죽었다.
    ("지표_열_이름_변경",
     _sub("| ID | 지표 | 현재값 | 목표값 | 측정수단 | 기한 |",
          "| ID | 지표 | 현재 | 목표 | 재는 법 | 언제까지 |"),
     "PLAN-PARSE", pl.BLOCK, "표의 열 이름이"),

    ("사용자_헤딩_부분_미판독",
     _sub("### U1 — 출퇴근 운전자", "### U1 - 출퇴근 운전자"),
     "PLAN-PARSE", pl.BLOCK, "헤딩 1개를 항목으로 읽지 못했다"),

    # ↓ ADR-026 결정 16 — **모든 조각에 규칙이 있다.** 아홉 통로가 전부 '규칙 없는
    #   구역' 으로 들어가는 문이었다. 문을 하나씩 닫는 대신 구역마다 규칙을 뒀고,
    #   여기 결함 도출이 그 구역 종류를 전수로 덮는다 (결정 17).
    ("A_4절_안_번호없는_절의_어긋난_지표행",
     _sub("| M2 | 재시도", "## 추가 지표\n\n| M3x | 아무 지표 | 높음 | 낮춘다 |  | 분기 내 |\n| M2 | 재시도"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    ("B_3절_안_번호없는_절의_하이픈_헤딩",
     _sub("## 4. 성공지표", "## 메모\n\n### R4 - 하이픈 요구사항\n\n## 4. 성공지표"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    ("D_2절의_하이픈_헤딩",
     _sub("## 3. 요구사항", "### R4 - 하이픈 요구사항\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    ("E_5절의_하이픈_헤딩",
     _sub("## 6. 가정", "### R4 - 하이픈 요구사항\n\n## 6. 가정"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    ("F_전문의_하이픈_헤딩",
     _sub("## 1. 문제", "### R4 - 하이픈 요구사항\n\n## 1. 문제"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    ("G_부록의_어긋난_지표행",
     lambda text: text + "\n## 부록\n\n| M3x | 아무 지표 | 높음 | 낮춘다 |  | 분기 내 |\n",
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    ("H_제_절_밖의_올바른_노드",
     lambda text: text + "\n## 부록\n\n### R9 — 올바른 형식인데 절 밖\n\n설명.\n",
     "PLAN-PARSE", pl.BLOCK, "가 제 절 밖에 있다"),

    ("I_절_번호_중복",
     _sub("## 4. 성공지표", "## 3. 요구사항\n\n또 다른 요구사항.\n\n## 4. 성공지표"),
     "PLAN-PARSE", pl.BLOCK, "절이 두 번 선언됐다"),

    ("제_절_밖의_지표",
     _sub("## 3. 요구사항", "| M9 | 절 밖 지표 | 1% | 2% | 대시보드 X | 2027-01-01 |\n|---|---|---|---|---|---|\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "4절 밖에 있다"),

    ("가정_헤딩_부분_미판독",
     _sub("### A1 — 실패 사유를 알려주면", "#### A1 — 실패 사유를 알려주면"),
     "PLAN-PARSE", pl.BLOCK, "헤딩 1개를 항목으로 읽지 못했다"),

    # ↓ F044 4차 리뷰 MUST-1 — **상쇄 입력**.
    #   `_unread_metric_regions` 가 4절의 전수를 셀 때 **같은 조각의** 지표만
    #   세는 델타(`if s is seg`)를 되돌려 문서 전체를 세게 하면, 아래 입력에서
    #   두 수가 서로를 상쇄해(4절 데이터 3행 vs 문서 전체 지표 3건) "지표로 읽지
    #   못했다" 가 **사라진다**. 그 자리에 "4절 밖에 있다" 는 남으므로 게이트의
    #   exit 1 은 그대로다 — 종료 코드만 보면 구별되지 않는 결함이고, 그래서
    #   기대를 **문구와 조각**으로 적는다. 라벨 변이(3층)는 어느 텍스트를 세는지를
    #   원리적으로 못 보므로 이 델타의 관측은 2층이 진다 (ADR-026 결정 17).
    ("상쇄_4절_안_미판독과_절_밖_정상_지표",
     lambda text: text
     .replace("| M2 | 재시도 후 미완료율",
              "| M3x | ID 가 어긋난 행 | 높음 | 낮춘다 |  | 분기 내 |\n"
              "| M2 | 재시도 후 미완료율", 1)
     .replace("## 3. 요구사항",
              "| M9 | 절 밖인데 형식은 올바른 지표 | 1% | 2% | 대시보드 X | 2027-01-01 |\n"
              "|---|---|---|---|---|---|\n\n## 3. 요구사항", 1),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),
]


def _segment_kind(seg: dict) -> str:
    """
    조각의 **종류**. `plan_lint` 의 규칙 표에서 도출한다 (손 목록을 두지 않는다).

    규칙이 다른 구역이 네 종류다 — 노드를 담는 절 · 지표를 담는 절 ·
    그 밖의 번호 절 · 번호 없는 조각(전문·부록·중간).
    """
    if seg["num"] is None:
        return "번호없음"
    if seg["num"] in pl._SECTION_KINDS:
        return "노드절"
    if seg["num"] == 4:
        return "지표절"
    return "그밖의번호절"


#: 위 분류기가 낼 수 있는 값 전부 — 늘면 커버리지 테스트가 **그 이름으로** 실패한다
_SEGMENT_KINDS = ("노드절", "지표절", "그밖의번호절", "번호없음")


def _judge(module, text: str, name: str = "derived.md") -> list:
    """주어진 본문에 모든 검사기를 돌린다."""
    doc = module.PlanDoc(_CLEAN.parent / name, text)
    return module.run_checks(doc)


def _matches(results, checker: str, label: str, phrase: str) -> bool:
    """기대한 (검사기, 라벨, 문구) 판정이 결과에 있는가."""
    return any(r["id"] == checker and r["label"] == label and phrase in r["message"]
               for r in results)


# ---------------------------------------------------------------------------
# 1층 — 기준선
# ---------------------------------------------------------------------------

class CleanBaselineTest(unittest.TestCase):
    """깨끗한 문서가 깨끗하게 통과하는가 (거짓 차단을 잡는다)."""

    def setUp(self):
        """기준 문서 본문을 읽어 둔다."""
        self.text = _CLEAN.read_text(encoding="utf-8")

    def test_기준_문서는_BLOCK_이_없다(self):
        """기준선이 막히면 아래 결함 도출이 전부 거짓 성공이 된다."""
        blocks = [r for r in _judge(pl, self.text) if r["label"] == pl.BLOCK]
        self.assertEqual(
            [], blocks,
            "기준 문서가 막히면 아래 결함 도출이 전부 거짓 성공이 된다:\n"
            + "\n".join(f"  {r['id']} {r['target']} — {r['message']}" for r in blocks))

    def test_기준_문서는_모든_검사기에서_PASS_를_받는다(self):
        """판정을 아예 건너뛴 검사기가 있으면 그 검사기는 아무것도 보지 않는다."""
        results = _judge(pl, self.text)
        for checker in pl.CHECKERS:
            with self.subTest(checker=checker):
                labels = {r["label"] for r in results if r["id"] == checker}
                self.assertIn(pl.PASS, labels,
                              f"{checker} 가 PASS 를 내지 않았다 — 판정을 아예 "
                              f"건너뛴 것인지 확인한다 (낸 라벨: {sorted(labels)})")

    def test_코드_펜스_안은_파서가_보지_않는다(self):
        """
        `_blank_fences` 의 관측 (F044 4차 SHOULD-4) — **양방향**으로 본다.

        기획 문서는 템플릿·예시를 펜스로 싣는다. 그 안의 `### R9 — 예시` 를 진짜
        노드로 읽으면 같은 사실에 술어가 둘이 되고, 예시를 실은 문서가 영영 막힌다.

        한 방향만 보면 거짓 성공이 된다 — "펜스를 쳤더니 통과" 는 *펜스를 뺐기
        때문*일 수도 있고 *애초에 아무도 그 구역을 안 보기 때문*일 수도 있다.
        그래서 같은 본문을 펜스 밖에 두면 **막히는지**를 함께 고정한다.
        """
        body = ("### R9 - 예시 안의 하이픈 노드\n\n"
                "| M8x | 예시 지표 | 높음 | 낮춘다 |  | 분기 내 |\n")
        fenced = self.text.replace(
            "## 6. 가정", "## 예시\n\n```markdown\n" + body + "```\n\n## 6. 가정", 1)
        self.assertNotEqual(self.text, fenced,
                            "앵커가 낡았다 — 기준 문서에 '## 6. 가정' 이 없다")
        blocks = [r for r in _judge(pl, fenced) if r["label"] == pl.BLOCK]
        self.assertEqual(
            [], blocks,
            "펜스 안의 예시를 진짜 노드·지표로 읽었다:\n"
            + "\n".join(f"  {r['id']} {r['target']} — {r['message'][:70]}" for r in blocks))

        bare = self.text.replace("## 6. 가정", "## 예시\n\n" + body + "\n## 6. 가정", 1)
        self.assertTrue(
            [r for r in _judge(pl, bare) if r["label"] == pl.BLOCK],
            "같은 본문이 펜스 **밖**에서도 통과한다 — 그러면 위의 통과는 펜스를 "
            "뺐다는 증거가 아니다. 이 구역을 보는 규칙이 아예 없다는 뜻이다")

    def test_범위_줄이_무엇을_보았는지_적는다(self):
        """초록이 '깨끗하다' 인지 '안 봤다' 인지 독자가 구별할 수 있어야 한다."""
        doc = pl.PlanDoc(_CLEAN, self.text)
        line = pl._scope_line([doc])
        self.assertIn("문서 1건", line)
        for kind in pl._NODE_KINDS:
            self.assertRegex(line, rf"{kind}\d+건",
                             f"범위 줄에 {kind} 노드 수가 없다")
        self.assertIn("지표 M2건", line)


# ---------------------------------------------------------------------------
# 2층 — 결함 도출
# ---------------------------------------------------------------------------

class DerivedDefectTest(unittest.TestCase):
    """기준 문서에서 결함 하나씩을 도출해, 그 검사기가 그 문구로 막는가."""

    def setUp(self):
        """결함을 도출할 기준 문서 본문을 읽어 둔다."""
        self.clean = _CLEAN.read_text(encoding="utf-8")

    def test_도출된_결함이_각각_그_문구로_막힌다(self):
        """`DEFECTS` 를 순회하며 변환 적용 여부와 기대 판정을 **양방향**으로 본다."""
        for name, transform, checker, label, phrase in DEFECTS:
            with self.subTest(결함=name):
                broken = transform(self.clean)
                # 양방향: 변환이 실제로 적용됐는가. 적용 안 된 변환은 깨끗한
                # 문서를 그대로 통과시켜 **거짓 성공**이 된다.
                self.assertNotEqual(
                    self.clean, broken,
                    f"변환 '{name}' 이 아무것도 바꾸지 않았다 — 기준 문서의 문면이 "
                    "바뀌어 앵커가 낡았다. 이 테스트는 결함이 아니라 자기 자신을 고발한다")
                results = _judge(pl, broken)
                self.assertTrue(
                    _matches(results, checker, label, phrase),
                    f"'{name}' 을 심었는데 {checker} 가 {label} '{phrase}' 를 내지 "
                    f"않았다.\n실제 판정:\n"
                    + "\n".join(f"  {r['id']} {r['label']} — {r['message'][:70]}"
                                for r in results if r["label"] != pl.PASS))


class CheckerCoverageTest(unittest.TestCase):
    """선언한 검사기와 관측된 검사기가 같은가 (ADR-025 결정 3 의 둘째 방향)."""

    def test_모든_검사기에_결함_도출이_하나는_있다(self):
        """
        `CHECKERS` 에서 **도출**한다 — 검사기를 더하고 결함 도출을 안 더하면
        그 검사기의 **이름으로** 실패한다. 손 목록을 두지 않는 이유가 이것이다.
        """
        covered = {checker for _, _, checker, _, _ in DEFECTS}
        for checker in pl.CHECKERS:
            with self.subTest(checker=checker):
                self.assertIn(checker, covered,
                              f"{checker} 를 막는 결함 도출이 없다 — 판정이 관측되지 "
                              "않으므로 꺼져 있어도 아무도 모른다")

    def test_결함_도출이_없는_검사기를_가리키지_않는다(self):
        """반대 방향 — 지운 검사기를 가리키는 기대가 남아 있으면 조용히 통과한다."""
        for name, _, checker, _, _ in DEFECTS:
            with self.subTest(결함=name):
                self.assertIn(checker, pl.CHECKERS,
                              f"결함 '{name}' 이 없는 검사기 {checker} 를 가리킨다")

    def test_모든_조각_종류에_결함_도출이_하나는_있다(self):
        """
        **조각 종류마다** 결함 도출이 있는가 (ADR-026 결정 17).

        세 라운드의 차단은 전부 '규칙 없는 구역' 이었다. 구역 종류를 코드에서
        **도출**해 전수로 덮지 않으면, 다음에 종류가 하나 늘 때 같은 일이 난다 —
        `CHECKERS` 커버리지와 같은 모양이다.

        도메인을 바꾸는 수정(어느 텍스트를 세는가)은 라벨 변이(3층)가 **원리적으로
        못 본다**. 그래서 그 델타의 관측은 2층이 진다.

        **무엇을 세는가가 핵심이다.** 전 판은 도출된 문서에 *존재하는* 조각 종류를
        셌고, 기준 문서가 이미 네 종류를 전부 가지므로 어떤 결함 도출을 지워도
        통과했다 — 동어반복이었다 (F044 4차 SHOULD-1). 지금은 **기대한 판정이
        실제로 내려앉은 조각**을 센다. 그 구역의 규칙을 지우면 판정이 사라지고,
        사라지면 그 종류의 커버리지가 비어 **종류 이름으로** 실패한다.
        """
        clean = _CLEAN.read_text(encoding="utf-8")
        covered: dict = {}
        for name, transform, checker, label, phrase in DEFECTS:
            broken = transform(clean)
            # 조각 라벨 → 종류. 판정의 `target` 이 라벨을 달고 오므로 되짚을 수 있다.
            kind_of = {pl._segment_label(seg): _segment_kind(seg)
                       for seg in pl.PlanDoc(_CLEAN, broken).segments}
            for result in _judge(pl, broken):
                if not _matches([result], checker, label, phrase):
                    continue
                _, sep, where = result["target"].partition(" :: ")
                if sep and where in kind_of:
                    covered.setdefault(kind_of[where], set()).add(name)
        for kind in _SEGMENT_KINDS:
            with self.subTest(조각=kind):
                self.assertIn(kind, covered,
                              f"'{kind}' 조각에 **판정이 내려앉는** 결함 도출이 없다 — "
                              "그 구역의 규칙은 되돌려도 아무것도 실패하지 않는다. "
                              f"지금 덮인 것: { {k: sorted(v) for k, v in covered.items()} }")

    def test_모호_패턴_목록이_고정된다(self):
        """
        열거형 결함의 **종료 조건** (rubric R1 / ADR-026 결정 5).

        패턴이 늘거나 줄면 이 테스트가 **패턴 이름으로** 실패한다. 오탐 1건마다
        패턴을 더하는 라운드는 열지 않는다 — 라벨이 CONCERN 이라 오탐의 비용은
        차단이 아니라 소음이다.
        """
        self.assertEqual(
            ("빠르게", "빠른", "쾌적", "편리", "직관적", "자연스럽", "개선된", "향상된",
             "최적화", "혁신적", "사용자 친화", "만족도 향상", "대폭", "상당히", "많이",
             "seamless", "intuitive", "better", "faster"),
            pl._VAGUE_PATTERNS,
            "모호 패턴 목록이 바뀌었다 — 의도한 변경이면 이 기대도 같은 커밋에서 고친다")

    def test_문서가_인용한_검사기_이름이_전부_실재한다(self):
        """
        문서의 `PLAN-*` 토큰이 `CHECKERS` 의 부분집합인가.

        이름을 금지하면 예시를 못 쓰고, 금지하지 않으면 개명했을 때 문서만 남는다.
        그래서 금지 대신 **묶는다** — 벗어난 이름이 **그 이름으로** 실패한다
        (F044 리뷰 MUST-4: `--only PLAN-GONE` 으로 바꿔도 아무것도 실패하지 않았다).
        """
        docs = sorted(_HARNESS_ROOT.rglob("*.md")) + [_PLAN_LINT]
        docs = [p for p in docs if "__pycache__" not in p.parts]
        self.assertGreater(len(docs), 1, "문서를 0 건 읽었다 — 대상 0 은 통과가 아니다")
        pattern = re.compile(r"\bPLAN-[A-Z]+\b")
        for path in docs:
            for name in sorted(set(pattern.findall(path.read_text(encoding="utf-8")))):
                if path == Path(__file__) and name == "PLAN-NOPE":
                    continue  # 모르는 이름을 거부하는지 보는 음성 대조다
                with self.subTest(문서=path.name, 이름=name):
                    self.assertIn(name, pl.CHECKERS,
                                  f"{path.name} 가 없는 검사기 `{name}` 을 가리킨다 — "
                                  "개명했거나 오타다")

    def test_판정은_BLOCK_CONCERN_INFO_PASS_만_쓴다(self):
        """라벨 어휘가 개발 하네스 `lint.py` 와 같아야 판정을 옮겨 읽을 수 있다."""
        self.assertEqual({pl.BLOCK, pl.CONCERN, pl.INFO, pl.PASS}, set(pl._ORDER))


class FailClosedTest(unittest.TestCase):
    """'읽지 못했다'(모름)를 '0 건이다'(사실)로 읽지 않는가 — 이 파일의 존재 이유."""

    def test_내용이_있는데_아무것도_못_읽으면_BLOCK(self):
        """빈 문서가 아니라 **형식을 못 읽은 문서**로 보고되는가."""
        text = "---\nstatus: review\n---\n\n# 제품 brief: 형식이 다른 문서\n\n요구사항이 많다.\n"
        results = _judge(pl, text)
        self.assertTrue(_matches(results, "PLAN-PARSE", pl.BLOCK, "형식을 못 읽은 문서"),
                        "형식을 통째로 못 읽은 문서가 '빈 문서' 로 통과했다")

    def test_빈_문서는_형식_오류가_아니다(self):
        """음성 대조 — 정말 비어 있는 것까지 '못 읽었다' 로 몰면 새 문서를 못 만든다."""
        results = _judge(pl, "")
        self.assertFalse(_matches(results, "PLAN-PARSE", pl.BLOCK, "형식을 못 읽은 문서"),
                         "빈 문서를 '형식을 못 읽음' 으로 보고했다 — 모름과 사실이 "
                         "반대로 뒤집혔다")

    def test_지목한_대상이_없으면_exit_2(self):
        """
        `--target` 이 가리키는 파일이 없으면 exit 0 이 아니다 (rubric P3).

        이름이 중요하다 — 첫 판은 이 테스트를 `대상_0_건은_통과가_아니다` 라 불렀는데
        실제로는 `unreadable` 분기만 탔고, 이름이 가리키던 `if not paths` 분기는
        **어느 테스트도 지나지 않았다** (F044 리뷰 MUST-3). 기본 스캔이 0 건인
        경우는 아래 `DefaultScanTest` 가 본다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            args = pl._build_parser().parse_args(
                ["check", "--target", str(Path(tmp) / "없는문서.md"), "--strict"])
            self.assertEqual(2, args.func(args), "읽지 못한 대상을 '깨끗하다' 로 보고했다")

    def test_읽다_실패하면_exit_2(self):
        """디코드 불가 파일을 트레이스백으로 터뜨리지 않고 '판정 불가'(2)로 돌린다."""
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "깨진.md"
            broken.write_bytes(b"---\nstatus: review\n---\n\xff\xfe\x00invalid")
            args = pl._build_parser().parse_args(
                ["check", "--target", str(broken), "--strict"])
            self.assertEqual(2, args.func(args),
                             "읽기 실패가 exit 2 가 아니다 — 1 이면 'BLOCK 이다' 로, "
                             "트레이스백이면 '판정하지 못했다' 가 아니라 사고로 읽힌다")

    def test_모르는_검사기를_조용히_무시하지_않는다(self):
        """`--only` 에 모르는 이름을 주면 exit 2 — '지정한 것만 돌렸다' 로 끝내지 않는다."""
        args = pl._build_parser().parse_args(
            ["check", "--target", str(_CLEAN), "--only", "PLAN-NOPE"])
        self.assertEqual(2, args.func(args),
                         "모르는 검사기 이름을 받고도 '지정한 것만 돌렸다' 로 끝냈다")

    def test_strict_는_BLOCK_에서_exit_1(self):
        """게이트가 실제로 막는가 — 배선이 이 종료 코드를 읽는다."""
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.md"
            broken.write_text(DEFECTS[0][1](_CLEAN.read_text(encoding="utf-8")),
                              encoding="utf-8")
            args = pl._build_parser().parse_args(
                ["check", "--target", str(broken), "--strict"])
            self.assertEqual(1, args.func(args))

    def test_문서가_인용한_명령이_전부_파싱된다(self):
        """
        문서가 가르치는 명령이 실제로 실행되는가.

        `lint.py` 쪽에서 ADR-004 가 가르친 명령 둘이 `exit 2` 였던 것과 같은
        결함을 여기서 미리 막는다. 파서만 태우므로 부수효과가 없다.
        """
        docs = [_PLAN_LINT, _HARNESS_ROOT / "CLAUDE.md",
                _HARNESS_ROOT / ".claude" / "commands" / "plan-check.md",
                _HARNESS_ROOT / ".claude" / "rubrics" / "plan-review.md",
                _HARNESS_ROOT / "docs" / "product" / "README.md"]
        # **호출 표식**(`python3`)으로 좁힌다. 서식(백틱·펜스)으로 좁히면 인용부
        # 바깥의 명령을 통째로 놓친다 — 전 라운드에 그렇게 좁혔다가 반례 둘이
        # 다 살아남았다. 반대로 안 좁히면 docstring 의 산문까지 명령으로 읽는다.
        pattern = re.compile(r"python3\s+\S*plan_lint\.py\s+([^`#|)\n]*)")
        seen = 0
        for path in docs:
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                for found in pattern.finditer(line):
                    argv = found.group(1).split()
                    if not argv or argv[0].startswith("-"):
                        continue
                    seen += 1
                    with self.subTest(문서=path.name, 명령=" ".join(argv)):
                        try:
                            pl._build_parser().parse_args(argv)
                        except SystemExit as exc:
                            self.fail(f"`plan_lint.py {' '.join(argv)}` 가 "
                                      f"exit {exc.code} 로 거부된다")
        self.assertGreater(seen, 0, "인용된 명령을 0 건 추출했다 — 추출기가 "
                                    "고장 났는지 확인한다 (대상 0 은 통과가 아니다)")


class DefaultScanTest(unittest.TestCase):
    """
    **기본 스캔 범위**를 본다 — `--target` 없이 부를 때 무엇을 보는가.

    이 조항들은 변이 관측이 덮지 못한다. `_issue(…, BLOCK, …)` 가 아니라
    `return 2` · `print(...)` · glob 이라, 되돌려도 아무 기대가 깨지지 않았다
    (F044 리뷰 MUST-3 의 생존 변이 여섯 중 넷이 여기였다).
    """

    def _harness(self, tmp: str, briefs: dict):
        """임시 하네스 트리를 짓고 거기서 모듈을 적재한다 (`parents[2]` 깊이 유지)."""
        root = Path(tmp) / "h"
        (root / ".claude" / "bin").mkdir(parents=True)
        (root / "docs" / "product").mkdir(parents=True)
        target = root / ".claude" / "bin" / "plan_lint.py"
        target.write_text(_PLAN_LINT.read_text(encoding="utf-8"), encoding="utf-8")
        for name, text in briefs.items():
            (root / "docs" / "product" / name).write_text(text, encoding="utf-8")
        return _load(target)

    def test_기본_대상이_0_건이면_exit_2(self):
        """`docs/product/` 가 비면 '깨끗하다' 가 아니라 '볼 것이 없었다' 다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._harness(tmp, {"README.md": "# 템플릿\n"})
            args = module._build_parser().parse_args(["check", "--strict"])
            self.assertEqual(2, args.func(args),
                             "기본 스캔이 0 건인데 exit 0/1 이다 — 대상 없음을 "
                             "통과로 읽으면 게이트가 조용히 꺼진다")

    def test_README_는_대상이_아니고_brief_가_아닌_문서도_대상이다(self):
        """
        `targets` 가 보는 집합을 고정한다.

        `*-brief.md` 로 좁히면 `voice-roadmap.md` 같은 문서가 검사기 눈에는
        보이는데 배선 조건에는 안 걸린다 — 그 어긋남이 MUST-2 였다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            module = self._harness(tmp, {
                "README.md": "# 템플릿\n",
                "voice-retry-brief.md": _CLEAN.read_text(encoding="utf-8"),
                "voice-roadmap.md": _CLEAN.read_text(encoding="utf-8"),
            })
            names = sorted(p.name for p in module._targets(None))
            self.assertEqual(["voice-retry-brief.md", "voice-roadmap.md"], names)

    def test_targets_는_0_건에서_exit_2_1_건_이상에서_exit_0(self):
        """배선이 이 종료 코드로 조건을 판정한다 — 둘이 갈리면 창이 열린다."""
        with tempfile.TemporaryDirectory() as tmp:
            empty = self._harness(tmp, {"README.md": "# 템플릿\n"})
            args = empty._build_parser().parse_args(["targets"])
            self.assertEqual(2, args.func(args))
        with tempfile.TemporaryDirectory() as tmp:
            filled = self._harness(tmp, {"x-brief.md": _CLEAN.read_text(encoding="utf-8")})
            args = filled._build_parser().parse_args(["targets"])
            self.assertEqual(0, args.func(args))

    def test_범위_줄을_반드시_출력한다(self):
        """
        `0 BLOCK` 이 '깨끗하다' 인지 '안 봤다' 인지 독자가 구별할 수 있어야 한다.

        `print(_scope_line(docs))` 를 지우는 변이가 생존했었다 (MUST-3).
        """
        buf = io.StringIO()
        args = pl._build_parser().parse_args(["check", "--target", str(_CLEAN)])
        with contextlib.redirect_stdout(buf):
            args.func(args)
        self.assertIn("범위:", buf.getvalue(),
                      "범위 줄이 출력되지 않았다 — 무엇을 보았는지 없이는 초록을 읽을 수 없다")

    def test_여러_문서를_전부_검사한다(self):
        """첫 문서만 보고 끝내면 나머지는 아무도 안 본다."""
        broken = DEFECTS[0][1](_CLEAN.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            module = self._harness(tmp, {
                "a-brief.md": _CLEAN.read_text(encoding="utf-8"),
                "z-brief.md": broken,
            })
            args = module._build_parser().parse_args(["check", "--strict"])
            self.assertEqual(1, args.func(args),
                             "뒤 문서의 BLOCK 을 보지 못했다 — 첫 문서만 검사하고 있다")


class WiringTest(unittest.TestCase):
    """
    배선이 **검사기에서 조건을 도출**하는가 (ADR-026 결정 12 / 리뷰 MUST-2).

    대상 집합도 **도출한다** (결정 18). 손 목록을 두면 그것이 네 번째 손 목록이
    되고, 사본 하나가 이동해도 조용히 초록이 된다. 리포가 이미 소유한
    레지스트리(`lint.py` 의 변형 루트 × 루트별 git 추적 파일)에서 꺼낸다 —
    `deprecated/` 와 미추적 산출물(`_f041check/`)이 자동으로 빠지고,
    **0 루트가 곧 단독 배포**라 skip 조건이 선언이 아니라 파생이 된다.
    """

    @staticmethod
    def _handoff_copies() -> tuple:
        """
        `lint.py` 의 루트 선정 × 루트별 추적 파일에서 handoff 사본을 도출한다.

        **루트 집합을 함께** 돌려준다. '몇 건이어야 하는가' 를 숫자로 적으면
        배치마다 답이 달라 낡는다 — 메타 리포는 MAIN + 활성 변형이고, 템플릿
        트리를 안 가져가는 다운스트림은 MAIN 하나다. 기대를 배치에서 꺼내면
        두 배치가 **같은 규칙**을 받는다 (F044 4차 SHOULD-2).
        """
        repo = (_HARNESS_ROOT / "..").resolve()
        lint = repo / ".claude" / "bin" / "lint.py"
        if not lint.is_file():
            return {}, []
        module = _load(lint)
        roots = module._co_roots()
        found = []
        for label, root in roots.items():
            for rel in module._co_tracked(root):
                if rel.endswith("commands/handoff.md"):
                    found.append((label, root / rel))
        return roots, found

    def test_handoff_는_자기_glob_을_쓰지_않고_targets_에_묻는다(self):
        """배선 사본 **전부**가 조건을 검사기에 묻고 종료 코드를 세 갈래로 읽는가."""
        _roots, copies = self._handoff_copies()
        if not copies:
            self.skipTest("개발 하네스 밖 — 단독 배포된 planning-harness 다")
        for label, path in copies:
            # **코드 펜스 안**만 본다. 펜스 밖 산문은 '왜 그 glob 을 더 이상 쓰지
            # 않는지' 를 설명하며 그 문자열을 인용한다.
            fences = "\n".join(re.findall(r"^```(?:bash)?\n(.*?)^```",
                                          path.read_text(encoding="utf-8"),
                                          re.MULTILINE | re.DOTALL))
            with self.subTest(사본=f"{label}:{path.name}"):
                self.assertIn("plan_lint.py targets", fences,
                              "배선이 조건을 검사기에 묻지 않는다 — 여기서 glob 을 "
                              "따로 쓰면 검사기의 대상과 갈린다")
                self.assertNotIn("*-brief.md", fences,
                                 "배선이 자기 glob 을 들고 있다 (MUST-2 의 그 형태)")
                # 세 갈래 — 0 이 아닌 것을 전부 '문서 없음' 으로 읽으면
                # **검사기를 망가뜨린 커밋이 곧 게이트를 끈다** (MUST-1)
                self.assertRegex(fences, r"case \$\? in",
                                 "targets 의 종료 코드를 세 갈래로 읽지 않는다")
                self.assertIn("검사기 자체가 고장", fences,
                              "'그 외' 갈래가 없다 — 고장이 건너뜀으로 둔갑한다")
                # 테스트 호출이 조건 **밖**이어야 한다
                before_case = fences.split("case $? in")[0]
                self.assertIn("unittest discover -s tests", before_case,
                              "검사기의 관측이 '문서가 있는가' 조건 안에 있다")

    def test_도출된_사본이_배치의_루트_전부를_덮는다(self):
        """
        도출이 실제 트리를 덮는가 — '대상 0' 을 조용한 성공으로 읽지 않는다.

        기대는 **루트 선정에서 꺼낸다**. 전 판은 `>= 2` 라는 숫자를 적어 뒀고,
        그래서 템플릿 트리 없이 하네스 한 벌만 가져간 다운스트림(루트 = MAIN
        하나)에서 거짓 실패했다 (F044 4차 SHOULD-2). 배선이 빠진 변형은 여전히
        **그 변형 이름으로** 걸린다 — 느슨해진 것이 아니라 배치를 따라간다.
        """
        roots, copies = self._handoff_copies()
        if not copies:
            self.skipTest("개발 하네스 밖 — 단독 배포된 planning-harness 다")
        self.assertIn("MAIN", roots, "메인 루트를 도출하지 못했다")
        self.assertEqual(
            sorted(roots), sorted({label for label, _ in copies}),
            "배선 사본이 없는 루트가 있다 — 그 변형의 handoff 는 기획 게이트를 "
            "부르지 않으므로, 그 변형을 가져간 다운스트림에서만 조용히 꺼진다")
        for _label, path in copies:
            self.assertNotIn("_f041check", str(path),
                             "미추적 산출물이 도출에 섞였다 — git 추적을 안 보고 있다")


# ---------------------------------------------------------------------------
# 3층 — 변이 관측
# ---------------------------------------------------------------------------

class MutationObservationTest(unittest.TestCase):
    """
    판정을 하나씩 **낮춰 보고**, 낮춘 것을 알아채는 기대가 있는지 본다.

    변이는 손으로 고르지 않는다 — `_issue(checker, BLOCK, …)` 호출의 `BLOCK` 을
    차례로 `INFO` 로 바꾼다. 판정 지점이 늘면 변이도 자동으로 는다.
    `tests/mutation_guard.py` 가 `lint.py` 전용이라 여기서 자립적으로 한다.
    """

    #: BLOCK 을 내는 **두 가지 문법**. 하나만 보면 다른 쪽이 통째로 안 보인다 —
    #: 첫 판에 삼항(`label = BLOCK if strict else …`)을 빠뜨려 `미측정` 판정이
    #: 변이 대상에서 빠졌다.
    #: 가로 공백만 쓴다 — `\s+` 는 개행을 포함해서 `label = BLOCK` 다음 **줄**이
    #: `if` 로 시작하면 그것까지 변이 지점으로 잡고, 그 변이는 아무 기대도 깨지
    #: 않아 **거짓 생존**으로 보고된다 (F044 리뷰 실측 `#26 ~603행`).
    _BLOCK_FORMS = (
        re.compile(r"_issue\(\s*checker,\s*BLOCK"),   # 직접 호출
        re.compile(r"\bBLOCK(?=[ \t]+if[ \t])"),      # 삼항으로 고르는 라벨
    )

    def _spots(self, source: str) -> list:
        """
        소스에서 `BLOCK` 리터럴의 위치를 **도출**한다 (손으로 고르지 않는다).

        두 문법 모두 매치가 `BLOCK` 으로 끝나므로 끝에서 역산한다 — 첫 판에 둔
        `else: match.start()` 분기는 도달 불가한 죽은 코드였다.
        """
        spots = {match.end() - len("BLOCK")
                 for pattern in self._BLOCK_FORMS
                 for match in pattern.finditer(source)}
        return sorted(spots)

    @staticmethod
    def _expectations(module, clean: str) -> list:
        """BLOCK 기대 중 **만족되지 않는** 것들의 이름."""
        return [name for name, transform, checker, label, phrase in DEFECTS
                if label == pl.BLOCK
                and not _matches(_judge(module, transform(clean)), checker, label, phrase)]

    def test_모든_BLOCK_판정이_기대에_걸린다(self):
        """판정을 하나씩 INFO 로 낮추고, 알아채는 기대가 없으면 그 행으로 실패한다."""
        source = _PLAN_LINT.read_text(encoding="utf-8")
        clean = _CLEAN.read_text(encoding="utf-8")
        spots = self._spots(source)
        self.assertGreater(len(spots), 0,
                           "변이 대상을 0 건 찾았다 — 추출 정규식이 코드와 어긋났다. "
                           "'대상 0' 은 '생존 0' 이 아니다")

        survivors = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def _build(index: int, text: str):
                """
                변이마다 **다른 경로**에 쓴다.

                같은 경로에 같은 크기로 덮어쓰면 `SourceFileLoader` 가
                `(mtime, size)` 로 `__pycache__` 를 재사용해, 둘째 변이부터
                **첫 변이의 바이트코드가 실행된다**. 첫 판이 그래서 25개 변이
                전부를 '죽음' 으로 잘못 보고했다 — `parents[2]` 깊이는 유지한다.
                """
                target = root / f"m{index}" / ".claude" / "bin" / "plan_lint.py"
                target.parent.mkdir(parents=True)
                target.write_text(text, encoding="utf-8")
                return _load(target)

            # 기준선: 변이 전 모듈이 **모든** 기대를 만족하는가.
            # 하나라도 실패하면 그 기대가 모든 변이를 '죽음' 으로 잘못 처리해
            # 가드 전체가 공회전한다 (첫 판의 실제 실패 모양).
            unmet = self._expectations(_build(-1, source), clean)
            self.assertEqual(
                [], unmet,
                "변이하지 않은 모듈에서 이미 충족되지 않는 BLOCK 기대가 있다 — "
                f"이 기대가 모든 변이를 거짓으로 죽인다: {unmet}")

            for index, spot in enumerate(spots):
                module = _build(index, source[:spot] + "INFO" + source[spot + len("BLOCK"):])
                if not self._expectations(module, clean):
                    survivors.append((index, source[:spot].count("\n") + 1))

        self.assertEqual(
            [], survivors,
            f"BLOCK 판정 {len(spots)}건 중 아래를 INFO 로 낮췄는데 알아채는 기대가 "
            "없다 — 그 판정은 꺼져 있어도 아무도 모른다:\n"
            + "\n".join(f"  #{i} ~{ln}행" for i, ln in survivors))


if __name__ == "__main__":
    unittest.main(verbosity=2)
