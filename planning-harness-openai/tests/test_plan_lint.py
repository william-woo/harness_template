#!/usr/bin/env python3
"""
test_plan_lint.py — `plan_lint.py` 의 판정이 **관측되는지** 확인한다.

세 층으로 되어 있고, 각 층이 다른 실패 모양을 잡는다:

    1. 기준선      깨끗한 문서가 0 BLOCK 인가 (거짓 차단을 잡는다)
    2. 결함 도출   기준 문서에서 **결함 하나씩을 도출**해 그 검사기가 그 문구로
                   막는가 (거짓 통과를 잡는다)
    3. 변이 관측   `plan_lint.py` 의 판정 라벨을 하나씩 **한 단계 낮춰** 보고,
                   **낮춘 것을 알아채는 기대가 있는가** (관측되지 않는 판정을 잡는다).
                   판정 자리는 `_issue` 호출에서 **AST 로 도출**한다 — 토큰을 정규식으로
                   뽑던 판은 `_issue(checker, "BLOCK", …)` 같은 형태를 통째로 놓쳤다

3층이 이 파일의 핵심이다. 1·2층만 있으면 "지금 초록" 과 "아무것도 보지 않음" 이
구별되지 않는다 — 메인 하네스의 `tests/mutation_guard.py` 가 하는 일을, 그 도구가
`lint.py` 전용(`_LINT_REL` 하드코딩)이라 여기서 자립적으로 한다 (ADR-026 결정 9).

결함 fixture 를 **파일로 손수 두지 않는다.** 손 목록은 기준 문서가 바뀌면 조용히
낡는다 — 그래서 기준 문서 하나에서 도출하고, 도출이 실제로 적용됐는지를 **양방향으로**
확인한다 (적용 안 된 변환은 깨끗한 문서를 그대로 통과시켜 거짓 성공이 된다).

    python3 -m unittest discover -s planning-harness/tests -v
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import re
import subprocess
import tempfile
import unittest
from pathlib import Path, PurePosixPath

_TESTS_DIR = Path(__file__).resolve().parent
_HARNESS_ROOT = _TESTS_DIR.parent


def _config_dir(root: Path) -> Path:
    """하네스 설정 디렉토리를 **도출한다** — 호스트마다 이름이 다르다.

    `.claude/`(Claude Code) · `.codex/`(Codex) 처럼 **점으로 시작하는 디렉토리**에
    산다는 규약만 쓰고 이름 목록은 적지 않는다 (`_is_wiring_copy` 와 같은 규약).
    포트가 늘어도 이 함수는 그대로고, 그래서 이 파일이 **포트마다 바이트 동일**로
    남는다 — 검사기의 관측이 사본마다 갈리면 한쪽은 관측되지 않는다.

    고르는 기준은 `bin/plan_lint.py` 를 품었는가다. 0 개면 하네스가 아니고 2 개면
    어느 것이 이 트리의 검사기인지 알 수 없다 — 둘 다 **즉시 실패**시킨다.
    조용히 하나를 고르면 나머지 사본은 아무도 안 보는 채로 남는다.
    """
    found = sorted(d for d in root.iterdir()
                   if d.name.startswith(".")
                   and (d / "bin" / "plan_lint.py").is_file())
    if len(found) != 1:
        raise RuntimeError(
            f"하네스 설정 디렉토리가 하나여야 하는데 {len(found)}개다 "
            f"({[d.name for d in found]}) — 트리: {root}")
    return found[0]


_CFG = _config_dir(_HARNESS_ROOT)
_PLAN_LINT = _CFG / "bin" / "plan_lint.py"
_CLEAN = _TESTS_DIR / "fixtures" / "clean-brief.md"

# 문서가 **가르치는 명령**을 뽑는 술어. 여기 하나다 — 쓰는 쪽과 그 폭을 지키는
# 쪽이 같은 것을 봐야 한쪽만 고쳐지는 일이 없다 (`_is_wiring_copy` 와 같은 이유).
#
# **호출 표식**(`python3`)으로 좁힌다. 서식(백틱·펜스)으로 좁히면 인용부 바깥의
# 명령을 통째로 놓친다 — 전 라운드에 그렇게 좁혔다가 반례 둘이 다 살아남았다.
# 반대로 안 좁히면 docstring 의 산문까지 명령으로 읽는다.
#
# 끝나는 자리는 **셸 메타문자**다. argv 가 아니라 셸의 몫이기 때문이다 (`|` 만
# 끊던 판은 `targets > /dev/null 2>&1` 과 `case` 블록의 `check --strict ;;` 를
# argv 로 읽어 **옳은 문서를 막았다** — 종료 코드를 세 갈래로 읽으라고 가르치는
# 문서가 정확히 그 모양이다).
_CMD_IN_DOC = re.compile(r"python3\s+\S*plan_lint\.py\s+([^`#|)>;&\n]*)")


def _load(path: Path):
    """하네스 설정 디렉토리는 점으로 시작해 패키지가 못 되므로 경로로 직접 적재한다."""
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
     "PLAN-MET", pl.BLOCK, "날짜로 읽을 수 없다"),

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
    #   exit 1 은 그대로다 — 종료 코드만 보면 구별되지 않는 결함이라 기대를
    #   **문구**로 적는다(그 문구는 되돌렸을 때 문서 어디에서도 살아남지 못한다).
    #   어느 **조각**에서 울렸는지는 `CheckerCoverageTest` 가 판정의 `target` 에서
    #   따로 도출한다. 라벨 변이(3층)는 어느 텍스트를 세는지를 원리적으로 못 보므로
    #   이 델타의 관측은 2층이 진다 (ADR-026 결정 17).
    ("상쇄_4절_안_미판독과_절_밖_정상_지표",
     lambda text: text
     .replace("| M2 | 재시도 후 미완료율",
              "| M3x | ID 가 어긋난 행 | 높음 | 낮춘다 |  | 분기 내 |\n"
              "| M2 | 재시도 후 미완료율", 1)
     .replace("## 3. 요구사항",
              "| M9 | 절 밖인데 형식은 올바른 지표 | 1% | 2% | 대시보드 X | 2027-01-01 |\n"
              "|---|---|---|---|---|---|\n\n## 3. 요구사항", 1),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F044 5차 MUST-2 — **헤더 자리**의 어긋난 지표 행. 구분선 바로 윗줄을 무조건
    #   빼던 탓에, 4절에 둘째 표를 두고 그 헤더 자리에 적으면 전수 검사를 통째로
    #   피할 수 있었다 (`0 BLOCK`, exit 0). `_metric_header` 는 첫 표만 보므로
    #   둘째 표의 헤더 자리는 **규칙 없는 구역**이었다.
    ("헤더자리_4절_둘째표",
     _sub("## 5. 범위",
          "### 보조 지표\n\n| M3x | 완료까지 걸린 시간 | 높음 | 낮춘다 |  | 분기 내 |\n"
          "|---|---|---|---|---|---|\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    ("헤더자리_4절_밖",
     _sub("## 3. 요구사항",
          "| M3x | 완료까지 걸린 시간 | 높음 | 낮춘다 |  | 분기 내 |\n"
          "|---|---|---|---|---|---|\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F044 5차 SHOULD-2 — 접두를 좁히며 들어온 **새 상쇄**. `looks` 는 아는 접두만
    #   세는데 `read` 가 모든 접두를 세면, 모르는 접두의 정식 노드 하나가 하이픈
    #   헤딩 하나를 지운다. X9 를 고치면 R4 의 판정이 "다시 나타나는" 모양이었다.
    ("상쇄_하이픈_헤딩과_모르는_접두_정식노드",
     _sub("## 3. 요구사항",
          "### R4 - 하이픈 헤딩\n\n### X9 — 모르는 접두의 정식 노드\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    # ↓ F044 5차 SHOULD-1 — (조각 종류 × 규칙) 쌍의 **빈칸**을 메운다.
    #   아래 넷이 없으면 "지표 규칙을 번호 없는 조각에만 적용" 류의 도메인 변이가
    #   살아남는다 — 다른 판정이 그 조각을 대신 덮어 주기 때문이다.
    ("노드절_안의_어긋난_지표행",
     _sub("### R1 —", "| M3x | 절에 섞인 어긋난 지표 | 높음 | 낮춘다 |  | 분기 내 |\n\n### R1 —"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    ("노드절_안의_올바른_지표행",
     _sub("### R1 —", "| M9 | 절 밖 지표 | 1% | 2% | 대시보드 X | 2027-01-01 |\n\n### R1 —"),
     "PLAN-PARSE", pl.BLOCK, "4절 밖에 있다"),

    ("지표절_안의_하이픈_헤딩",
     _sub("## 5. 범위", "### R8 - 4절 안의 하이픈 헤딩\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    ("지표절_안의_올바른_노드",
     _sub("## 5. 범위", "### R8 — 4절 안의 올바른 노드\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "가 제 절 밖에 있다"),

    ("그밖의번호절_안의_올바른_노드",
     _sub("## 3. 요구사항", "### R8 — 2절 안의 올바른 노드\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "가 제 절 밖에 있다"),

    ("번호없는_구역의_올바른_지표행",
     lambda text: text + "\n## 부록\n\n| M9 | 부록의 올바른 지표 | 1% | 2% | 대시보드 X | 2027-01-01 |\n",
     "PLAN-PARSE", pl.BLOCK, "4절 밖에 있다"),

    # ↓ F044 6차 MUST-1 — **'전수' 규칙이 무관측**이었다. 노드절·4절이 다른 조각과
    #   다른 점은 "보이든 안 보이든 전부" 인데, 결함 도출의 입력이 전부 **보이는**
    #   형태(`### R4 -` · `| M3x |`)였다. 그래서 전수를 '보인다' 로 되돌려도 —
    #   `_HEADING_RE` → `_NODE_LIKE_RE`, `counted` 를 `_METRIC_LIKE_RE` 로 한 번 더
    #   거르기, 들여쓰기 허용 제거 — 셋 다 **28 OK** 였다.
    #   아래 셋은 **보이지 않는** 입력이다. 전수 규칙만이 잡는다.
    ("노드절_안의_자유_소제목",
     _sub("### R1 —", "### 메모\n\n### R1 —"),
     "PLAN-PARSE", pl.BLOCK, "헤딩은 노드 전용이다"),

    ("노드절_안의_들여쓴_소제목",
     _sub("### R1 —", "   ### 메모\n\n### R1 —"),
     "PLAN-PARSE", pl.BLOCK, "헤딩은 노드 전용이다"),

    # 기대 문구에 **샘플 조각**을 묶는다 — 판정이 어느 줄인지 지목하는 동작이
    #   무관측이면 `_samples` 를 통째로 비워도 스위트가 통과한다 (8차 SHOULD-2).
    #   입력을 **들여쓴다**: 선두 공백까지 기대에 넣어야 `_visible` 의 `rstrip` 이
    #   `strip` 으로 되돌아가는 것을 본다 (9차 SHOULD-2). 들여쓰기를 지우면
    #   `  | M3 | … |` 이 멀쩡한 `| M3 | … |` 로 찍혀 원인이 가려진다.
    ("4절_표_안의_비지표_행",
     _sub("| M2 | 재시도", "  | 약어 | 뜻 | 설명 | 비고 | 출처 | 기한 |\n| M2 | 재시도"),
     "PLAN-PARSE", pl.BLOCK, "(예:   | 약어 | 뜻 |"),

    # 제어문자는 **중화**돼야 한다 — 입력을 출력에 싣는 자리다 (9차 SHOULD-2).
    #   중화를 빼면 샘플에 ESC 가 그대로 실려 터미널이 그것을 해석한다.
    ("4절_제어문자가_든_행",
     _sub("| M2 | 재시도", "| M3\x1b[2J | 제어문자 | 높음 | 낮춘다 |  | 분기 내 |\n| M2 | 재시도"),
     "PLAN-PARSE", pl.BLOCK, r"M3\x1b[2J"),

    # ↓ F044 6차 MUST-2 — 마크다운 표의 행은 줄머리 `|` 를 **요구하지 않는다**
    #   (`M3x | … |` 도 `<td>` 로 렌더된다). 줄머리 `|` 인 줄만 세면 읽는 쪽과
    #   세는 쪽이 **함께** 못 봐서 `0 BLOCK / exit 0` 이었다 — 5차 MUST-2 와 같은
    #   모양이고, 렌더 결과로는 작성자가 알아챌 수 없다는 점까지 같다.
    ("4절_표의_선두_파이프_없는_행",
     _sub("| M2 | 재시도", "M3x | 어긋난 지표 | 높음 | 낮춘다 |  | 분기 내 |\n| M2 | 재시도"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F044 6차 SHOULD-1 — 헤더 면제가 만든 **새 상쇄**. 둘째 표 헤더를
    #   `| M3 | 지표 | 현재값 | … |` 로 쓰면 그 행이 `read` 에는 들고 `counted` 에서는
    #   빠져, 아래 어긋난 행의 미판독이 **0 건**이 됐다 (헤더를 `| ID | … |` 로
    #   쓰면 1 건). 5차 SHOULD-2 와 같은 급의 도메인 어긋남이다.
    ("4절_둘째표_헤더가_지표로도_읽히는_행",
     _sub("## 5. 범위",
          "| M3 | 지표 | 현재값 | 목표값 | 측정수단 | 기한 |\n"
          "|---|---|---|---|---|---|\n"
          "| M3x | 어긋난 지표 | 높음 | 낮춘다 |  | 분기 내 |\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F044 7차 MUST-1 — 행 판별 합집합의 **②항**(줄머리 `|`)이 무관측이었다.
    #   6차에 ①(표 블록 소속)을 더하면서, 기존 결함 입력이 전부 ①에도 걸리게 됐다.
    #   그래서 ②를 통째로 지워도 29 OK 였다 — 넓히는 수정이 **먼저 있던 항**의
    #   관측을 가려 버린 것이고, 결정 17 이 말하는 "도메인을 바꾸는 수정" 이다.
    #   ②가 없으면 구분선 없는 문단의 지표 행이 표가 아니게 되어 빠져나간다.
    ("4절_구분선_없는_블록의_지표행",
     _sub("## 5. 범위",
          "| M3x | 구분선 없는 블록의 어긋난 행 | 높음 | 낮춘다 |  | 분기 내 |\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F044 8차 MUST-1 — 표의 시작점을 정하는 `첫 구분선 - 1` 의 **두 경계**가
    #   무관측이었다. 7차는 넓히는 쪽(블록 전체)만 변이로 걸었고 좁히는 쪽은 안 걸었다.
    #   7차 MUST-1 과 같은 모양이다 — 한쪽 방향만 재면 반대쪽이 조용히 열린다.
    ("4절_둘째표_헤더자리의_선두_파이프_없는_행",
     _sub("## 5. 범위",
          "M3x | 헤더 자리인데 줄머리 파이프가 없다 | 높음 | 낮춘다 |  | 분기 내 |\n"
          "|---|---|---|---|---|---|\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # `min` 이 `max` 가 되면 **둘째 구분선 앞**의 줄머리 파이프 없는 행이 통째로
    #   빠진다. 기존 표에 **빈 줄 없이 붙여야** 한 블록이 된다 — 떼어 놓으면
    #   블록이 둘로 갈려 다른 경로를 탄다.
    ("4절_구분선_둘_사이의_선두_파이프_없는_행",
     _sub("| 2027-06-30 |\n\n## 5. 범위",
          "| 2027-06-30 |\n"
          "M3x | 구분선 둘 사이의 어긋난 행 | 높음 | 낮춘다 |  | 분기 내 |\n"
          "| M3 | 정상 지표 | 1% | 2% | 대시보드 X | 2027-01-01 |\n"
          "|---|---|---|---|---|---|\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F044 7차 SHOULD-1 — 구분선 판별의 `-` 요구가 무관측이었다. 빼면 빈 행
    #   `| | | | | | |` 이 구분선이 되어 **윗줄이 헤더 자리로 면제**를 받는다.
    #   아래 둘은 현행에서 평범한 행 둘(읽히지 않음)이고, 변이 아래서는 0 건이다.
    ("4절_빈_행_위의_헤더_꼴_행",
     _sub("## 5. 범위",
          "| 비고 | 지표 | 현재값 | 목표값 | 측정수단 | 기한 |\n"
          "| | | | | | |\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F044 6차 SHOULD-2 — `_is_exempt_header` 의 **순서** 엄격함이 무관측이었다.
    #   `sorted()` 로 바꿔도 28 OK 였고, 그러면 열 순서를 바꾼 둘째 표 헤더가 면제를
    #   받아 현재값과 목표값이 뒤바뀐 채 통과한다 (`_metric_header` 는 첫 표만 본다).
    ("4절_둘째표_열순서_바뀜",
     _sub("## 5. 범위",
          "| ID | 목표값 | 현재값 | 지표 | 측정수단 | 기한 |\n"
          "|---|---|---|---|---|---|\n"
          "| M3 | 2% | 1% | 무언가 | 대시보드 X | 2027-01-01 |\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # ↓ F045 AC2 — **형식만 보는 자리**. 아래 넷은 전부 '형식은 맞는데 뜻이 비었다' 로,
    #   코드로 닫기로 한 것들이다. 무엇을 코드로 닫고 무엇을 판정자에게 남겼는지는
    #   rubric 의 '형식만 보는 자리' 표에 사유와 함께 등재돼 있다.
    ("근거라는_글자만_있는_해소",            # (ㄱ)
     _sub("- 상태: 해소(근거: 오프라인 평가에서 3분류 정확도 0.87 — 측정 노트 ASR-EVAL-11)",
          "- 상태: 해소 — 근거 없음"),
     "PLAN-ASSUME", pl.BLOCK, "근거가 없다"),

    ("기한이_달력에_없는_날짜",              # (ㄴ)
     _sub("| 2027-06-30 |", "| 9999-99-99 |"),
     "PLAN-MET", pl.BLOCK, "날짜로 읽을 수 없다"),

    ("frontmatter_키_중복",                 # (ㄷ) — 뒤가 이겨 엄격도가 내려간다
     _sub("status: review", "status: agreed\nstatus: draft"),
     "PLAN-PARSE", pl.BLOCK, "`status` 가 두 번 이상"),

    # ↓ F045 AC1 — **헤더를 못 찾은 것**을 '열 이름이 맞다' 로 읽지 않는다.
    #   전 판은 헤더 줄을 지워도(구분선을 함께 지워도) `0 BLOCK` 이었고 지표는
    #   정상 판독됐다 — 모름을 0 으로 읽는 그 모양이다.
    ("4절_헤더_줄_없음",
     _drop_line("| ID | 지표 | 현재값 | 목표값 | 측정수단 | 기한 |"),
     "PLAN-PARSE", pl.BLOCK, "헤더 줄을 찾지 못했다"),

    ("4절_헤더와_구분선_함께_없음",
     lambda text: _drop_line("|---|---|---|---|---|---|")(
         _drop_line("| ID | 지표 | 현재값 | 목표값 | 측정수단 | 기한 |")(text)),
     "PLAN-PARSE", pl.BLOCK, "헤더 줄을 찾지 못했다"),

    # ↓ F045 AC8 — **렌더되는 줄은 전부 읽히거나 보고된다** (`_RENDER_RULE`).
    #   아래 다섯은 서로 다른 결함이 아니라 **한 부류**다 — 컨테이너 접두 · 레벨 ·
    #   구분선의 문자 집합 · 집행 지점의 비대칭. 하나씩 막는 대신 판별을 하나로
    #   모았고, 여기 입력들이 그 하나가 실제로 전부를 덮는지 **양방향**으로 본다.
    ("인용_안의_노드형_헤딩",
     _sub("## 3. 요구사항", "> ### R4 — 인용 안의 노드\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    ("목록_안의_노드형_헤딩",
     _sub("## 3. 요구사항", "- ### R4 — 목록 안의 노드\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    ("인용_안의_지표_행",
     _sub("## 3. 요구사항",
          "> | M3x | 인용 안의 지표 | 높음 | 낮춘다 |  | 분기 내 |\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # `#` 하나가 모자라면 조각 **경계**가 되어, 전 판에서는 읽히지도 보고되지도
    # 않았다 — 머리줄을 버리는 분할과 줄머리 `###` 요구가 겹친 자리다.
    ("헤딩_레벨이_모자란_노드",
     _sub("## 4. 성공지표", "## R4 — 레벨이 모자란 노드\n\n## 4. 성공지표"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데"),

    # 4절 **밖**의 선두 파이프 없는 지표 행. F044 는 4절 안에서만 닫았고, 같은
    # 규칙의 집행 지점 셋 중 하나만 고쳐진 상태였다.
    ("4절_밖_선두_파이프_없는_지표행",
     _sub("## 3. 요구사항",
          "| 약어 | 뜻 | 셋 | 넷 | 다섯 | 여섯 |\n"
          "|---|---|---|---|---|---|\n"
          "M3x | 4절 밖의 어긋난 행 | 높음 | 낮춘다 |  | 분기 내 |\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # 탭이 든 구분선. 문자 집합에 탭이 없으면 이 블록은 표가 아니게 되고, 줄머리
    # `|` 가 없는 두 행이 **통째로** 안 보인다 (8차 관찰).
    ("탭이_든_구분선_아래의_행",
     _sub("## 5. 범위",
          "비고 | 지표 | 현재값 | 목표값 | 측정수단 | 기한 |\n"
          "---|\t---|---|---|---|---|\n"
          "M3x | 탭 구분선 아래의 행 | 높음 | 낮춘다 |  | 분기 내 |\n\n## 5. 범위"),
     "PLAN-PARSE", pl.BLOCK, "지표로 읽지 못했다"),

    # 펜스 어긋남 — 여는 펜스가 닫히지 않으면 그 뒤가 **문서 끝까지** 비워진다.
    # 전 판은 그것을 조용히 했고, 사라진 구간의 노드·지표를 아무도 보지 않았다.
    ("닫히지_않은_펜스",
     _sub("## 6. 가정", "## 예시\n\n```markdown\n### R9 - 예시\n\n## 6. 가정"),
     "PLAN-PARSE", pl.BLOCK, "닫히지 않았다"),

    # ↓ F045 AC4 — **CONCERN 판정도 관측한다.** 전 판은 변이 대상이 BLOCK 리터럴
    #   뿐이라, 아래 일곱은 **전부 제거해도 스위트가 통과**했다. 라벨을 들고 있는
    #   `DEFECTS` 는 이미 있었는데 3층이 BLOCK 만 걸러 읽은 것이 뿌리다.
    ("플레이스홀더_절",
     lambda text: re.sub(r"(?s)(## 2\. 가치 가설\n\n).*?(\n## 3\.)", r"\1TBD\2",
                         text, count=1),
     "PLAN-SEC", pl.CONCERN, "플레이스홀더는 내용이 아니다"),

    ("review_의_미측정_기준선",
     _sub("| 23% | 12% 이하 |", "| 미측정 | 12% 이하 |"),
     "PLAN-MET", pl.CONCERN, "`미측정` 이다"),

    ("단위가_없다",
     _sub("| 23% | 12% 이하 |", "| 23 | 12 이하 |"),
     "PLAN-MET", pl.CONCERN, "단위가 없다"),

    ("모호한_측정수단",
     _sub("텔레메트리 `voice.retry_rate` 주간 집계 (대시보드 VOICE-7)", "빠르게 재는 법"),
     "PLAN-MET", pl.CONCERN, "서술이지 수단이 아니다"),

    ("문제에_안_닿는_요구사항",
     _sub("- 소관 문제: [P1]\n- 성공지표: [M1]\n- 우선순위: Must\n\n### R2",
          "- 성공지표: [M1]\n- 우선순위: Must\n\n### R2"),
     "PLAN-TRACE", pl.CONCERN, "어떤 문제도 가리키지 않는다"),

    ("review_의_미해결_가정",
     _sub("- 상태: 해소(근거: 2026-09 사내 사용성 테스트 8명 중 7명이 분류 안내 후 "
          "명령을 교정했다 — 보고서 UXR-2026-14)", "- 상태: 미해결"),
     "PLAN-ASSUME", pl.CONCERN, "미해결 가정 — agreed 로"),

    # 모호 서술의 **요구사항 쪽**. 2절만 덮으면 `targets` 에서 R 노드를 빼는
    # 도메인 변이가 살아남는다 — 라벨 변이는 '어느 텍스트를 보는가' 를 못 본다.
    ("모호한_요구사항_서술",
     _sub("### R2 — 모호한 대상이면 후보를 제시한다",
          "### R2 — 직관적으로 후보를 제시한다"),
     "PLAN-VAGUE", pl.CONCERN, "'직관적'"),

    # ↓ F045 리뷰 SHOULD-2 — **INFO 판정도 관측한다.** AC4 는 '라벨 전체' 를 적었는데
    #   변이 대상이 BLOCK·CONCERN 까지라, 아래 셋은 **전부 제거해도 스위트가 통과**했다.
    #   `_LOWER` 를 검사기의 순서표에서 도출하는 것으로 넓혔고(INFO→PASS), 넓힌 만큼
    #   기대를 둔다 — 넓힌 척하고 안 넓히는 것이 가장 나쁘다.
    ("draft_의_미측정_기준선",
     lambda text: text.replace("status: review", "status: draft")
                      .replace("| 23% | 12% 이하 |", "| 미측정 | 12% 이하 |"),
     "PLAN-MET", pl.INFO, "`미측정` 이다"),

    ("절_제목이_표준과_다르다",
     _sub("## 2. 가치 가설", "## 2. 가치 가정"),
     "PLAN-SEC", pl.INFO, "절 제목이"),

    ("5절을_읽지_못함",
     lambda text: re.sub(r"(?s)(## 5\. 범위\n).*?(\n## 6\.)", r"\1\2", text, count=1),
     "PLAN-SCOPE", pl.INFO, "5절(범위)을 읽지 못해"),

    # ↓ F045 리뷰 MUST-3 — **`_RENDER_RULE` 의 반례**. 술어는 "컨테이너 접두를 벗긴
    #   뒤 `#` 로 시작하면 읽히거나 보고된다" 인데, 헤딩 경계를 **각자 따로** 정하는
    #   자리가 둘 더 있었다 (`_body_of` 의 `(?=^#{2,3}\s|\Z)` · `_scope_bucket` 의
    #   `^###\s`). 같은 사실에 술어가 셋이면 반드시 갈리고, 갈린 틈이 아래 넷이다 —
    #   **전부 판정이 0 건**이었고 전 판(F045 착수 전)에서도 그랬다. 이제 헤딩
    #   판별은 `_heading_of` 하나이고, 아래 입력이 그것을 **양방향**으로 고정한다.
    #
    #   기대 문구는 '겹침'·'지표 미연결' 이라 다른 결함 도출과 같다. 그래도 둔다 —
    #   여기서 보는 것은 판정의 존재가 아니라 **그 판정이 어느 입력에서 나는가**
    #   (도메인)이고, 그 델타는 라벨 변이가 원리적으로 못 본다 (ADR-026 결정 17).
    ("버킷_헤딩_레벨이_다르다",
     _sub("### 비범위 (이번에 안 한다)\n",
          "#### 비범위 (이번에 안 한다)\n- [R1] 겹치는 귀속\n"),
     "PLAN-SCOPE", pl.BLOCK, "양쪽에 있다"),

    ("버킷_헤딩이_목록_안에_있다",
     _sub("### 비범위 (이번에 안 한다)\n",
          "- ### 비범위 (이번에 안 한다)\n- [R1] 겹치는 귀속\n"),
     "PLAN-SCOPE", pl.BLOCK, "양쪽에 있다"),

    ("버킷_헤딩이_인용_안에_있다",
     _sub("### 비범위 (이번에 안 한다)\n",
          "> ### 비범위 (이번에 안 한다)\n- [R1] 겹치는 귀속\n"),
     "PLAN-SCOPE", pl.BLOCK, "양쪽에 있다"),

    # 노드 본문의 경계가 `_heading_of` 가 아니면, 그 아래 참조가 **윗 노드의 본문으로**
    # 빨려 들어간다. 아래 둘은 전 판의 경계식(`self.body` 전체 × `^#{2,3}\s`)이
    # 틀린 **두 가지 방식**이라 하나씩 둔다 — 한쪽만 되돌리는 수정이 살아남지 않게:
    #   · `# 메모`  — 레벨 1 은 `#{2,3}` 에 안 걸린다 (조각 경계로도 안 쳤다)
    #   · `#### 메모` — 레벨 4 도 안 걸린다 (조각 **안**이라 범위를 좁혀도 남는다)
    ("레벨1_헤딩_뒤의_참조가_윗_노드에_빨려든다",
     lambda text: text
     .replace("분류 결과를 이벤트로 적재해 [M1]·[M2] 를 측정 가능하게 만든다.",
              "분류 결과를 이벤트로 적재한다.", 1)
     .replace("- 소관 문제: [P1]\n- 성공지표: [M1]\n- 우선순위: Must\n\n## 4.",
              "- 소관 문제: [P1]\n- 우선순위: Must\n\n## 4.", 1)
     .replace("## 4. 성공지표", "# 메모\n\n[M1] 은 여기서도 쓴다.\n\n## 4. 성공지표", 1),
     "PLAN-TRACE", pl.BLOCK, "어떤 성공지표도 가리키지 않는다"),

    ("레벨4_헤딩_뒤의_참조가_윗_노드에_빨려든다",
     lambda text: text
     .replace("분류 결과를 이벤트로 적재해 [M1]·[M2] 를 측정 가능하게 만든다.",
              "분류 결과를 이벤트로 적재한다.", 1)
     .replace("- 소관 문제: [P1]\n- 성공지표: [M1]\n- 우선순위: Must\n\n## 4.",
              "- 소관 문제: [P1]\n- 우선순위: Must\n\n## 4.", 1)
     .replace("## 4. 성공지표", "#### 메모\n\n[M1] 은 여기서도 쓴다.\n\n## 4. 성공지표", 1),
     "PLAN-TRACE", pl.BLOCK, "어떤 성공지표도 가리키지 않는다"),

    # ↓ F045 리뷰 SHOULD-1 — `\S` 가 **닫는 괄호에 걸렸다.** 표준 서식이
    #   `해소(근거: …)` 라서, 하필 그 서식에서 "`근거:` 뒤의 **내용**을 본다" 가
    #   거짓이었다. 빈 괄호 둘이 전부 통과했다 (실측).
    ("근거가_빈_해소_띄어쓰기",
     _sub("- 상태: 해소(근거: 오프라인 평가에서 3분류 정확도 0.87 — 측정 노트 ASR-EVAL-11)",
          "- 상태: 해소(근거: )"),
     "PLAN-ASSUME", pl.BLOCK, "근거가 없다"),

    ("근거가_빈_해소_붙여쓰기",
     _sub("- 상태: 해소(근거: 오프라인 평가에서 3분류 정확도 0.87 — 측정 노트 ASR-EVAL-11)",
          "- 상태: 해소(근거:)"),
     "PLAN-ASSUME", pl.BLOCK, "근거가 없다"),
]

# ↓ F044 5차 MUST-1 — 접두 좁힘(`[A-Z]` → `_NODE_KINDS`)이 **무관측**이었다.
#   구역 밖 하이픈 헤딩 결함 도출이 전부 `R4` 라, 접두 도출이 깨져 `[R]` 하나로
#   줄어도 26 OK 였다. **접두마다** 돌리면 깨진 접두의 이름으로 실패한다.
#   손으로 U·P·R·A 를 적지 않는다 — 아는 종류가 늘면 여기가 따라 는다.
DEFECTS += [
    (f"구역밖_하이픈_헤딩_{kind}",
     _sub("## 3. 요구사항", f"### {kind}7 - 하이픈 헤딩\n\n## 3. 요구사항"),
     "PLAN-PARSE", pl.BLOCK, "노드처럼 보이는 헤딩인데")
    for kind in sorted(pl._NODE_KINDS)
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


def _rules_for(kind: str) -> set:
    """
    조각 종류가 **받는 규칙**.

    `_unread_regions` 는 `_SECTION_KINDS` 에 있는 절이면 '절 전수', 아니면
    '보인다 + 절 밖' 으로 갈린다. `_unread_metric_regions` 는 4절이면 '미판독'
    (전수), 아니면 '미판독(보인다) + 절 밖' 으로 갈린다. **그 두 갈림이 전부다.**

    **이것은 손으로 옮긴 거울이지 도출이 아니다** (6차 SHOULD-4 — 전 판 docstring
    은 "분기 구조에서 도출한다" 고 적었다). 검사기에 갈림이 하나 늘어도 여기는
    따라 늘지 않는다. 그 간극을 메우는 것은 3층의 라벨 변이와, 도메인을 바꾸는
    수정마다 같은 커밋에 두는 결함 도출(결정 17)이다 — 커버리지 하나가 아니다.
    """
    node = {"노드:절전수"} if kind == "노드절" else {"노드:보인다", "노드:절밖"}
    metric = {"지표:미판독"} if kind == "지표절" else {"지표:미판독", "지표:절밖"}
    return node | metric


def _rules_fired(text: str) -> set:
    """
    이 본문에서 실제로 울린 **(조각 종류, 규칙)** 쌍.

    메시지 문구가 아니라 검사기의 **중간 산출**에서 꺼낸다 — 문구는 서식이고
    규칙은 사실이다. 문구로 분류하면 메시지를 다듬는 커밋마다 커버리지가 흔들린다.
    """
    doc = pl.PlanDoc(_CLEAN, text)
    # 판정은 조각을 **라벨 문자열**로 가리킨다. 라벨이 겹치면(같은 절이 두 번,
    # 제목이 같은 번호 없는 `##` 가 둘) 그 둘이 한 칸으로 접힌다 (6차 NIT-2).
    # 겹친 조각들의 **종류가 하나로 좁혀질 때만** 귀속하고, 좁혀지지 않으면
    # 크레딧을 주지 않는다 — 틀린 칸을 채우느니 빈 칸으로 두는 쪽이 맞다.
    # (그 결함 도출은 다른 입력으로 쌍을 메워야 하고, 못 메우면 쌍 이름으로 실패한다.)
    by_label: dict = {}
    for seg in doc.segments:
        by_label.setdefault(pl._segment_label(seg), set()).add(_segment_kind(seg))
    kind_of = {label: kinds.pop() for label, kinds in by_label.items() if len(kinds) == 1}
    fired = set()
    for where, kind_of_hit, _info, kinds, _samples in pl._unread_regions(doc):
        rule = (("노드:절전수" if kinds else "노드:보인다")
                if kind_of_hit == "미판독" else "노드:절밖")
        fired.add((kind_of.get(where, "?"), rule))
    for where, kind_of_hit, _count, _samples in pl._unread_metric_regions(doc):
        rule = "지표:미판독" if kind_of_hit == "미판독" else "지표:절밖"
        fired.add((kind_of.get(where, "?"), rule))
    return fired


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

    def test_좁힘으로_풀린_소제목과_용어행은_통과한다(self):
        """
        **음성 대조** — 판별을 좁히며 제외한 구간이 실제로 통과하는가
        (ADR-026 결정 17 / F044 5차 MUST-1).

        결정 17 은 "범위를 좁힌 수정은 **제외된 구간에 사는 기대**를 같은 커밋에
        둔다" 고 한다. 그 기대가 없어서, `_NODE_LIKE_RE` 를 `[A-Z]` 로 되돌려도
        `_METRIC_LIKE_RE` 를 `[Mm]\\w*\\d` 로 되돌려도 **26 OK** 였다.

        여기 있는 것은 기획 문서에 흔한 것들이다 — 분기 로드맵 소제목, 버전 소제목,
        그리고 용어·보조 수치 표. 이것들이 막히면 하네스를 쓸 수 없다.
        """
        text = self.text.replace(
            "## 3. 요구사항",
            "### Q1 2027 — 로드맵 분기\n\n내용.\n\n### V2 초안 — 버전 소제목\n\n내용.\n\n"
            "## 3. 요구사항", 1)
        text = text.replace(
            "## 6. 가정",
            "| 약어 | 뜻 |\n|---|---|\n| MAU7 | 7일 활성 사용자 |\n| DAU | 일 활성 |\n\n"
            "## 6. 가정", 1)
        self.assertNotEqual(self.text, text, "앵커가 낡았다")
        blocks = [r for r in _judge(pl, text) if r["label"] == pl.BLOCK]
        self.assertEqual(
            [], blocks,
            "좁힘으로 제외했다고 적은 구간이 막힌다:\n"
            + "\n".join(f"  {r['id']} {r['target']} — {r['message'][:80]}" for r in blocks))

    def test_표_밖의_산문은_넓힌_행_판별에_걸리지_않는다(self):
        """
        **음성 대조** — 행 판별을 넓히며 **산문까지 삼키지 않는가** (F044 6차 MUST-2).

        결정 17 은 좁힘에 대해 적혀 있지만 의무의 근거는 방향이 아니라 **도메인이
        바뀐다**는 것이다. 넓힘도 같은 의무를 진다 — 새로 들어온 구간이 의도한
        것만인지 같은 커밋에서 고정한다.

        '줄머리 `|`' 에 '구분선을 가진 블록에 속함' 을 더했다. 세 가지가 들어오면
        안 된다 — 아래 각각이 그 하나씩이다.
        """
        cases = {
            # 표가 끝난 뒤 빈 줄 다음의 산문. `|` 도 `M3x` 도 품고 있다.
            "표 뒤 산문": "측정수단 칸은 `대시보드 | 쿼리` 처럼 파이프를 쓸 수 있다.\n"
                          "M3x 는 지표가 아니라 이 문장의 토큰이다.\n\n",
            # 표 **바로 위** 산문 (빈 줄 없이). 렌더러에 따라 표가 아예 안 생기거나
            # (python-markdown: 통째로 `<p>`) 산문과 표가 갈라지는데(GFM: `<p>` +
            # `<table>`), **어느 쪽에서도 그 줄은 행이 아니다** (엔진 둘 실측 —
            # 7차 SHOULD-2 로 고쳤고 8차 SHOULD-1 이 근거를 정정했다).
            # 윗줄까지 행으로 세면 **거짓 차단**이고, 6차 판이 그랬다.
            "표 위 산문": None,
            # setext 밑줄. `_is_table_separator` 가 `|` 를 요구하는 이유다 —
            # `---` 를 구분선으로 읽으면 **윗줄 산문이 헤더 자리**가 된다.
            "setext 밑줄": "이번 분기의 지표는 둘이다.\n---\n\n",
        }
        for name, prefix in cases.items():
            with self.subTest(경우=name):
                if name == "표 위 산문":
                    text = self.text.replace(
                        "| ID | 지표 |", "아래 표가 이번 분기의 성공지표다.\n| ID | 지표 |", 1)
                else:
                    text = self.text.replace("## 5. 범위", prefix + "## 5. 범위", 1)
                self.assertNotEqual(self.text, text, "앵커가 낡았다")
                blocks = [r for r in _judge(pl, text) if r["label"] == pl.BLOCK]
                self.assertEqual(
                    [], blocks,
                    f"{name} 이 표의 행으로 읽힌다 — 넓힘이 의도한 구간을 넘었다:\n"
                    + "\n".join(f"  {r['id']} {r['target']} — {r['message'][:90]}"
                                for r in blocks))

    def test_도메인_밖과_좁힘으로_제외한_것은_통과한다(self):
        """
        **음성 대조** — `_RENDER_RULE` 이 덮지 **않는다고 적은 것**이 실제로 통과하는가
        (ADR-026 결정 17 / F045 AC8 ②·AC9).

        술어의 도메인은 **줄머리 표식**(`#`·`|`·구분선)이다. 원시 HTML 과 setext 는
        줄머리 표식이 없어 같은 술어로 덮을 수 없고, 덮으려면 HTML 파서와 전행
        선견이 필요하다 — '문서를 읽어서 알 수 있는 사실' 의 경계를 넘는 비용이다.
        **범위 밖임을 적었으면 그 구간이 실제로 통과하는지도 같은 커밋에서 고정한다.**
        적지 않으면 다음 라운드가 "이것도 막아야 한다" 로 다시 열린다.
        """
        cases = {
            # 도메인 밖 — 막지 **않기로** 한 것 (README 에 사유를 적었다)
            "원시 HTML": ("## 3. 요구사항",
                          "<h3>A3 — HTML 헤딩</h3>\n\n"
                          "<table><tr><td>M3</td><td>HTML 표</td></tr></table>\n\n"),
            "setext 헤딩": ("## 3. 요구사항", "A3 — setext 노드\n---\n\n"),
            # 좁힘으로 제외한 것 — 기획 문서에 흔하다
            "4절 밖 용어 표": ("## 6. 가정",
                               "| 약어 | 뜻 |\n|---|---|\n"
                               "| M2M | machine-to-machine |\n"
                               "| MAU7 | 7일 활성 사용자 |\n\n"),
            # **거짓 차단 방향** (F045 리뷰 SHOULD-3). 위 '용어 표' 는 ID 꼴 좁힘만
            # 보고, 칸 수 좁힘은 보지 못한다 — 4절 밖의 `counted` 를 전수로 넓히면
            # (`_looks_like_metric_row` 를 빼면) 아래 6칸 표가 통째로 막힌다.
            # 기획 문서에서 6칸 표는 지표 표만이 아니다.
            "4절 밖 6칸 비지표 표": ("## 6. 가정",
                                      "| 약어 | 뜻 | 설명 | 비고 | 출처 | 기한 |\n"
                                      "|---|---|---|---|---|---|\n"
                                      "| DAU | 일 활성 사용자 | 하루 1회 이상 | — | "
                                      "용어집 | 2027-01-01 |\n\n"),
            # 펜스 — 예시를 싣는 정당한 길이 막히면 하네스를 쓸 수 없다
            "물결 펜스": ("## 6. 가정",
                          "## 예시\n\n~~~\n### R9 - 예시\n"
                          "| M8x | 예시 지표 | 높음 | 낮춘다 |  | 분기 내 |\n~~~\n\n"),
            "4-백틱 펜스": ("## 6. 가정",
                            "## 예시\n\n````markdown\n### R9 - 예시\n\n"
                            "```\n중첩된 펜스\n```\n````\n\n"),
            # 줄머리가 인라인 코드인 **산문**. 백틱 세 개로 시작하지만 info 자리에
            # 백틱이 있으므로 펜스가 아니다 — 전 판은 여기서 토글해 문서 끝까지 비웠다.
            "줄머리 인라인 코드": ("## 6. 가정",
                                   "```plan_lint.py``` 를 부른다.\n\n"),
        }
        for name, (anchor, prefix) in cases.items():
            with self.subTest(경우=name):
                text = self.text.replace(anchor, prefix + anchor, 1)
                self.assertNotEqual(self.text, text, "앵커가 낡았다")
                blocks = [r for r in _judge(pl, text) if r["label"] == pl.BLOCK]
                self.assertEqual(
                    [], blocks,
                    f"{name} 이 막힌다 — 범위 밖이라고 적은 것이 실제로는 막히면 "
                    "문면이 거짓이고, 작성자는 이유를 알 수 없다:\n"
                    + "\n".join(f"  {r['id']} {r['target']} — {r['message'][:90]}"
                                for r in blocks))

    def test_헤더가_정상이면_열_이름_검사가_통과한다(self):
        """
        **음성 대조** — '헤더를 못 찾았다' BLOCK 이 정상 문서를 막지 않는가 (F045 AC1).

        1층이 이미 기준 문서를 보지만, 이 조항은 **지표를 읽었는가**와 **헤더를
        찾았는가**의 교차라 따로 고정한다. 둘 중 하나를 잘못 묶으면 늘 막는
        게이트가 되고, 늘 막는 게이트는 꺼진다.
        """
        doc = pl.PlanDoc(_CLEAN, self.text)
        self.assertTrue(doc.metric_order, "기준 문서가 지표를 0 건 읽었다 — 전제가 깨졌다")
        self.assertEqual(list(pl._METRIC_COLUMNS), pl._metric_header(doc),
                         "정상 문서에서 헤더를 못 찾거나 열 이름을 다르게 읽었다")

    def test_frontmatter_키가_하나면_통과한다(self):
        """**음성 대조** — 중복 판정이 '모든 키' 로 번지지 않는가 (F045 AC3)."""
        doc = pl.PlanDoc(_CLEAN, self.text)
        self.assertEqual([], doc.duplicate_front,
                         "키가 한 번씩만 쓰인 문서에서 중복이 보고됐다")
        self.assertTrue(doc.front, "frontmatter 를 0 건 읽었다 — 전제가 깨졌다")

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

        **무엇을 세는가가 핵심이다.** 두 번 틀렸다:

        - 1판: 도출된 문서에 *존재하는* 조각 종류를 셌다. 기준 문서가 이미 네 종류를
          전부 가지므로 어떤 결함 도출을 지워도 통과했다 (4차 SHOULD-1).
        - 2판: 판정이 내려앉은 **조각 종류**를 셌다. 종류 하나에 규칙이 여럿인데
          **아무 규칙이나 하나** 울리면 덮인 것으로 읽혀, `그밖의번호절` 은
          `절이_비었다`(PLAN-SEC)가, `지표절` 은 `지표_열_이름_변경` 이 대신 덮었다.
          "지표 규칙을 번호 없는 조각에만 적용" 류의 도메인 변이 셋이 살아남았다
          (5차 SHOULD-1).

        지금은 **(조각 종류 × 규칙) 쌍**을 센다. 필요한 쌍은 `_rules_for` 가
        검사기의 분기에서 도출하고, 울린 쌍은 `_rules_fired` 가 검사기의 중간
        산출에서 꺼낸다. 어느 쪽도 손 목록이 아니다.
        """
        clean = _CLEAN.read_text(encoding="utf-8")
        covered: dict = {}
        for name, transform, _c, _l, _p in DEFECTS:
            for pair in _rules_fired(transform(clean)):
                covered.setdefault(pair, set()).add(name)
        # 기준 문서 자신이 울리는 쌍은 **빼지 않는다** — 울리면 기준선이 깨지므로
        # 애초에 공집합이고, 공집합임을 여기서 함께 고정한다.
        self.assertEqual(set(), _rules_fired(clean),
                         "기준 문서가 구역 규칙을 울린다 — 1층이 먼저 깨졌다")
        for kind in _SEGMENT_KINDS:
            for rule in sorted(_rules_for(kind)):
                with self.subTest(조각=kind, 규칙=rule):
                    self.assertIn(
                        (kind, rule), covered,
                        f"({kind} × {rule}) 를 울리는 결함 도출이 없다 — 그 쌍의 "
                        "규칙은 되돌려도 아무것도 실패한다. 같은 조각의 **다른** "
                        "규칙이 덮어 주는 것으로는 닫히지 않는다")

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

    def test_렌더_규칙이_문서와_코드에서_같은_문장이다(self):
        """
        계약과 집행을 **묶는다** (F045 ㅅ).

        `docs/product/README.md` 가 '자유 소제목 금지' 같은 계약을 적는데 검사기는
        그 문서를 읽지 않았다 — 계약과 집행이 떨어져 있으면 한쪽만 고쳐지고,
        고쳐지지 않은 쪽이 곧 작성자가 믿는 쪽이다.

        그래서 술어를 `plan_lint._RENDER_RULE` 한 곳에 두고 ① 판정 메시지가 그것을
        싣고 ② 문서가 **같은 문장**을 싣는지 여기서 고정한다. 코드에서 술어를 고치면
        문서를 고치기 전까지 이 테스트가 실패한다.
        """
        readme = _HARNESS_ROOT / "docs" / "product" / "README.md"
        self.assertTrue(readme.is_file(), f"템플릿 문서가 없다: {readme}")
        self.assertIn(
            pl._RENDER_RULE, readme.read_text(encoding="utf-8"),
            "문서가 코드의 렌더 규칙과 같은 문장을 싣지 않는다 — 계약이 집행과 "
            "떨어지면 작성자는 집행되지 않는 계약을 믿는다")
        fired = _judge(pl, _CLEAN.read_text(encoding="utf-8").replace(
            "## 3. 요구사항", "> ### R4 — 인용 안의 노드\n\n## 3. 요구사항", 1))
        self.assertTrue(
            any(pl._RENDER_RULE in r["message"] for r in fired),
            "판정 메시지가 렌더 규칙을 싣지 않는다 — 막힌 사람이 규칙을 볼 수 없다")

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
        # 대상을 **손으로 적지 않는다.** 손 목록은 포트마다 다르고(루트 지침이
        # `CLAUDE.md` 냐 `AGENTS.md` 냐, 커맨드가 `commands/` 냐 `skills/` 냐)
        # 새 문서가 생기면 조용히 낡는다. 하네스 안의 모든 `.md` 를 본다 —
        # 명령을 가르치는 문서가 어디 있든 걸린다.
        docs = [_PLAN_LINT, *sorted(_HARNESS_ROOT.rglob("*.md"))]
        seen = 0
        for path in docs:
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                for found in _CMD_IN_DOC.finditer(line):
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

    def test_명령_추출이_셸_메타문자에서_멈춘다(self):
        """
        추출기의 **폭**을 양방향으로 고정한다.

        `|` 만 끊던 판이 있었다. 그때 `targets > /dev/null 2>&1` 과 `case` 블록의
        `check --strict ;;` 를 argv 로 읽어 "문서가 가르친 명령이 파싱되지 않는다"
        고 **옳은 문서를 막았다** — 하필 게이트를 쓰는 쪽에 종료 코드를 세 갈래로
        읽으라고 가르치는 문서가 정확히 그 모양이다.

        반대로 너무 끊으면 인자가 잘려 **검사 자체가 헐거워진다**. 그래서 끊는
        자리와 남는 자리를 **함께** 고정한다.
        """
        cases = {
            # 셸의 몫 — 여기서 끊어야 한다
            "python3 .x/bin/plan_lint.py targets > /dev/null 2>&1": ["targets"],
            "python3 .x/bin/plan_lint.py check --strict ;;": ["check", "--strict"],
            "python3 .x/bin/plan_lint.py checkers | head -3": ["checkers"],
            "python3 .x/bin/plan_lint.py sections && echo ok": ["sections"],
            "python3 .x/bin/plan_lint.py check   # 주석": ["check"],
            # argv 의 몫 — 여기까지는 남아야 한다
            "python3 .x/bin/plan_lint.py check --only PLAN-MET --verbose":
                ["check", "--only", "PLAN-MET", "--verbose"],
            "python3 .x/bin/plan_lint.py check --target docs/product/a-brief.md --strict":
                ["check", "--target", "docs/product/a-brief.md", "--strict"],
        }
        for line, expected in cases.items():
            with self.subTest(줄=line):
                found = _CMD_IN_DOC.search(line)
                self.assertIsNotNone(found, "호출을 아예 못 뽑았다")
                self.assertEqual(expected, found.group(1).split())
                # 뽑은 것이 실제로 파서를 통과하는지까지 — 끊는 자리가 맞아도
                # 남은 것이 argv 가 아니면 이 테스트는 아무것도 보장하지 않는다
                pl._build_parser().parse_args(found.group(1).split())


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
        (root / _CFG.name / "bin").mkdir(parents=True)
        (root / "docs" / "product").mkdir(parents=True)
        target = root / _CFG.name / "bin" / "plan_lint.py"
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


# ---------------------------------------------------------------------------
# 공유 공간 — brief 가 **어디 사는가** (ADR-028)
# ---------------------------------------------------------------------------


class SharedSpaceTest(unittest.TestCase):
    """
    거처 선언을 본다 — 기획과 개발이 **다른 PC** 에서 돌 때 brief 가 사는 곳.

    여기 조항은 전부 `return 1` · `raise` 라 변이 관측(3층)이 덮지 못한다
    (`_issue(…, BLOCK, …)` 가 아니다). `DefaultScanTest` 와 같은 이유로 손으로 둔다.
    """

    #: 거처가 **개발 쪽**(선언이 놓인 트리) 인 배치.
    _DECL = '{"briefs": "docs/product", "writer": "planning"}'
    #: 거처가 **기획 쪽**(하네스 자기 트리) 인 배치. 같은 선언 형식이 두 배치를
    #: 다 표현한다 — 경로가 선언 파일 기준 상대이기 때문이다 (ADR-028 결정 1).
    _DECL_PLAN = '{"briefs": "plan/docs/product", "writer": "planning"}'

    def _tree(self, tmp, *, decl=None, decl_in_harness=None, decl_above=None,
              root_briefs=(), harness_briefs=()):
        """
        `repo/plan/` 하네스 + 그 위 `repo/` 에 선언을 둔 트리를 짓는다.

        `parents[2]` 깊이와 `.git` 경계를 **실제와 같게** 만든다 — 둘 중 하나라도
        흉내만 내면 통과하는 테스트가 되고, 그 통과는 아무것도 말해 주지 않는다.

        brief 를 두는 자리는 **트리 이름으로** 받는다 (`root_briefs` = 선언이 놓인
        개발 트리 · `harness_briefs` = 기획 하네스 트리). 전 판은 `shared`/`own`
        이라고 불렀는데, 그 이름은 *거처는 늘 개발 쪽* 이라는 전제를 담고 있어서
        거처가 기획 쪽인 배치를 **쓸 수 없게** 만들었다 — 이름이 틀린 전제를
        감춘 자리가 MUST-1 의 사각지대였다.
        """
        repo = Path(tmp) / "repo"
        root = repo / "plan"
        (root / _CFG.name / "bin").mkdir(parents=True)
        (root / "docs" / "product").mkdir(parents=True)
        (repo / ".git").mkdir(parents=True)
        (repo / "docs" / "product").mkdir(parents=True)
        target = root / _CFG.name / "bin" / "plan_lint.py"
        target.write_text(_PLAN_LINT.read_text(encoding="utf-8"), encoding="utf-8")

        for where, text in ((repo, decl), (root, decl_in_harness),
                            (Path(tmp), decl_above)):
            if text is not None:
                (where / "shared-space.json").write_text(text, encoding="utf-8")

        clean = _CLEAN.read_text(encoding="utf-8")
        for name in root_briefs:
            (repo / "docs" / "product" / name).write_text(clean, encoding="utf-8")
        for name in harness_briefs:
            (root / "docs" / "product" / name).write_text(clean, encoding="utf-8")
        return _load(target)

    def _exit(self, module, argv):
        """종료 코드만 본다 — 출력은 삼켜서 테스트 로그를 더럽히지 않는다."""
        args = module._build_parser().parse_args(argv)
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return args.func(args)

    # -- 해소 ---------------------------------------------------------------

    def test_선언이_없으면_내_트리를_본다(self):
        """단독 배치는 그대로 돈다 — 공유할 상대가 없으면 거처는 갈릴 수 없다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, harness_briefs=("a-brief.md",))
            briefs, writer, source = module._shared_space()
            self.assertIsNone(source, "선언이 없는데 어디선가 읽어 왔다")
            self.assertEqual("planning", writer)
            self.assertEqual(["a-brief.md"], [p.name for p in module._targets(None)])

    def test_선언이_가리키면_내_트리_밖을_본다(self):
        """개발 트리에 brief 를 둔 배치 — 검사기가 **자기 루트 밖**을 본다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL,
                                root_briefs=("voice-brief.md",))
            briefs, writer, source = module._shared_space()
            self.assertEqual("repo", briefs.parent.parent.name,
                             "선언이 가리키는 개발 트리가 아니라 자기 트리를 봤다")
            self.assertIsNotNone(source)
            self.assertEqual(["voice-brief.md"],
                             [p.name for p in module._targets(None)])

    def test_git_루트_위의_선언은_보지_않는다(self):
        """
        훑는 경계가 없으면 홈이나 `/tmp` 에 우연히 있는 파일이 판정을 바꾼다.

        남의 디렉토리가 내 게이트를 조용히 다른 곳으로 돌리는 것이 가장 나쁘다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl_above=self._DECL,
                                harness_briefs=("a-brief.md",))
            _, _, source = module._shared_space()
            self.assertIsNone(source, "git 루트 위의 선언을 주워 왔다 — 경계가 없다")

    def test_writer_를_묻는_창구가_있다(self):
        """쓸 수 있는 쪽을 양쪽 산문에 적으면 갈린다 — 한 창구에서 답한다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(
                tmp, decl='{"briefs": "docs/product", "writer": "develop"}')
            buf = io.StringIO()
            args = module._build_parser().parse_args(["writer"])
            with contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(0, args.func(args))
            self.assertEqual("develop", buf.getvalue().strip())

    def test_shared_가_경로만_stdout_에_낸다(self):
        """`$(… shared)` 로 받아 쓰므로 부가 정보가 stdout 에 섞이면 경로가 깨진다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL)
            buf = io.StringIO()
            args = module._build_parser().parse_args(["shared"])
            with contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(0, args.func(args))
            out = buf.getvalue().strip()
            self.assertEqual(1, len(out.splitlines()), f"stdout 이 한 줄이 아니다: {out!r}")
            self.assertTrue(Path(out).is_dir(), f"경로가 아니다: {out!r}")

    # -- fail-closed --------------------------------------------------------

    def test_선언이_둘이면_거부한다(self):
        """가까운 쪽만 보고 넘어가면, 먼 쪽을 보고 쓰는 사람과 갈린다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL, decl_in_harness=self._DECL)
            with self.assertRaises(module.SharedSpaceError):
                module._shared_space()
            self.assertEqual(1, self._exit(module, ["targets"]))

    def test_선언이_가리키는_곳이_없으면_거부한다(self):
        """선언했는데 없는 것은 '문서가 0 건' 이 아니라 '배치가 틀렸다' 이다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(
                tmp, decl='{"briefs": "없는곳", "writer": "planning"}')
            self.assertEqual(1, self._exit(module, ["targets"]))

    def test_writer_가_모르는_값이면_거부한다(self):
        """가장 느슨한 쪽으로 때우면 쓰면 안 되는 쪽이 쓰게 된다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(
                tmp, decl='{"briefs": "docs/product", "writer": "아무나"}')
            self.assertEqual(1, self._exit(module, ["writer"]))

    def test_JSON_이_깨지면_거부한다(self):
        """읽지 못한 것을 기본값으로 때우지 않는다 — 이 파일의 중심 규율."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl="{ 이건 JSON 이 아니다")
            self.assertEqual(1, self._exit(module, ["targets"]))

    def test_공유_공간_밖에_brief_가_남으면_거부한다(self):
        """
        거처를 옮기면 옛 자리가 미끼로 남는다.

        미끼에 쓰는 사람과 검사기가 보는 곳이 갈리고, 갈린 날부터 게이트는
        **빈 집합을 판정하며 초록**이다 (ADR-026 결정 24 가 실측한 모양).
        """
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL,
                                root_briefs=("voice-brief.md",),
                                harness_briefs=("엉뚱한-brief.md",))
            self.assertEqual(1, self._exit(module, ["targets"]))

    def test_거처가_기획_쪽이어도_반대쪽_미끼를_잡는다(self):
        """
        **MUST-1 이 고발한 사각지대.**

        `--shared planning` 배치에서는 거처(`plan/docs/product`)가 곧 하네스
        자기 트리다. 전 판의 `_strays` 는 자기 트리 하나만 훑었으므로 `own ==
        briefs` 로 **즉시 빈 목록**이었고, 개발 루트에 남은 미끼는 원리적으로
        안 걸렸다. 그 배치의 `targets` 는 미끼가 있는데도 exit 2('문서 없음 —
        정상')를 냈고, 인계 게이트는 규칙대로 **아무 출력 없이 통과**했다.

        게이트가 **배치에 따라 꺼진다**는 것이 문제의 전부다. 꺼진 쪽은 초록과
        구별되지 않는다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL_PLAN,
                                harness_briefs=("voice-brief.md",),
                                root_briefs=("미끼-brief.md",))
            self.assertEqual(
                1, self._exit(module, ["targets"]),
                "거처가 기획 쪽인 배치에서 반대쪽 미끼를 못 봤다 — exit 2 면 "
                "부르는 쪽의 '문서 없음(정상)' 분기로 흘러들어 조용히 통과한다")
            self.assertEqual(
                1, self._exit(module, ["check", "--strict"]),
                "`targets` 만 고치면 직접 부르는 사람은 여전히 2 를 본다")

    def test_두_배치_모두에서_미끼와_정상을_가른다(self):
        """
        **양성·음성을 배치마다 짝으로** 고정한다.

        한쪽 배치만 보면 '지금 초록' 과 '그 배치에서는 판정이 아예 안 일어남' 이
        구별되지 않는다. 그래서 거처를 개발 쪽·기획 쪽으로 각각 두고, 같은
        미끼를 심었을 때와 심지 않았을 때를 **같은 테스트 안에서** 대조한다.
        음성(미끼 없음)이 빠지면 "늘 1 을 내는" 변이가 살아남는다.
        """
        배치 = {
            # 이름: (선언, 거처에 두는 brief, 반대쪽에 두는 brief)
            "develop": (self._DECL, "root_briefs", "harness_briefs"),
            "planning": (self._DECL_PLAN, "harness_briefs", "root_briefs"),
        }
        for name, (decl, home, other) in 배치.items():
            with self.subTest(배치=name, 미끼="없음"):
                with tempfile.TemporaryDirectory() as tmp:
                    module = self._tree(tmp, decl=decl,
                                        **{home: ("voice-brief.md",)})
                    self.assertEqual(
                        0, self._exit(module, ["targets"]),
                        "미끼가 없는데 막았다 — 늘 막는 게이트는 꺼진다")
            with self.subTest(배치=name, 미끼="있음"):
                with tempfile.TemporaryDirectory() as tmp:
                    module = self._tree(tmp, decl=decl,
                                        **{home: ("voice-brief.md",),
                                           other: ("미끼-brief.md",)})
                    self.assertEqual(
                        1, self._exit(module, ["targets"]),
                        "반대쪽 미끼를 못 봤다 — 이 배치에서 판정이 꺼져 있다")

    def test_대상과_미끼가_같은_술어로_골라진다(self):
        """
        '무엇이 brief 인가' 의 사본을 둘 두지 않는다 (리뷰 SHOULD-5).

        전 판은 `_targets` 와 `_strays` 가 **각자** `glob("*.md")` 를 적고 있었다.
        한쪽만 좁히면 그 사이의 문서는 **대상도 미끼도 아니다** — 거처에 있으면
        판정을 안 받고, 밖에 있으면 미끼로도 안 걸린다. 그래서 `-brief.md` 가
        아닌 이름을 양쪽에 두고 **같은 답**을 요구한다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL, root_briefs=("notes.md",))
            self.assertEqual(
                ["notes.md"], [p.name for p in module._targets(None)],
                "거처의 `-brief.md` 아닌 문서를 대상에서 빠뜨렸다")
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL,
                                root_briefs=("voice-brief.md",),
                                harness_briefs=("notes.md",))
            self.assertEqual(
                1, self._exit(module, ["targets"]),
                "같은 이름이 거처 밖에 있을 때는 미끼로 안 봤다 — 두 술어가 갈렸다")

    def test_brief_의_glob_이_코드에_하나다(self):
        """
        위 대조가 **우연히** 맞는 상태를 막는다 — 술어가 코드에 하나여야 한다.

        행동 테스트만 두면 두 자리에 같은 glob 을 적어도 통과한다. 그 상태는
        오늘은 맞고 내일 한쪽만 고쳐지는 날 갈린다 (이 리포의 반복 결함).
        """
        sites = []
        for node in ast.walk(ast.parse(_PLAN_LINT.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef):
                for inner in ast.walk(node):
                    if (isinstance(inner, ast.Call)
                            and isinstance(inner.func, ast.Attribute)
                            and inner.func.attr == "glob" and inner.args):
                        for text in _literals(inner.args[0]):
                            sites.append((node.name, text))
        self.assertEqual(
            [("_briefs_in", "*.md")], sorted(set(sites)),
            "brief 를 고르는 glob 이 한 자리가 아니다 — 대상과 미끼가 각자 "
            f"고르면 그 사이의 문서는 아무도 안 본다: {sorted(set(sites))}")

    def test_README_는_미끼가_아니다(self):
        """템플릿까지 미끼로 치면 조립 직후가 늘 BLOCK 이고, 늘 막는 게이트는 꺼진다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl=self._DECL,
                                root_briefs=("voice-brief.md",),
                                harness_briefs=("README.md",))
            self.assertEqual(0, self._exit(module, ["targets"]))

    def test_배치_결함은_문서_없음과_다른_코드다(self):
        """
        **이 테스트가 두 코드를 갈라 둔다.**

        배치 결함이 2 로 나오면 부르는 쪽의 '기획 문서가 아직 없다(정상)' 분기로
        흘러들어 조용히 통과한다. 구별하지 못하는 쪽은 늘 관대한 해석을 고른다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            empty = self._tree(tmp, decl=self._DECL)
            self.assertEqual(2, self._exit(empty, ["targets"]), "빈 공유 공간이 2 가 아니다")
        with tempfile.TemporaryDirectory() as tmp:
            broken = self._tree(tmp, decl='{"briefs": "없는곳", "writer": "planning"}')
            self.assertEqual(1, self._exit(broken, ["targets"]), "배치 결함이 1 이 아니다")

    def test_check_도_배치_결함을_1_로_낸다(self):
        """`targets` 만 고치고 `check` 를 두면 직접 부르는 사람이 2 를 본다."""
        with tempfile.TemporaryDirectory() as tmp:
            module = self._tree(tmp, decl='{"briefs": "없는곳", "writer": "planning"}')
            self.assertEqual(1, self._exit(module, ["check", "--strict"]))


class SyncStateTest(unittest.TestCase):
    """
    **신선도** — 내 사본이 원격과 같은가 (ADR-028 의 핵심 조항).

    같은 리포를 두 PC 가 클론하면 파일은 git 이 날라 준다. 그래서 남는 위험은
    전송이 아니라 **시점**이다. 아직 당겨 받지 않은 사본에서는 `targets` **조차**
    거짓이다 — 원격에 brief 가 있는데 exit 2('문서 없음, 정상')를 낸다. 그 2 를
    믿고 건너뛰면 게이트는 PC 를 쪼개는 순간 조용히 꺼진다.

    그래서 이 테스트는 **진짜 클론 둘**로 돈다. 흉내로는 그 창을 재현할 수 없다.
    """

    def setUp(self):
        try:
            if subprocess.run(["git", "--version"],
                              capture_output=True).returncode != 0:
                self.skipTest("git 이 돌지 않는다")
        except OSError:
            self.skipTest("git 이 없다")

    def _git(self, *args, cwd):
        proc = subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t",
             "-c", "init.defaultBranch=main", *args],
            cwd=str(cwd), capture_output=True, text=True)
        self.assertEqual(0, proc.returncode,
                         f"git {' '.join(args)} 실패: {proc.stderr}")
        return proc.stdout.strip()

    def _harness(self, root: Path):
        """`root/plan/` 에 하네스를, `root/` 에 선언과 공유 공간을 둔다."""
        plan = root / "plan"
        (plan / _CFG.name / "bin").mkdir(parents=True)
        (plan / _CFG.name / "bin" / "plan_lint.py").write_text(
            _PLAN_LINT.read_text(encoding="utf-8"), encoding="utf-8")
        (root / "docs" / "product").mkdir(parents=True)
        (root / "docs" / "product" / "README.md").write_text("# 템플릿\n", encoding="utf-8")
        (root / "shared-space.json").write_text(
            '{"briefs": "docs/product", "writer": "planning"}', encoding="utf-8")

    def _two_pcs(self, tmp):
        """bare 원격 + 클론 둘. 기획 PC 와 개발 PC 를 **실제로** 만든다."""
        base = Path(tmp)
        self._git("init", "--bare", "-q", "origin.git", cwd=base)
        seed = base / "seed"
        seed.mkdir()
        self._harness(seed)
        self._git("init", "-q", cwd=seed)
        self._git("add", "-A", cwd=seed)
        self._git("commit", "-qm", "init", cwd=seed)
        self._git("remote", "add", "origin", str(base / "origin.git"), cwd=seed)
        self._git("push", "-q", "origin", "HEAD:main", cwd=seed)
        self._git("symbolic-ref", "HEAD", "refs/heads/main", cwd=base / "origin.git")
        for name in ("pc_a", "pc_b"):
            self._git("clone", "-q", str(base / "origin.git"), name, cwd=base)
        return base / "pc_a", base / "pc_b"

    def _module(self, pc: Path):
        return _load(pc / "plan" / _CFG.name / "bin" / "plan_lint.py")

    def _exit(self, module, argv):
        args = module._build_parser().parse_args(argv)
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return args.func(args)

    def test_기획이_민_brief_를_개발이_안_당기면_멈춘다(self):
        """
        **이 하네스가 닫으려는 바로 그 창.**

        같은 실행에서 `targets` 가 2 를 내는 것도 함께 고정한다 — `sync-state`
        없이도 괜찮다는 오해를 막는 것이 이 테스트의 절반이다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            pc_a, pc_b = self._two_pcs(tmp)

            (pc_a / "docs" / "product" / "voice-brief.md").write_text(
                _CLEAN.read_text(encoding="utf-8"), encoding="utf-8")
            self._git("add", "-A", cwd=pc_a)
            self._git("commit", "-qm", "plan: voice brief", cwd=pc_a)
            self._git("push", "-q", cwd=pc_a)

            dev = self._module(pc_b)
            self.assertEqual(
                2, self._exit(dev, ["targets"]),
                "원격에만 brief 가 있는 상태에서 targets 가 2 가 아니다 — 이 전제가 "
                "깨지면 sync-state 의 존재 이유를 다시 적어야 한다")
            self.assertEqual(
                1, self._exit(dev, ["sync-state", "--fetch"]),
                "뒤처진 사본인데 통과했다 — 이 초록은 지난주 문서에 대한 것이다")

    def test_당겨_받으면_판정한다(self):
        """늘 막는 게이트는 꺼진다 — 맞춘 뒤에는 반드시 통과해야 한다."""
        with tempfile.TemporaryDirectory() as tmp:
            pc_a, pc_b = self._two_pcs(tmp)
            (pc_a / "docs" / "product" / "voice-brief.md").write_text(
                _CLEAN.read_text(encoding="utf-8"), encoding="utf-8")
            self._git("add", "-A", cwd=pc_a)
            self._git("commit", "-qm", "plan: voice brief", cwd=pc_a)
            self._git("push", "-q", cwd=pc_a)
            self._git("pull", "-q", cwd=pc_b)

            dev = self._module(pc_b)
            self.assertEqual(0, self._exit(dev, ["sync-state", "--fetch"]))
            self.assertEqual(0, self._exit(dev, ["targets"]))
            self.assertEqual(0, self._exit(dev, ["check", "--strict"]))

    def test_확인_불가는_뒤처짐과_다른_코드다(self):
        """
        오프라인·upstream 없음을 BLOCK 으로 묶으면 비행기에서 게이트가 꺼진다.
        통과로 묶으면 게이트가 거짓말을 한다. 그래서 **셋째 코드**가 있다.

        여기서 보는 것은 셋 중 **upstream 없음** 갈래다 — 나머지 둘(오프라인 ·
        git 아님)은 아래 두 테스트가 각각 본다. 한 테스트로 묶으면 갈래 하나가
        조용히 0 으로 바뀌어도 나머지가 가려 준다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "solo"
            root.mkdir()
            self._harness(root)
            self._git("init", "-q", cwd=root)
            self._git("add", "-A", cwd=root)
            self._git("commit", "-qm", "init", cwd=root)
            self.assertEqual(2, self._exit(self._module(root),
                                           ["sync-state", "--fetch"]),
                             "upstream 이 없는데 0 이나 1 을 냈다")

    def test_원격에_닿지_못하면_확인_불가다(self):
        """
        **오프라인 갈래** — upstream 은 있는데 `fetch` 가 실패한다.

        이 갈래가 조용히 0 이 되면 비행기·사내망에서 돌린 인계가 *내 사본*을
        원격이라고 믿고 초록을 낸다. 1 이 되면 네트워크 없는 날 게이트가 늘
        막히고, **늘 막는 게이트는 꺼진다**. 그래서 2 여야 한다.

        원격을 **지우지 않고 주소만** 닿지 못하는 곳으로 돌린다 — 파일을 지우면
        '원격이 사라진 리포' 라는 다른 사실을 재게 된다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            _pc_a, pc_b = self._two_pcs(tmp)
            self._git("remote", "set-url", "origin",
                      str(Path(tmp) / "닿지-않는-원격.git"), cwd=pc_b)
            module = self._module(pc_b)
            self.assertEqual(
                2, self._exit(module, ["sync-state", "--fetch"]),
                "fetch 가 실패했는데 0(최신) 이나 1(뒤처짐) 을 냈다 — 둘 다 "
                "확인하지 못한 것을 확인했다고 말하는 것이다")
            # `--fetch` 없이 부르면 '마지막으로 가져온 시점 기준' 으로 말할 수
            # 있다 — 네트워크를 쓰지 않으므로 여기선 판정이 선다 (ADR-028 결정 6).
            self.assertEqual(
                0, self._exit(module, ["sync-state"]),
                "fetch 없이 부르는 길까지 막혔다 — 그러면 에이전트의 일상 조회가 "
                "네트워크에 묶인다")

    def test_git_리포가_아니면_확인_불가다(self):
        """
        **git 아님 갈래** — 공유 공간이 리포 밖이다 (NFS·내려받은 사본 등).

        여기서도 0 으로 때우면 게이트가 거짓말을 하고, 1 로 때우면 git 을 쓰지
        않는 배치에서 인계가 영영 막힌다. 두 쪽 다 게이트를 못 쓰게 만든다.

        `.git` 을 **빈 디렉토리로** 둔다 — 선언을 훑는 경계(`_declarations`)는
        생기지만 git 리포는 아니다. 경계가 없으면 테스트가 돌아가는 머신의 상위
        디렉토리를 주워 와서 무엇을 재는지 알 수 없게 된다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            if subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=tmp,
                              capture_output=True).returncode == 0:
                self.skipTest("임시 디렉토리가 이미 git 리포 안이다 — '리포 밖' 을 "
                              "만들 수 없으므로 재는 것이 달라진다")
            root = Path(tmp) / "nogit"
            root.mkdir()
            self._harness(root)
            (root / ".git").mkdir()     # 훑기 경계만 — 리포는 아니다
            self.assertEqual(
                2, self._exit(self._module(root), ["sync-state", "--fetch"]),
                "공유 공간이 git 리포 밖인데 0 이나 1 을 냈다")


def _is_wiring_copy(rel: str) -> bool:
    """추적 경로가 **배선 사본**인가 — 이름이 `handoff.md` 이고 하네스 소유 경로 안.

    폭이 두 번 틀렸고 **두 번 다 커밋된 테스트가 없었다**:

    - **좁았을 때** (`commands/handoff.md` 로 끝나는 것만): 렌더 잔여물 디렉토리의
      사본을 원리적으로 못 봤고, 그래서 배선 없는 사본이 커밋에 들어갔다. 그것을
      막으라고 둔 단언은 이 필터 **뒤**에 있어서 공회전이었다 (F044 8차 MUST-2)
    - **넓었을 때** (이름만): 다운스트림이 자기 `docs/handoff.md`(인수인계 문서
      같은 것)를 두면 배선이 없다고 **매 handoff 마다 exit 1** 을 낸다. AC5 가
      금지하는 바로 그것이다 (9차 SHOULD-1)

    하네스 설정은 점으로 시작하는 디렉토리(`.claude/`·`.opencode/`·`.codex/`)에
    산다는 규약을 쓴다 — 호스트가 늘어도 **목록을 고치지 않고** 따라간다.

    **술어는 여기 하나다.** 도출하는 쪽과 그 폭을 지키는 쪽이 같은 함수를 봐야
    한쪽만 고쳐지는 일이 없다.
    """
    parts = PurePosixPath(rel).parts
    return parts[-1] == "handoff.md" and any(p.startswith(".") for p in parts[:-1])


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
            return {}, []       # 개발 하네스 밖 — 비교할 레지스트리 자체가 없다
        module = _load(lint)
        roots, found = {}, []
        for label, root in module._co_roots().items():
            tracked = module._co_tracked(root)
            if tracked is None:
                # git 이 아닌 배치 — '추적되는 내용' 이라는 계약이 없다. 전엔
                # `for rel in None` 으로 **TypeError** 였고, 그래서 "단독 배포
                # 26 OK" 는 git 커밋된 트리에서만 참이었다 (F044 5차 SHOULD-3).
                continue
            roots[label] = root
            found += [(label, root / rel) for rel in tracked if _is_wiring_copy(rel)]
        return roots, found

    def test_템플릿_트리가_없으면_루트는_MAIN_하나다(self):
        """
        `_co_roots` 의 가드를 **커밋된 테스트가** 지킨다 (F044 5차 SHOULD-3).

        가드가 사는 조건(`src/harness_template/` 부재)이 메타 리포에는 없다.
        그래서 메타 리포에서 가드를 빼도 아무것도 실패하지 않았다 — 고친 것을
        아무도 지켜 주지 않는 상태였다. 조건을 **만들어서** 지킨다.
        """
        repo = (_HARNESS_ROOT / "..").resolve()
        lint = repo / ".claude" / "bin" / "lint.py"
        if not lint.is_file():
            self.skipTest("개발 하네스 밖 — 지킬 `lint.py` 가 없다")
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "repo" / ".claude" / "bin"
            fake.mkdir(parents=True)
            copy = fake / "lint.py"
            copy.write_bytes(lint.read_bytes())
            module = _load(copy)
            self.assertFalse(module._HT.is_dir(),
                             "모사 트리에 템플릿이 있으면 이 테스트는 아무것도 안 본다")
            self.assertEqual(
                ["MAIN"], sorted(module._co_roots()),
                "템플릿 트리가 없는 배치에서 루트가 MAIN 하나가 아니다 — 가드가 "
                "빠졌으면 여기서 FileNotFoundError 로 죽는다")

    def test_도출이_하네스_밖_handoff_는_빼고_안쪽은_전부_잡는다(self):
        """
        `_handoff_copies` 의 **고르는 폭**을 양방향으로 고정한다 (F044 9차 SHOULD-1·3).

        이 폭은 두 번 틀렸고 **두 번 다 커밋된 테스트가 없었다**:

        - 좁았을 때 (`commands/handoff.md` 로 끝나는 것만) — 렌더 잔여물 디렉토리의
          사본을 원리적으로 못 봤고, 그래서 배선 없는 사본이 커밋에 들어갔다 (8차 MUST-2)
        - 넓었을 때 (이름만) — 다운스트림의 `docs/handoff.md` 를 배선 사본으로 보고
          **매 handoff 마다 exit 1** 을 냈다. AC5 가 금지하는 바로 그것이다 (9차 SHOULD-1)

        메타 리포에는 둘 중 어느 조건도 없다 — 추적된 `handoff.md` 가 전부
        `.claude/`·`.opencode/` 의 `commands/` 아래다. 그래서 **조건을 만들어서**
        지킨다 (`_co_roots` 가드와 같은 방법).
        """
        repo = (_HARNESS_ROOT / "..").resolve()
        lint = repo / ".claude" / "bin" / "lint.py"
        if not lint.is_file():
            self.skipTest("개발 하네스 밖 — 지킬 `lint.py` 가 없다")
        wired = (_HARNESS_ROOT / ".." / ".claude" / "commands" / "handoff.md").resolve()
        if not wired.is_file():
            self.skipTest("배선 원본이 없다")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            cases = {
                # 안쪽 — 전부 도출돼야 한다
                ".claude/commands/handoff.md": True,     # 정상 배선
                ".opencode/commands/handoff.md": True,   # 다른 호스트의 렌더본
                ".opencode/_scratch/handoff.md": True,   # 8차의 그 잔여물 모양
                # 바깥 — 도출되면 안 된다
                "docs/handoff.md": False,                # 다운스트림의 인수인계 문서
                "handoff.md": False,                     # 루트 직속
            }
            for rel in cases:
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(wired.read_bytes())
            (root / ".claude" / "bin").mkdir(parents=True, exist_ok=True)
            (root / ".claude" / "bin" / "lint.py").write_bytes(lint.read_bytes())
            for cmd in (["init", "-q"], ["add", "-A"],
                        ["-c", "user.email=t@t", "-c", "user.name=t",
                         "commit", "-qm", "fixture"]):
                if subprocess.run(["git", *cmd], cwd=root,
                                  capture_output=True).returncode:
                    self.skipTest("모사 리포를 만들 수 없다 — git 이 없거나 막혔다")
            module = _load(root / ".claude" / "bin" / "lint.py")
            tracked = module._co_tracked(root)
            self.assertIsNotNone(tracked, "모사 리포가 git 으로 안 잡힌다")
            picked = {rel for rel in tracked if _is_wiring_copy(rel)}
            for rel, expected in cases.items():
                with self.subTest(경로=rel):
                    self.assertEqual(
                        expected, rel in picked,
                        f"`{rel}` 를 {'빠뜨렸다' if expected else '잘못 집었다'} — "
                        "안쪽을 빠뜨리면 배선 없는 사본이 조용히 들어가고, 바깥을 "
                        "집으면 다운스트림이 매 handoff 마다 거짓 실패를 본다")

    def test_handoff_는_자기_glob_을_쓰지_않고_targets_에_묻는다(self):
        """배선 사본 **전부**가 조건을 검사기에 묻고 종료 코드를 세 갈래로 읽는가."""
        roots, copies = self._handoff_copies()
        if not roots:
            self.skipTest("개발 하네스 밖이거나 git 배치가 아니다 — 레지스트리가 없다")
        for label, path in copies:
            # **코드 펜스 안**만 본다. 펜스 밖 산문은 '왜 그 glob 을 더 이상 쓰지
            # 않는지' 를 설명하며 그 문자열을 인용한다.
            fences = "\n".join(re.findall(r"^```(?:bash)?\n(.*?)^```",
                                          path.read_text(encoding="utf-8"),
                                          re.MULTILINE | re.DOTALL))
            # 라벨에 **경로**를 쓴다 — 이름으로 고르게 되면서 라벨이 전부
            # `handoff.md` 가 됐고, 사본이 여럿인 루트(`localllm` 은 `.claude/` 와
            # `.opencode/` 둘)에서 어느 것이 걸렸는지 알 수 없었다 (9차 SHOULD-1).
            with self.subTest(사본=f"{label}:{path.relative_to(roots[label])}"):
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

    def test_게이트가_기획_하네스_이름을_고정_문자열로_보지_않는다(self):
        """
        대상이 **도출**인가 고정 이름인가 (ADR-026 결정 24).

        전 판은 디렉토리 이름(`planning-harness`)과 설정 디렉토리(`.claude/bin`)를
        둘 다 고정 문자열로 봤다. 그래서 기획=Codex · 개발=Claude Code **복합
        구성**에서 게이트가 영영 안 걸렸다 — 조건이 거짓이라 아무 출력 없이
        통과한다. '기획 문서가 없다' 와 '배선이 없다' 가 똑같아 보이는 모양이고,
        이 리포가 반복해서 고발해 온 fail-open 이다 (실측: 옛 블록 출력 0행 ·
        exit 0 / 새 블록 2 BLOCK 보고).

        호스트가 늘 때마다 여기에 이름을 더하는 길을 막는 것이 목적이다 —
        더하는 사람이 없으면 그 호스트의 게이트만 조용히 꺼진다.
        """
        roots, copies = self._handoff_copies()
        if not roots:
            self.skipTest("개발 하네스 밖이거나 git 배치가 아니다 — 레지스트리가 없다")
        for label, path in copies:
            fences = "\n".join(re.findall(r"^```(?:bash)?\n(.*?)^```",
                                          path.read_text(encoding="utf-8"),
                                          re.MULTILINE | re.DOTALL))
            # **주석을 걷어낸다.** 게이트 블록의 주석은 옛 고정 문자열을 인용해
            # *왜 더 이상 그것을 쓰지 않는지* 설명한다 — 그 설명이 가장 값진
            # 부분이고, 설명을 지워야 통과하는 가드는 설명을 지우게 만든다.
            # (`${VAR#*/}` 의 `#` 는 공백/줄머리 앞이 아니라 살아남는다.)
            code = re.sub(r"(?m)(?:^|(?<=\s))#.*$", "", fences)
            with self.subTest(사본=f"{label}:{path.relative_to(roots[label])}"):
                self.assertNotRegex(
                    code, r"-d\s+planning-harness",
                    "게이트가 기획 하네스 **디렉토리 이름**을 고정으로 본다 — "
                    "이름이 다른 포트(Codex 판)는 영영 안 걸린다")
                self.assertNotRegex(
                    code, r"\.\w+/bin/plan_lint\.py",
                    "게이트가 **설정 디렉토리**를 고정으로 본다 (`.claude/bin` 류) — "
                    "다른 호스트의 포트는 찾아 놓고도 못 부른다")
                self.assertRegex(
                    code, r"for\s+\w+\s+in\s+\S*\*\S*plan_lint\.py",
                    "게이트가 대상을 도출하지 않는다 — 검사기의 **존재**로 찾아야 "
                    "호스트가 늘어도 손댈 곳이 없다")

    def test_도출된_사본이_배치의_루트_전부를_덮는다(self):
        """
        도출이 실제 트리를 덮는가 — '대상 0' 을 조용한 성공으로 읽지 않는다.

        기대는 **루트 선정에서 꺼낸다**. 전 판은 `>= 2` 라는 숫자를 적어 뒀고,
        그래서 템플릿 트리 없이 하네스 한 벌만 가져간 다운스트림(루트 = MAIN
        하나)에서 거짓 실패했다 (F044 4차 SHOULD-2). 배선이 빠진 변형은 여전히
        **그 변형 이름으로** 걸린다 — 느슨해진 것이 아니라 배치를 따라간다.

        **skip 은 루트가 0 일 때만이다** (5차 SHOULD-3). 전엔 `copies` 가 비면
        건너뛰었고, 그래서 `lint.py` 는 있는데 handoff 사본이 하나도 없는 트리가
        `skipped` 로 조용히 지나갔다 — docstring 의 "대상 0 을 조용한 성공으로
        읽지 않는다" 와 정면으로 어긋났다. 지금은 그 배치에서 **실패한다.**
        """
        roots, copies = self._handoff_copies()
        if not roots:
            self.skipTest("개발 하네스 밖이거나 git 배치가 아니다 — 레지스트리가 없다")
        self.assertIn("MAIN", roots, "메인 루트를 도출하지 못했다")
        self.assertEqual(
            sorted(roots), sorted({label for label, _ in copies}),
            "배선 사본이 없는 루트가 있다 — 그 변형의 handoff 는 기획 게이트를 "
            "부르지 않으므로, 그 변형을 가져간 다운스트림에서만 조용히 꺼진다")
        # 전 판은 여기서 특정 디렉토리 이름을 금지했는데, 그 이름은 `commands/`
        # 필터에 이미 걸러진 뒤라 **원리적으로 못 걸렸다** (8차 MUST-2). 이름을
        # 금지하는 대신 도출을 넓혔다 — 커밋된 `handoff.md` 는 전부 이 메서드에
        # 들어오고, 배선이 없으면 위 테스트가 **그 경로 이름으로** 실패한다.
        self.assertTrue(copies, "handoff 사본을 0 건 도출했다 — 대상 0 은 통과가 아니다")


# ---------------------------------------------------------------------------
# 3층 — 변이 관측 (도출 도구는 여기 하나다)
# ---------------------------------------------------------------------------

#: 판정 라벨의 **이름**. 값과 이름이 같으므로(`BLOCK = "BLOCK"`) 검사기의 순서표에서
#: 도출한다 — 손 목록을 두면 라벨이 늘 때 조용히 낡는다. 이름을 바꿔 값만 남기면
#: 그 자리는 '풀리지 않는 라벨 인자' 로 **걸린다** (조용히 빠지지 않는다).
_LABEL_NAMES = frozenset(pl._ORDER)

#: 한 단계 낮춘다 — **순서표에서 도출한다** (F045 AC4 의 '라벨 전체').
#: 전 판은 `{BLOCK: CONCERN, CONCERN: INFO}` 를 손으로 적었고, 그래서 INFO 판정
#: 셋(미측정 draft · 절 제목 불일치 · 5절 못 읽음)이 관측 밖이었다 — '라벨 전체로
#: 넓혔다' 는 주장이 문면에서만 참이었다. 가장 낮은 라벨(PASS)은 더 낮출 자리가
#: 없어 빠진다. 한 단계만 낮추는 이유: 작은 변이일수록 생존이 쉬워 관측이 엄격해진다.
_RANKED = sorted(pl._ORDER, key=pl._ORDER.get)
_LOWER = {label: _RANKED[index + 1] for index, label in enumerate(_RANKED[:-1])}


def _line_starts(source: str) -> list:
    """각 줄의 시작 오프셋."""
    starts, pos = [], 0
    for line in source.splitlines(keepends=True):
        starts.append(pos)
        pos += len(line)
    return starts


def _offset_of(node, source: str, starts: list) -> int:
    """AST 노드의 **문자** 오프셋.

    `col_offset` 은 UTF-8 **바이트** 열이다 — 한글이 앞에 있는 줄에서는 글자
    수와 다르고, 그대로 쓰면 변이가 엉뚱한 자리를 덮어쓴다.
    """
    begin = starts[node.lineno - 1]
    line = source[begin:].split("\n", 1)[0]
    return begin + len(line.encode()[:node.col_offset].decode())


def _label_names_of(expr, scope: dict):
    """
    라벨 인자를 **라벨 이름 노드들**로 푼다. 풀지 못하면 None.

    푸는 것은 둘뿐이다:

    - 라벨 상수 그대로 — `_issue(checker, BLOCK, …)`
    - **등재된 지역 변수** — 같은 함수 안의 대입이고 그 식이 라벨 이름들로만 된 것
      (`label = BLOCK if strict else (CONCERN if … else INFO)`)

    그 밖(문자열 · 구독 · 순회 변수 · 호출)은 **등재가 아니다.** 그런 형태로
    리팩터하면 변이가 그 판정을 못 보기 때문이다 — 추출 정규식이 그랬고, 그래서
    판정을 `_issue(checker, "BLOCK", …)` 로 바꾸고 결함 도출을 지우는 것만으로
    스위트가 **전부 통과**했다 (F045 리뷰 MUST-1 실측).
    """
    if isinstance(expr, ast.Name):
        if expr.id in _LABEL_NAMES:
            return [expr]
        value = scope.get(expr.id)
        # 한 번만 따라간다 — 변수에서 변수로 이어지는 사슬은 '등재' 가 아니다
        return None if value is None else _label_names_of(value, {})
    if isinstance(expr, ast.IfExp):
        picked = [_label_names_of(part, scope) for part in (expr.body, expr.orelse)]
        return None if None in picked else picked[0] + picked[1]
    return None


def _issue_sites(source: str) -> tuple:
    """
    판정이 나는 자리를 **토큰이 아니라 AST 에서** 도출한다 (F045 AC5 / 리뷰 MUST-1).

    돌려주는 것은 셋이다:

    - **변이 자리** `[(오프셋, 라벨)]` — 한 단계 낮출 수 있는 라벨 이름의 위치
    - **위반** `[(행, 사유)]` — 라벨 인자를 풀지 못한 `_issue` 호출
    - **푼 방식** `[(행, 방식)]` — 도출이 공회전하지 않는지 보려고

    토큰을 분류하던 전 판은 두 군데서 샜다: 문자열 안의 라벨을 '문서·주석' 으로,
    `[BLOCK][0]`·`(BLOCK)`·튜플 순회를 '비교' 로 읽었다. 분류 규칙을 늘리는 것으로는
    닫히지 않는다 — **문법은 또 생긴다.** 그래서 '판정을 내는 호출' 쪽에서 센다.
    """
    starts = _line_starts(source)
    spots, bad, resolved = set(), [], []

    def visit(node, scope):
        if isinstance(node, ast.FunctionDef):
            scope = {target.id: inner.value
                     for inner in ast.walk(node) if isinstance(inner, ast.Assign)
                     for target in inner.targets if isinstance(target, ast.Name)}
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "_issue"):
            arg = (node.args[1] if len(node.args) > 1 else
                   next((kw.value for kw in node.keywords if kw.arg == "label"), None))
            if arg is None:
                bad.append((node.lineno, "라벨 인자가 없다"))
            else:
                found = _label_names_of(arg, scope)
                if found is None:
                    bad.append((arg.lineno,
                                f"라벨 인자가 {type(arg).__name__} 다 — 라벨 상수도 "
                                "등재된 지역 변수도 아니라 변이가 이 판정을 못 본다"))
                else:
                    resolved.append((arg.lineno, "라벨 상수"
                                     if isinstance(arg, ast.Name)
                                     and arg.id in _LABEL_NAMES else "등재된 지역 변수"))
                    spots.update((_offset_of(name, source, starts), name.id)
                                 for name in found if name.id in _LOWER)
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(ast.parse(source), {})
    return sorted(spots), sorted(bad), sorted(resolved)


def _label_key_sites(source: str) -> list:
    """
    `_issue` **밖**에서 판정 dict 의 `"label"` 키를 **쓰는** 자리 — `[(행, 사유)]`.

    위 도출은 '`_issue` 를 부르는 판정' 만 본다. 그래서 반대쪽을 함께 막는다:
    판정 dict 를 손으로 짓거나 라벨을 나중에 갈아끼우면 같은 구멍이 다시 난다.
    **읽는 것**(`r["label"] == BLOCK`)은 그대로 둔다 — 집계·출력이 그것을 쓴다.
    """
    out = []

    def visit(node, inside):
        here = inside or (isinstance(node, ast.FunctionDef) and node.name == "_issue")
        if not here:
            if isinstance(node, ast.Dict):
                out.extend((node.lineno, "dict 리터럴에 `label` 키")
                           for key in node.keys
                           if isinstance(key, ast.Constant) and key.value == "label")
            if (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
                    and isinstance(node.slice, ast.Constant)
                    and node.slice.value == "label"):
                out.append((node.lineno, '`["label"] =` 대입'))
        for child in ast.iter_child_nodes(node):
            visit(child, here)

    visit(ast.parse(source), False)
    return sorted(out)


# ---------------------------------------------------------------------------
# 줄머리 표식 판별식의 도출 (ADR-026 결정 20 / F045 AC8 ①)
# ---------------------------------------------------------------------------

#: 렌더 표식 — 이 글자를 **품은** 리터럴은 전부 목록에 든다.
_MARKS = ("#", "|", "`", "~")


def _literals(node) -> list:
    """상수 문자열 · f-string 의 상수 조각 · **튜플 원소**를 평탄하게 돌려준다.

    튜플을 버리면 `line.startswith(("#", "|"))` 가 통째로 안 보인다 (리뷰 MUST-2).
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return ["".join(part.value for part in node.values
                        if isinstance(part, ast.Constant)
                        and isinstance(part.value, str))]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [text for element in node.elts for text in _literals(element)]
    return []


def _mark_inventory(source: str) -> dict:
    """
    소스의 **줄머리 표식 리터럴**을 전수로 도출한다 — `{(이름, 리터럴): 행}`.

    도메인은 `re.*` 의 첫 인자와 `.startswith(…)` 의 인자다 (AC8 ① 이 선언한 그것).
    거르는 기준은 **표식을 품었는가** 하나다 — 전 판은 `^` 뒤에서 '처음 요구되는
    리터럴 문자' 를 손 정규식으로 **추측**했고, 그래서 선언한 도메인 안에서조차
    셋이 샜다 (리뷰 MUST-2 실측, 셋 다 `58 OK`):

    - `line.startswith(("#", "|"))` — 튜플 인자를 버렸다
    - `re.compile(r"^\\s{0,3}#{1,6}[ \\t]")` — `\\s{0,3}` 의 반복 지정자에서 멈췄다
    - `re.compile(r"(?m)^#{3,}")` — `^` 로 시작하지 않아 도메인 밖으로 읽혔다

    정규식의 뜻을 맞히는 일은 정규식 엔진의 몫이지 도출기의 몫이 아니다.
    맞히려 들면 **맞히지 못한 형태가 조용히 샌다** — 그것이 세 라운드의 모양이었다.
    대가로 교대(`|`)·문자 집합의 `#` 처럼 표식이 아닌 리터럴도 목록에 드는데,
    그것은 `_EXPECTED_MARKS` 에 **사유와 함께** 등재해 둔다. 지나치게 많이 보는
    쪽은 등재로 처분되지만, 적게 보는 쪽은 아무도 모른다.

    이름은 모듈 수준이면 변수명, 함수 안이면 함수명이다. **리터럴을 키에 함께**
    두므로 같은 함수에 판별식이 하나 늘어도 새 키가 되어 걸린다 (행 번호로
    고정하면 윗줄 하나만 늘어도 기대가 낡는다).
    """
    found: dict = {}

    def asked(node) -> list:
        """이 호출이 묻는 리터럴들 (아니면 빈 목록)."""
        func = node.func
        if not isinstance(func, ast.Attribute) or not node.args:
            return []
        if isinstance(func.value, ast.Name) and func.value.id == "re":
            return _literals(node.args[0])
        return _literals(node.args[0]) if func.attr == "startswith" else []

    def visit(node, scope, inside):
        name, nested = scope, inside
        if isinstance(node, ast.FunctionDef):
            name, nested = node.name, True
        elif (isinstance(node, ast.Assign) and not inside
                and isinstance(node.targets[0], ast.Name)):
            name = node.targets[0].id
        if isinstance(node, ast.Call):
            for text in asked(node):
                if any(mark in text for mark in _MARKS):
                    found[(name, text)] = node.lineno
        for child in ast.iter_child_nodes(node):
            visit(child, name, nested)

    visit(ast.parse(source), "<module>", False)
    return found


#: 표식 리터럴의 **전수 목록과 역할**. 늘면 `LineMarkInventoryTest` 가 그 이름으로
#: 실패한다. '읽는다' 는 여럿일 수 있다. **'보인다' 는 표식마다 하나여야 한다** —
#: 둘이면 갈리고, 갈린 틈이 곧 '렌더되는데 안 보이는 줄' 이다.
#:
#: '표식 아님' 은 정규식 **교대**(`|`)나 문자 집합 안의 글자라 줄머리를 묻지 않는
#: 리터럴이다. 도출기가 뜻을 맞히지 않기로 한 대가이고, 여기 적어 두는 것이
#: 그 대가를 치르는 방식이다 — 맞히게 만들면 맞히지 못한 형태가 다시 샌다.
_EXPECTED_MARKS = {
    ("_HEADING_LINE_RE", r"^(#+)[ \t]*(.*)$"): "보인다",
    ("_ROW_LINE_RE", r"^\|"): "보인다",
    ("_NODE_RE", r"^###[ \t]+([A-Z])(\d+)[ \t]+—[ \t]*(.*)$"): "읽는다",
    ("_METRIC_ROW_RE", r"^\|[ \t]*(M\d+)[ \t]*\|(.+)$"): "읽는다",
    ("_FENCE_RE", r"^ {0,3}(`{3,}|~{3,})(.*)$"): "펜스",
    ("_CONTAINER_RE", r"^(?:[ \t]*(?:>|[-*+][ \t]|\d+[.)][ \t]))*[ \t]*"): "접두",
    ("_QUALIFIER_RE", r"(이하|이상|미만|초과|까지|내외|±|<=|>=|<|>|~|\+|-)"): "표식 아님",
    ("check_sec", r"[\s\-*·]*(TBD|TODO|작성\s*예정|미정)[\s.\-*·]*"): "표식 아님",
}


# ---------------------------------------------------------------------------
# 3층 — 변이 관측
# ---------------------------------------------------------------------------

class MutationObservationTest(unittest.TestCase):
    """
    판정을 하나씩 **낮춰 보고**, 낮춘 것을 알아채는 기대가 있는지 본다.

    변이는 손으로 고르지 않는다 — `_issue` 호출의 라벨 자리를 **AST 에서 도출해**
    차례로 한 단계 낮춘다 (BLOCK→CONCERN→INFO→PASS). 판정이 늘면 변이도 따라 는다.
    `tests/mutation_guard.py` 가 `lint.py` 전용이라 여기서 자립적으로 한다.

    **대상이 BLOCK 이 아니라 라벨 전체다** (F045 AC4). 전 판은 BLOCK 리터럴만
    걸고 기대도 BLOCK 만 읽어서, CONCERN 판정 일곱이 **전부 제거돼도 통과**했다.
    그 뒤 CONCERN 까지만 넓힌 판에서는 INFO 판정 셋이 같은 이유로 관측 밖이었다 —
    지금은 `_LOWER` 를 검사기의 순서표에서 도출하므로 '라벨 전체' 가 사실이다.
    한 단계만 낮추는 이유: 작은 변이일수록 생존이 쉬우므로 관측이 더 엄격해진다.

    **도출이 정규식이 아니라 AST 인 것이 요점이다** (리뷰 MUST-1). 정규식이던
    전 판에서는 판정을 `_issue(checker, "BLOCK", …)` 로 리팩터하고 결함 도출을
    지우는 것만으로 그 판정이 관측에서 조용히 빠졌다 — 스위트는 `58 OK` 였다.
    """

    def _apply(self, source: str, spot: int, label: str) -> str:
        """그 자리의 라벨을 한 단계 낮춘 소스."""
        return source[:spot] + _LOWER[label] + source[spot + len(label):]

    @staticmethod
    def _expectations(module, clean: str) -> list:
        """`DEFECTS` 의 기대 중 **만족되지 않는** 것들의 이름 (라벨 전부)."""
        return [name for name, transform, checker, label, phrase in DEFECTS
                if not _matches(_judge(module, transform(clean)), checker, label, phrase)]

    def test_모든_판정_라벨이_기대에_걸린다(self):
        """라벨을 하나씩 낮추고, 알아채는 기대가 없으면 그 행으로 실패한다."""
        source = _PLAN_LINT.read_text(encoding="utf-8")
        clean = _CLEAN.read_text(encoding="utf-8")
        spots, _bad, _resolved = _issue_sites(source)
        self.assertGreater(len(spots), 0,
                           "변이 대상을 0 건 찾았다 — 도출이 코드와 어긋났다. "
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
                target = root / f"m{index}" / _CFG.name / "bin" / "plan_lint.py"
                target.parent.mkdir(parents=True)
                target.write_text(text, encoding="utf-8")
                return _load(target)

            # 기준선: 변이 전 모듈이 **모든** 기대를 만족하는가.
            # 하나라도 실패하면 그 기대가 모든 변이를 '죽음' 으로 잘못 처리해
            # 가드 전체가 공회전한다 (첫 판의 실제 실패 모양).
            unmet = self._expectations(_build(-1, source), clean)
            self.assertEqual(
                [], unmet,
                "변이하지 않은 모듈에서 이미 충족되지 않는 기대가 있다 — "
                f"이 기대가 모든 변이를 거짓으로 죽인다: {unmet}")

            for index, (spot, label) in enumerate(spots):
                module = _build(index, self._apply(source, spot, label))
                if not self._expectations(module, clean):
                    survivors.append((index, label, source[:spot].count("\n") + 1))

        self.assertEqual(
            [], survivors,
            f"판정 {len(spots)}건 중 아래를 한 단계 낮췄는데 알아채는 기대가 "
            "없다 — 그 판정은 꺼져 있어도 아무도 모른다:\n"
            + "\n".join(f"  #{i} {lb}→{_LOWER[lb]} ~{ln}행" for i, lb, ln in survivors))


class LabelSiteInventoryTest(unittest.TestCase):
    """
    판정이 나는 자리가 **전수로 도출되는가** (F045 AC5 / 리뷰 MUST-1).

    추출 정규식을 늘리는 것으로는 닫히지 않는 결함이다. 전 판은 토큰을 네 자리
    (변이 지점 · 비교 · 상수 정의 · 문서·주석)로 **분류**했는데, 그 분류기 자신이
    판정 자리를 삼켰다 — 문자열 안의 라벨은 '문서·주석' 으로, `[BLOCK][0]` 과
    `(BLOCK)` 과 튜플 순회는 '비교' 로 읽혔다. 그래서 기존 판정을 그 형태로
    리팩터하고 결함 도출을 지우면 스위트가 **그대로 통과**했다 (실측 `58 OK`).

    그래서 '토큰이 어느 자리인가' 가 아니라 **'판정을 내는 호출이 무엇을 주는가'**
    를 AST 에서 센다. 두 방향이 함께 서야 닫힌다:

    - ① `_issue` 의 라벨 인자가 라벨 상수도, 등재된 지역 변수도 아니면 **그 행으로** 실패
    - ② `_issue` **밖**에서 판정 dict 의 `label` 키를 쓰는 자리가 0
    """

    def test_라벨_인자가_전부_라벨_상수이거나_등재된_지역변수다(self):
        """①  풀리지 않는 라벨 인자가 1건이라도 있으면 그 행으로 실패한다."""
        _spots, bad, _resolved = _issue_sites(_PLAN_LINT.read_text(encoding="utf-8"))
        self.assertEqual(
            [], bad,
            "라벨 인자를 풀지 못한 `_issue` 호출이 있다 — 변이가 그 판정을 못 "
            "보므로 꺼져 있어도 아무도 모른다. 라벨 상수를 그대로 주거나, 같은 "
            f"함수 안에서 라벨들로만 된 식에 대입해 쓴다: {bad}")

    def test_판정_dict_를_issue_밖에서_짓지_않는다(self):
        """②  판정 dict 를 손으로 지으면 `_issue` 도출이 통째로 비켜간다."""
        sites = _label_key_sites(_PLAN_LINT.read_text(encoding="utf-8"))
        self.assertEqual(
            [], sites,
            "`_issue` 밖에서 판정 dict 의 `label` 을 쓴다 — 판정을 내는 길이 "
            f"둘이 되고, 둘째 길은 아무 변이도 받지 않는다: {sites}")

    def test_도출이_공회전하지_않는다(self):
        """
        푸는 길 **둘이 전부 실재하는가** — 하나라도 0 건이면 규칙이 낡은 것이다.

        '등재된 지역 변수' 경로가 죽으면 `label = BLOCK if strict else …` 로 고르는
        판정(미측정 세 단계)이 통째로 안 보인다. 그런데도 ① 은 통과한다 — 풀지
        못한 호출이 '위반' 이 아니라 '없음' 이 되기 때문이다.
        """
        spots, _bad, resolved = _issue_sites(_PLAN_LINT.read_text(encoding="utf-8"))
        self.assertGreater(len(spots), 0, "변이 자리를 0 건 도출했다")
        for way in ("라벨 상수", "등재된 지역 변수"):
            with self.subTest(방식=way):
                self.assertIn(way, [kind for _line, kind in resolved],
                              f"'{way}' 로 풀린 판정이 0 건이다")

    def test_우회_형태를_심으면_걸리거나_변이_자리가_된다(self):
        """
        **음성 대조** — 추출을 피해 가던 형태들이 이제 어떻게 되는가.

        닫히는 길이 둘이고, 어느 쪽인지를 형태마다 적어 둔다. `(BLOCK)` 은
        **괄호가 AST 에 남지 않으므로** 위반이 아니라 그냥 변이 자리가 된다 —
        그것이 닫혔다는 뜻이다. 위반으로 기대하면 통과하지 못할 기대를 적는 것이고,
        그렇다고 안 적으면 그 형태가 닫혔는지 아무도 모른다.
        """
        source = _PLAN_LINT.read_text(encoding="utf-8")
        anchor = "def check_vague(doc: PlanDoc) -> list:"
        self.assertIn(anchor, source, "앵커가 낡았다")
        cases = {
            "문자열 라벨": ('    return [_issue(checker, "BLOCK", doc.rel, "심은 판정")]',
                            "위반"),
            "리스트 인덱싱": ('    return [_issue(checker, [BLOCK][0], doc.rel, "심은 판정")]',
                              "위반"),
            "튜플 상수 인덱싱": ('    _LEVELS = (BLOCK, CONCERN)\n'
                                 '    return [_issue(checker, _LEVELS[0], doc.rel, "심")]',
                                 "위반"),
            "튜플 순회": ('    return [_issue(checker, level, doc.rel, "심은 판정")\n'
                           '            for level in (BLOCK, CONCERN)]',
                           "위반"),
            "괄호": ('    return [_issue(checker, (BLOCK), doc.rel, "심은 판정")]',
                     "변이 자리"),
        }
        for name, (body, expected) in cases.items():
            with self.subTest(형태=name):
                head = f"def _planted(checker, doc):\n{body}\n\n\n"
                planted = source.replace(anchor, head + anchor, 1)
                # 심은 **블록 전체**로 자리를 잡는다 — 이름으로 찾으면 소스 앞쪽에
                # 비슷한 이름이 있을 때 엉뚱한 행을 잡고, 그 실패는 원인을 가린다
                begin = planted[:planted.index(head)].count("\n") + 1
                end = begin + head.count("\n")
                spots, bad, _resolved = _issue_sites(planted)
                hit = {"위반": [line for line, _why in bad],
                       "변이 자리": [planted[:spot].count("\n") + 1
                                     for spot, _label in spots]}
                self.assertTrue(
                    any(begin <= line <= end for line in hit[expected]),
                    f"심은 '{name}' 가 {expected}로 걸리지 않았다 — 그 형태로 "
                    f"리팩터하면 판정이 관측에서 조용히 빠진다 ({begin}~{end}행)")


class LineMarkInventoryTest(unittest.TestCase):
    """
    **렌더되는 줄의 판별 지점이 하나인가** (ADR-026 결정 20 / F045 AC8 ①).

    '판별자를 되돌리는 변이가 죽는다' 는 그것이 관측된다는 것만 보이고 **유일하다는
    것은 보이지 못한다**. 그래서 소스에서 표식 리터럴을 **도출**해 세고, 하나 늘면
    그 식의 **이름으로** 실패시킨다.

    도메인은 `re.*` 의 첫 인자와 `.startswith(…)` 다. 거르는 기준은 표식을
    **품었는가** 하나다 — 전 판은 `^` 뒤의 첫 리터럴 문자를 손 정규식으로
    추측했고, 선언한 도메인 안에서조차 셋이 샜다 (리뷰 MUST-2). 구분선
    판별(`_is_table_separator`)은 줄머리가 아니라 문자 집합을 묻는 것이라 이
    도메인 밖이고, 그래서 그 함수는 이름 하나로 유지한다.
    """

    def test_표식_리터럴_목록이_고정된다(self):
        """**양방향** — 새 판별식이 생기면 그 이름으로, 지워지면 빈자리로 실패한다."""
        found = _mark_inventory(_PLAN_LINT.read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(_EXPECTED_MARKS), sorted(found),
            "표식을 품은 리터럴이 바뀌었다 — 늘었으면 그것이 '판별 지점이 하나' 를 "
            "깨는지 먼저 보고, 의도한 변경이면 이 기대를 같은 커밋에서 고친다")

    def test_보이는_쪽_판별식은_표식마다_하나다(self):
        """
        '읽는 쪽' 은 여럿일 수 있지만 **'보이는 쪽' 은 하나여야 한다.**

        보이는 쪽이 둘이면 둘은 반드시 갈리고, 갈린 틈이 곧 '렌더되는데 아무도
        안 보는 줄' 이다 — 일곱 라운드가 그 틈의 인스턴스였다.
        """
        for mark in ("#", "|"):
            with self.subTest(표식=mark):
                visible = sorted(name for (name, text), role in _EXPECTED_MARKS.items()
                                 if role == "보인다" and mark in text)
                self.assertEqual(
                    1, len(visible),
                    f"'{mark}' 의 보이는 쪽 판별식이 {len(visible)}개다: {visible}")

    def test_도출을_피해_가던_형태를_심으면_그_이름으로_걸린다(self):
        """
        **음성 대조** — 전 판이 흘려보낸 셋이 이제 도출되는가.

        셋 다 심은 채로 스위트가 `58 OK` 였다 (리뷰 MUST-2 실측). 도출기가 코드와
        어긋나면 '하나 늘면 그 식의 이름으로 실패한다' 는 **문면에서만** 참이 된다.
        """
        source = _PLAN_LINT.read_text(encoding="utf-8")
        anchor = "_ROW_LINE_RE = re.compile"
        self.assertIn(anchor, source, "앵커가 낡았다")
        cases = {
            "튜플 인자": ('def _planted(line):\n'
                          '    return line.startswith(("#", "|"))\n\n\n',
                          [("_planted", "#"), ("_planted", "|")]),
            r"\s{0,3} 선행": ('_PLANTED_SPACE_RE = re.compile(r"^\\s{0,3}#{1,6}[ \\t]")\n',
                              [("_PLANTED_SPACE_RE", r"^\s{0,3}#{1,6}[ \t]")]),
            "인라인 플래그": ('_PLANTED_FLAG_RE = re.compile(r"(?m)^#{3,}")\n',
                              [("_PLANTED_FLAG_RE", r"(?m)^#{3,}")]),
        }
        for name, (code, expected) in cases.items():
            with self.subTest(형태=name):
                found = _mark_inventory(source.replace(anchor, code + anchor, 1))
                for key in expected:
                    self.assertIn(key, found,
                                  f"심은 '{name}' 를 도출하지 못했다 — 도출기가 "
                                  "코드와 어긋났고, 그 어긋남은 조용하다")
                    self.assertNotIn(key, _EXPECTED_MARKS,
                                     "기대 목록이 이미 그것을 품고 있다 — 음성 "
                                     "대조가 성립하지 않는다")


if __name__ == "__main__":
    unittest.main(verbosity=2)
