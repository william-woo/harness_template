#!/usr/bin/env python3
"""
plan_lint.py — 기획 산출물(제품 brief) 정합성 검사기.

개발 하네스의 `lint.py` 가 거버넌스 정합성을 보듯, 이 검사기는 **제품 brief 가
합의 가능한 상태인가** 를 본다. 판정 범위는 ADR-026 결정 4 가 정한 경계 안이다 —
**문서를 읽어서 알 수 있는 사실만** 본다 (ADR-025 관통 원칙).

보는 것 / 보지 않는 것:

    본다      ID 가 유일한가 · 지표에 수치·단위·측정수단·기한이 있는가
              · 요구사항이 지표에 닿는가 · 참조가 해소되는가 · 범위가 겹치는가
              · 미해결 가정이 남은 채 status 가 올라갔는가
    안 본다   그 수치가 **옳은 목표인가** · 그 측정수단이 **정말 그것을 재는가**
              · 현재값이 **실제로 측정된 값인가** · 문제 정의가 **진짜 문제인가**

뒤쪽은 판정자(product-manager / reviewer)가 하네스 설정 디렉토리의
`rubrics/plan-review.md` 로 채점한다 — 그 디렉토리 이름은 호스트가 정한다
(`.claude/` · `.codex/`). 이 파일은 루트를 `parents[2]` 로 잡으므로 둘 다에서
그대로 돈다. 검사기를 더 똑똑하게 만들어 덮지 않는다 (ADR-015 결정 8 의 입장 상속).

**형식만 보는 자리의 경계는 rubric 의 "형식만 보는 자리" 표에 등재돼 있다** — 어느
항목을 코드로 닫았고 어느 항목이 판정자 몫인지가 거기 한 곳에 적힌다. 여기 사본을
두지 않는다.

## 렌더되는 줄은 전부 읽히거나 보고된다 (ADR-026 결정 20)

마크다운이 헤딩·표 행으로 **렌더하는** 줄을 검사기가 못 보면, 그 줄에 적은 노드·
지표는 아무도 보지 않는 채로 문서에 남는다. 1~7차 리뷰가 인스턴스를 하나씩 막을
때마다 다음 인스턴스가 다음 라운드를 불렀으므로, 열거 대신 **술어 하나**를 둔다 —
그 문장이 `_RENDER_RULE` 이고 판정 메시지와 `docs/product/README.md` 가 같은
문장을 쓴다.

'읽힌다' 는 **파서가 그 줄의 종류를 정했다**는 뜻이다 (헤딩이면 조각 경계 또는
노드, 표 행이면 지표·헤더·구분선 또는 4절 밖의 비지표 행). 종류를 정하지 못한
줄은 보고된다. 술어의 도메인은 **줄머리 표식**(`#`·`|`·구분선)이라 원시
HTML(`<h3>`·`<table>`)과 setext 밑줄은 덮지 못한다 — 범위 밖임을 README 에
사유와 함께 적는다.

## fail-closed — 이 파일의 존재 이유

"읽지 못했다"(모름)를 "0 건이다"(사실)로 읽지 않는다. 요구사항 절이 있는데
`### R1 — ` 형식을 0 건 읽었다면 그것은 *요구사항이 없는 문서*가 아니라
*우리가 못 읽은 문서*다. 구별하지 않으면 뒤의 검사기가 한꺼번에 공회전한다 —
PLAN-TRACE 는 고아 0건으로, PLAN-SCOPE 는 교집합 ∅ 로, PLAN-MET 은 대상 0 으로
전부 초록이 된다 (ADR-026 결정 3).

문서가 SSOT 이므로 JSON 원장이 공짜로 주던 둘을 **이 파일이 떠안는다**:
키 유일성(PLAN-ID)과 '읽었다' 의 보장(PLAN-PARSE). `json.load` 는 실패하면
예외를 던지지만 정규식은 **0건을 돌려준다**.

사용법:
    python3 plan_lint.py check                      # docs/product/*.md 전부
    python3 plan_lint.py check --target <경로>       # 특정 문서만
    python3 plan_lint.py check --only PLAN-MET      # 특정 검사기만
    python3 plan_lint.py check --strict             # BLOCK 1건이라도 있으면 exit 1
    python3 plan_lint.py sections                   # 필수 절 목록(도출) 출력
    python3 plan_lint.py checkers                   # 검사기 목록(도출) 출력
    python3 plan_lint.py shared                     # 공유 공간 디렉토리(도출) 출력
    python3 plan_lint.py writer                     # brief 를 쓸 수 있는 쪽
    python3 plan_lint.py sync-state --fetch         # 내 사본이 원격과 같은가
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

# ---------------------------------------------------------------------------
# 경로 · 라벨
# ---------------------------------------------------------------------------

_HARNESS_ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------------------
# 공유 공간 — brief 가 **어디 사는가**
#
# 기획과 개발이 다른 PC 에서 돌면 brief 는 두 세션이 함께 보는 유일한 산출물이
# 된다. 그 거처를 양쪽이 각자 적어 두면 **반드시 갈린다** — 이 리포가 되풀이해
# 겪은 실패라 거처를 선언 하나로 모은다 (ADR-028).
#
#     shared-space.json   {"briefs": "docs/product", "writer": "planning"}
#
# `briefs` 는 **선언 파일 기준 상대 경로**다. 그래서 같은 선언이 기획 트리를
# 가리킬 수도, 개발 루트를 가리킬 수도 있다 — 어느 쪽을 공유 공간으로 쓸지는
# 조립 시 정하고, 코드는 **읽기만** 한다.
#
# 선언이 없으면 단독 배치다 — 내 트리의 `docs/product/`. 이것은 fail-open 이
# 아니다. 단독 배치에는 '공유' 할 상대가 없고, 거처가 하나뿐이면 갈릴 수 없다.
# fail-closed 가 걸리는 곳은 **선언이 있는데 해소되지 않을 때**다.
# ---------------------------------------------------------------------------

_SHARED_DECL = "shared-space.json"
_WRITERS = ("planning", "develop")

#: brief 가 트리 안에서 사는 **상대 위치**. 단독 배치의 기본 거처도, 미끼를
#: 훑는 자리도 전부 여기 하나에서 나온다 — 적는 자리가 둘이면 둘은 갈린다.
_PRODUCT_REL = ("docs", "product")


class SharedSpaceError(Exception):
    """공유 공간을 **확정하지 못했다**. 기본값으로 때우지 않는다."""


def _declarations(start: Path) -> list:
    """
    `start` 에서 위로 훑어 공유 공간 선언을 **전부** 모은다.

    하나 찾고 멈추지 않는 이유: 선언이 둘인 배치에서는 가까운 쪽만 보이고, 먼
    쪽을 보고 쓰는 사람과 갈린다. 둘이라는 것 자체가 결함이므로 알려야 한다.

    훑는 경계는 **git 루트**다. 선언은 리포에 속한 사실이고, 리포 밖까지 올라가면
    홈 디렉토리나 `/tmp` 에 우연히 있는 파일이 판정을 바꾼다.
    """
    found = []
    for directory in (start, *start.parents):
        candidate = directory / _SHARED_DECL
        if candidate.is_file():
            found.append(candidate)
        if (directory / ".git").exists():
            break
    return found


def _shared_space() -> tuple:
    """
    brief 가 사는 디렉토리와 **쓰는 쪽**을 확정한다.

    Returns:
        `(briefs: Path, writer: str, source: Path | None)` —
        `source` 가 `None` 이면 선언 없는 단독 배치다.

    Raises:
        SharedSpaceError: 선언이 둘 이상 · 읽지 못함 · 필드 누락 · 가리키는 곳이
            디렉토리가 아님. 전부 **'문서가 0 건이다' 가 아니라 '배치가 틀렸다'** 다.
    """
    decls = _declarations(_HARNESS_ROOT)
    if not decls:
        return (_HARNESS_ROOT.joinpath(*_PRODUCT_REL), "planning", None)
    if len(decls) > 1:
        raise SharedSpaceError(
            "공유 공간 선언이 둘 이상이다 — 어느 쪽이 참인지 코드가 정할 수 없다:\n  "
            + "\n  ".join(str(p) for p in decls))

    source = decls[0]
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SharedSpaceError(
            f"{source} 를 읽지 못했다 — {type(exc).__name__}: {exc}") from exc
    if not isinstance(data, dict):
        raise SharedSpaceError(f"{source} 의 최상위가 객체가 아니다")

    briefs = data.get("briefs")
    writer = data.get("writer")
    if not isinstance(briefs, str) or not briefs.strip():
        raise SharedSpaceError(f'{source} 에 "briefs" 경로가 없다')
    if writer not in _WRITERS:
        raise SharedSpaceError(
            f'{source} 의 "writer" 가 {" | ".join(_WRITERS)} 중 하나가 아니다: {writer!r}')

    path = (source.parent / briefs).resolve()
    if not path.is_dir():
        raise SharedSpaceError(
            f"{source} 가 가리키는 곳이 디렉토리가 아니다: {path}\n"
            "선언했는데 없는 것은 '문서가 0 건' 이 아니라 '배치가 틀렸다' 이다 — "
            "둘을 같게 읽으면 게이트가 조용히 꺼진다")
    return (path, writer, source)


def _briefs_in(directory: Path) -> list:
    """
    `directory` 안의 brief 파일. **brief 의 glob 은 이 함수 하나다.**

    전 판은 `_targets` 와 `_strays` 가 같은 glob 을 **각자** 적고 있었다. 한쪽만
    고치면 '검사 대상' 과 '미끼' 의 경계가 갈리고, 갈린 틈에 있는 문서는 대상도
    미끼도 아니어서 **아무도 보지 않는다**. 같은 사실의 사본을 둘 두지 않는다.

    `README.md` 는 빼는데, 그것은 조립기가 템플릿으로 깔아 두는 파일이기
    때문이다 — 미끼로 치면 조립 직후가 늘 BLOCK 이고 늘 막는 게이트는 꺼진다.
    """
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.glob("*.md") if p.name != "README.md")


def _brief_homes(source: Path | None) -> list:
    """
    이 배치에서 brief 가 **살 수 있는** 자리 전부 (가까운 순 · 중복 제거).

    둘이다 — **내 하네스 트리**와 **선언이 놓인 트리**. 복합 구성은 그 둘을 한
    리포에 앉히고 `shared-space.json` 이 그중 하나를 거처로 고른다. 고르지 않은
    쪽이 곧 **미끼가 남는 자리**다.

    범위를 배치에서 도출하지 않으면 **거처에 따라 판정이 꺼진다**: 전 판은 내
    트리 하나만 봐서, 공유 공간이 기획 쪽인 배치에서는 훑는 곳과 거처가 같아져
    `_strays` 가 원리적으로 빈 목록이었다. 그 배치에서 루트에 남은 미끼는
    `targets` **exit 2('문서 없음 — 정상')** 로 보고됐고, 인계 게이트는 규칙대로
    조용히 통과했다 (F047 리뷰 MUST-1 실측).

    세 트리 이상인 배치(기획 하네스 둘)도 **덮인다** — 인계 게이트가 발견한
    하네스마다 검사기를 부르고, 각 하네스가 '내 트리 + 선언 트리' 를 보므로
    합집합이 전부가 된다. 여기서 리포를 통째로 훑지 않는 이유는 그 walk 가
    배포 트리·빌드 산출물까지 brief 거처 후보로 읽기 때문이다.
    """
    homes = [_HARNESS_ROOT.joinpath(*_PRODUCT_REL)]
    if source is not None:
        homes.append(source.parent.joinpath(*_PRODUCT_REL))
    seen, out = set(), []
    for home in homes:
        key = home.resolve()
        if key not in seen:
            seen.add(key)
            out.append(home)
    return out


def _strays(briefs: Path, source: Path | None) -> list:
    """
    공유 공간 **밖**에 남은 brief.

    공유 공간을 옮기면 옛 거처가 미끼로 남는다. 거기 쓰는 사람과 검사기가 보는
    곳이 갈리고, 갈린 날부터 게이트는 **빈 집합을 판정하며 초록**이다 —
    ADR-026 결정 24 가 복합 구성에서 실측한 바로 그 모양이다.
    """
    target = briefs.resolve()
    return sorted(path for home in _brief_homes(source)
                  if home.resolve() != target
                  for path in _briefs_in(home))


def _brief_dir() -> Path:
    """검사 대상이 사는 디렉토리. 미끼가 있으면 판정하지 않는다 (fail-closed)."""
    briefs, _, source = _shared_space()
    stray = _strays(briefs, source)
    if stray:
        raise SharedSpaceError(
            f"공유 공간은 {briefs} 인데 그 밖에도 brief 가 있다:\n  "
            + "\n  ".join(str(p) for p in stray)
            + "\n거처가 둘이면 판정은 한쪽만 보고, 다른 쪽은 아무도 안 본다. "
              "옮기거나 지우고 다시 부른다")
    return briefs

# 라벨 — 개발 하네스 `lint.py` 와 같은 어휘를 쓴다 (판정을 옮겨 읽을 수 있게)
BLOCK = "BLOCK"
CONCERN = "CONCERN"
INFO = "INFO"
PASS = "PASS"

# 모호 패턴 — `lint.py` 의 `_VAGUE_PATTERNS` 의 **사본이 아니다** (ADR-026 결정 5).
# 개발 쪽은 동작 서술의 모호함("잘 동작한다")을 보고, 기획 쪽은 가치 서술의
# 모호함("사용자가 좋아한다")을 본다 — 별개의 사실이므로 사본 문제가 성립하지 않는다.
#
# 이 목록은 **열거형**이다 (rubric R1). 종료 조건을 여기 적어 둔다:
#   목록을 고정하는 테스트(`test_모호_패턴_목록이_고정된다`)가 있고, 패턴이 늘거나
#   줄면 그 테스트가 **패턴 이름으로** 실패하면 닫는다. 오탐 1건마다 패턴을 더하는
#   라운드는 열지 않는다 — 라벨이 CONCERN 이라 오탐의 비용은 차단이 아니라 소음이다.
_VAGUE_PATTERNS = (
    "빠르게", "빠른", "쾌적", "편리", "직관적", "자연스럽", "개선된", "향상된",
    "최적화", "혁신적", "사용자 친화", "만족도 향상", "대폭", "상당히", "많이",
    "seamless", "intuitive", "better", "faster",
)
_VAGUE_RE = re.compile("|".join(re.escape(p) for p in _VAGUE_PATTERNS), re.IGNORECASE)

# 문서 생애주기 — 뒤로 갈수록 엄격해진다.
# 기획 중인 문서를 게이트가 가로막으면 아무도 안 쓰게 되므로 draft 는 느슨하다.
# `agreed` 로 올리는 것은 **사람의 결정이다** — 에이전트가 이 필드를 올리지 않는다
# (ADR-026 결정 7, 3-C 철칙의 "허용 목록에 넣는 것은 사람의 결정이다" 와 같은 형식).
_STATUSES = ("draft", "review", "agreed")

# 노드 종류: 접두 → (사람이 읽는 이름, 이 노드를 담는 절 번호)
_NODE_KINDS = {
    "U": ("사용자", 1),
    "P": ("문제", 1),
    "R": ("요구사항", 3),
    "A": ("가정", 6),
}

# 절 번호 → 그 절이 담는 노드 접두 (위 표에서 **도출**한다 — 손으로 적지 않는다)
_SECTION_KINDS: dict = {}
for _kind, (_label, _num) in _NODE_KINDS.items():
    _SECTION_KINDS.setdefault(_num, set()).add(_kind)

# 필수 절 — 번호와 제목. 검사기·커맨드·템플릿이 이 하나에서 도출한다.
_REQUIRED_SECTIONS = (
    (1, "문제 / 사용자"),
    (2, "가치 가설"),
    (3, "요구사항"),
    (4, "성공지표"),
    (5, "범위"),
    (6, "가정 · 리스크"),
)

# 성공지표 표의 열 — 수를 세지 않고 이름으로 가리킨다
_METRIC_COLUMNS = ("지표", "현재값", "목표값", "측정수단", "기한")

# 가로 공백만 쓴다 — `\s` 는 개행을 포함해서, 제목이 빈 노드(`### A2 — `)가
# **다음 줄을 제목으로 삼킨다**. 그러면 '제목이 비었다' 판정이 영영 안 걸린다.
_NODE_RE = re.compile(r"^###[ \t]+([A-Z])(\d+)[ \t]+—[ \t]*(.*)$", re.MULTILINE)
_REF_RE = re.compile(r"\[([A-Z])(\d+)\]")
# 범위 항목의 **머리** 참조 — 귀속은 위치가 정한다 (사유 안의 인용과 구별)
_BULLET_REF_RE = re.compile(r"^\s*[-*]\s*\[([A-Z])(\d+)\]", re.MULTILINE)
_METRIC_ROW_RE = re.compile(r"^\|[ \t]*(M\d+)[ \t]*\|(.+)$", re.MULTILINE)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")
# 비교·한정 어휘 — 단위를 추출할 때 걷어낸다
_QUALIFIER_RE = re.compile(r"(이하|이상|미만|초과|까지|내외|±|<=|>=|<|>|~|\+|-)")
# 가정의 해소 근거 — '근거' 라는 **글자**가 아니라 `근거:` 뒤의 내용을 요구한다.
# 전 판은 `"근거" not in state` 라, `상태: 해소 — 근거 없음` 이 통과했다 (F045 ㄱ).
#
# `\S` 가 아니라 `[^\s)）]` 인 이유 (F045 리뷰 SHOULD-1): 표준 서식이
# `해소(근거: …)` 라서 `\S` 는 **닫는 괄호에 걸린다** — `해소(근거: )` 와
# `해소(근거:)` 가 통과했고, 그러면 판정 메시지의 "`근거:` 뒤의 **내용**을 본다"
# 가 하필 표준 서식에서 거짓이 된다.
_EVIDENCE_RE = re.compile(r"근거[ \t]*[:：][ \t]*[^\s)）]")

# ---------------------------------------------------------------------------
# 렌더되는 줄의 판별 — **여기 하나다** (ADR-026 결정 20)
#
# 마크다운은 컨테이너(인용 `>` · 목록 표지 · 들여쓰기) 안쪽을 그대로 렌더한다.
# 그래서 '보인다' 의 판별은 **접두를 벗긴 뒤** 줄머리 표식을 묻는 것 하나로 모은다.
# 모양을 하나씩 열거하면 다음 모양이 다음 라운드를 부른다 — 일곱 라운드가 그랬다.
# ---------------------------------------------------------------------------

#: 문면과 코드가 **같은 문장**을 쓴다. `docs/product/README.md` 가 이 문자열을
#: 그대로 싣고, 테스트가 그 포함을 고정한다 — 계약과 집행이 떨어지지 않게 (F045 ㅅ).
_RENDER_RULE = ("컨테이너 접두(`>` · 목록 표지 · 들여쓰기)를 벗긴 뒤 `#` 로 "
                "시작하거나, `|` 로 시작하거나, 구분선 블록에 속하는 줄은 "
                "**읽히거나 보고된다**")

_CONTAINER_RE = re.compile(r"^(?:[ \t]*(?:>|[-*+][ \t]|\d+[.)][ \t]))*[ \t]*")
#: **헤딩 판별은 이 식 하나다** — 레벨과 나머지를 함께 돌려준다.
_HEADING_LINE_RE = re.compile(r"^(#+)[ \t]*(.*)$")
#: **표 행 판별은 이 식 하나다** — 줄머리 `|`.
_ROW_LINE_RE = re.compile(r"^\|")
#: 코드 펜스 — 들여쓰기 3칸까지 (4칸은 마크다운에서 들여쓴 코드 블록이지 펜스가 아니다)
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
#: 번호 절의 제목 자리 (`#` 를 벗긴 나머지에 묻는다 — 헤딩 판별을 두 번 적지 않는다)
_NUMBERED_RE = re.compile(r"^(\d+)\.[ \t]*(.+?)[ \t]*$")
#: 노드의 머리 토큰 — 아는 접두+숫자. 접두는 `_NODE_KINDS` 에서 도출한다.
_NODE_TOKEN_RE = re.compile(r"\**[ \t]*([" + "".join(sorted(_NODE_KINDS)) + r"])(\d+)\b")
#: 지표 ID 칸의 꼴 — `M` 바로 뒤 숫자. `MAU7`·`V2` 는 안 걸리고 `M3x`(오타)는 걸린다.
_METRIC_ID_RE = re.compile(r"\**[ \t]*[Mm]\d")


def _bare(line: str) -> str:
    """컨테이너 접두(인용 `>` · 목록 표지 · 들여쓰기)를 벗긴 줄."""
    return _CONTAINER_RE.sub("", line, count=1)


def _heading_of(line: str):
    """헤딩이면 `(레벨, 제목 자리)`, 아니면 None. **헤딩 판별은 여기서만 한다.**"""
    found = _HEADING_LINE_RE.match(_bare(line))
    return (len(found.group(1)), found.group(2)) if found else None


def _is_node_slot(line: str) -> bool:
    """노드가 사는 자리의 헤딩인가 — `###` 이상. 인용·목록 안도 렌더되므로 센다."""
    head = _heading_of(line)
    return bool(head and head[0] >= 3)


def _looks_like_node(line: str) -> bool:
    """노드처럼 **보이는** 헤딩인가 — 머리 토큰이 아는 접두+숫자.

    레벨을 묻지 않는 이유 (F045): `## R4 — 제목` 은 `#` 하나가 모자라 노드로
    읽히지 않는데, 전 판은 `#{3,}` 를 요구해서 **보고도 되지 않았다** — 조각
    경계로 삼켜져 판정이 통째로 꺼졌다.
    """
    head = _heading_of(line)
    return bool(head and _NODE_TOKEN_RE.match(head[1]))


def _is_row(line: str) -> bool:
    """표 행인가 — 접두를 벗긴 줄머리가 `|`. **행 판별은 여기서만 한다.**"""
    return bool(_ROW_LINE_RE.match(_bare(line)))


def _cells(line: str) -> list:
    """표 행의 칸. 줄머리 `|` 를 요구하지 않는다 — 마크다운이 요구하지 않는다."""
    return [c.strip() for c in _bare(line).strip().strip("|").split("|")]


def _looks_like_metric_row(line: str) -> bool:
    """4절 **밖**에서 '지표 행처럼 보이는가'.

    ID 꼴만 보면 `| M2M | machine-to-machine |` 같은 **용어 행**이 걸린다 (F045 AC9).
    더 좁히면(`M\\d+` 뒤 비단어 문자 요구) 잡아야 할 오타 `M3x` 를 놓치므로,
    **칸 수를 함께** 본다 — 지표 행은 ID + `_METRIC_COLUMNS` 다.

    읽힌 행은 조건 없이 참이다 — `counted ⊇ read` 가 깨지면 두 수가 서로를
    상쇄해 다른 결함이 사라진다 (F044 6차 SHOULD-1 의 그 모양).
    """
    if _METRIC_ROW_RE.match(line):
        return True
    cells = _cells(line)
    return bool(cells and _METRIC_ID_RE.match(cells[0])
                and len(cells) == len(_METRIC_COLUMNS) + 1)


def _blank_fences(text: str) -> tuple:
    """
    코드 펜스 안을 빈 줄로 바꾼다. 행 수는 보존한다. `(본문, 안 닫힌 펜스 줄번호)`.

    **파싱 자체가 펜스를 뺀다.** 검사 쪽에서만 빼면 파서는 예시 마크다운의
    `### R9 — 예시` 를 진짜 노드로 읽어 버려, 같은 사실에 술어가 둘이 된다.

    전 판은 줄머리 백틱 세 개마다 **토글**했다. 그래서 토글 수가 실제 펜스 수와
    어긋나는 모든 입력에서 그 뒤가 **문서 끝까지 비워졌다** — `~~~` 펜스,
    4-백틱 펜스, 그리고 펜스가 아예 없어도 났다 (줄머리가 인라인 코드인 산문).
    지금은 마크다운의 펜스 규칙을 쓴다:

    - 여는 펜스: 백틱/물결 3개 이상. 백틱 펜스의 info 문자열에는 **백틱이 올 수 없다**
      (그래서 ```` ```plan_lint.py``` 를 부른다 ```` 는 펜스가 아니라 산문이다)
    - 닫는 펜스: 같은 문자, 여는 쪽 **이상의 길이**, 뒤에 info 없음
    - 안 닫히면 `PLAN-PARSE` 가 **보고한다** — 조용히 끝까지 비우지 않는다
    """
    out, marker, opened_at = [], None, 0
    for index, line in enumerate(text.splitlines(), start=1):
        found = _FENCE_RE.match(line)
        info = found.group(2).strip() if found else ""
        if marker is None:
            if found and not (found.group(1)[0] == "`" and "`" in info):
                marker, opened_at = found.group(1), index
                out.append("")
                continue
            out.append(line)
            continue
        out.append("")
        if (found and found.group(1)[0] == marker[0]
                and len(found.group(1)) >= len(marker) and not info):
            marker, opened_at = None, 0
    return "\n".join(out), opened_at


def _issue(checker_id: str, label: str, target: str, message: str) -> dict:
    """단일 검사 결과 딕셔너리를 생성한다 (`lint.py._issue` 와 같은 모양)."""
    return {"id": checker_id, "label": label, "target": target, "message": message}


# ---------------------------------------------------------------------------
# 파싱
# ---------------------------------------------------------------------------

class PlanDoc:
    """
    제품 brief 한 건을 파싱한 결과.

    파싱 **실패와 중복을 기억한다** 는 것이 이 클래스의 요점이다. 노드를 dict 로
    모으면 `### R1` 이 두 번 있을 때 **둘째가 조용히 사라지므로**, 읽은 순서를
    `node_order` 에 그대로 남기고 중복을 따로 센다.
    """

    def __init__(self, path: Path, text: str):
        """
        문서 본문을 파싱한다. 파일을 읽지 않는다 — 본문을 받는다.

        읽기와 파싱을 가른 이유는 테스트 때문이다. 결함을 **도출**해 판정하려면
        디스크에 파일을 심지 않고 본문만 바꿀 수 있어야 한다.

        Args:
            path: 보고에 쓸 경로 (존재하지 않아도 된다)
            text: 문서 본문
        """
        self.path = path
        self.text = text
        #: 판정은 **전부 이쪽**에서 한다. `text` 는 '내용이 있는가' 를 볼 때만 쓴다.
        self.body, self.unclosed_fence = _blank_fences(text)
        self.front, self.duplicate_front = self._parse_front(text)
        #: **분할은 한 번만 한다** (ADR-026 결정 15). 읽는 범위와 세는 범위가
        #: 같은 출처에서 나오면 어긋날 자리가 없다 — 세 라운드의 차단이 전부
        #: '문서 전체를 읽는 파서 vs 절 단위로 세는 검사' 였다.
        self.segments = self._split(self.body)
        self.sections, self.duplicate_sections = {}, []
        for seg in self.segments:
            if seg["num"] is None:
                continue
            if seg["num"] in self.sections:
                self.duplicate_sections.append(seg["num"])
            else:
                self.sections[seg["num"]] = seg["title"]

        # 읽은 순서를 보존한다 — 중복을 세려면 접기 전의 목록이 필요하다.
        # **조각마다** 읽고, 각 노드가 어느 조각에서 나왔는지 함께 들고 다닌다.
        self.node_order = [(f"{kind}{num}", kind, title.strip(), seg)
                           for seg in self.segments
                           for kind, num, title in _NODE_RE.findall(seg["text"])]
        self.nodes = {}
        for node_id, kind, title, seg in self.node_order:
            if node_id in self.nodes:
                continue  # 중복은 PLAN-ID 가 보고한다 — 여기서 덮어쓰지 않는다
            self.nodes[node_id] = {"kind": kind, "title": title,
                                   "body": self._body_of(seg, node_id), "seg": seg}

        self.metric_rows, self.metrics = [], {}
        for seg in self.segments:
            order, found = self._parse_metrics(seg["text"])
            for mid in order:
                self.metric_rows.append((mid, seg))
                self.metrics.setdefault(mid, found[mid])
        self.metric_order = [mid for mid, _ in self.metric_rows]
        #: 참조만 **문서 전체**다. 범위의 예외가 아니라 **다른 관계**다 —
        #: 정의는 위치가, 인용은 관계가 정한다 (ADR-026 결정 2 보강).
        self.refs = {f"{k}{n}" for k, n in _REF_RE.findall(self.body)}

    @staticmethod
    def _split(body: str) -> list:
        """
        본문을 **레벨 1·2 헤딩** 경계로 조각낸다. 번호 없는 `##` 도 경계다.

        조각마다 `num`(번호 절이면 정수, 아니면 None) · `title` · `head`(머리줄) ·
        `text`(머리줄을 뺀 본문)를 갖는다. 1절 앞의 텍스트는 `(전문)` 조각이다 —
        규칙 없는 구역을 남기지 않으려고 그것도 조각으로 센다 (ADR-026 결정 16).

        **머리줄을 버리지 않는다** (결정 20 정정). 전 판은 조각의 머리줄을 떼어
        어디에도 넣지 않았고, 그래서 `## R4 — 제목`(`#` 하나 모자란 노드)이
        읽히지도 보고되지도 않았다 — 판정이 통째로 꺼지는 자리였다.

        **레벨 1 도 경계다.** 문서 제목(`# 제품 brief: …`)이 경계가 아니면 그 줄은
        '읽힌 것' 도 '보고된 것' 도 아니게 되어 `_RENDER_RULE` 이 거짓이 된다.

        **헤딩 판별은 `_heading_of` 하나를 쓴다** (결정 15). 전 판은 절 헤딩
        정규식을 전역에 두고 같은 사실을 이 함수가 인라인으로 다시 적었다 —
        전역 쪽은 아무도 안 불러 죽은 코드였고, 결정 15 가 금지한 '두 번째
        정규식' 이 결정 15 의 산출물 안에 남아 있었다.
        """
        chunks, head, buffer = [], None, []
        for line in body.splitlines():
            found = _heading_of(line)
            if found and found[0] <= 2:
                chunks.append((head, buffer))
                head, buffer = line, []
            else:
                buffer.append(line)
        chunks.append((head, buffer))

        segments = []
        for head, lines in chunks:
            text = "\n".join(lines)
            if head is None:
                segments.append({"num": None, "title": "전문", "head": "", "text": text})
                continue
            level, rest = _heading_of(head)
            numbered = _NUMBERED_RE.match(rest) if level == 2 else None
            if numbered:
                segments.append({"num": int(numbered.group(1)), "head": head,
                                 "title": numbered.group(2), "text": text})
            else:
                segments.append({"num": None, "head": head,
                                 "title": rest.strip(), "text": text})
        return segments

    @property
    def status(self) -> str | None:
        """frontmatter 의 `status`. 읽지 못했으면 None (기본값으로 때우지 않는다)."""
        value = self.front.get("status")
        return value if value in _STATUSES else None

    @property
    def rel(self) -> str:
        """하네스 루트 기준 상대 경로 (보고용)."""
        try:
            return str(self.path.relative_to(_HARNESS_ROOT))
        except ValueError:
            return str(self.path)

    @property
    def duplicate_ids(self) -> list:
        """두 번 이상 선언된 노드·지표 ID."""
        counts = Counter([nid for nid, _, _, _ in self.node_order] + self.metric_order)
        return sorted(nid for nid, count in counts.items() if count > 1)

    def nodes_of(self, kind: str) -> dict:
        """주어진 접두의 노드만 돌려준다."""
        return {k: v for k, v in self.nodes.items() if v["kind"] == kind}

    def section_text(self, num: int) -> str:
        """
        `## <num>. …` 절의 본문. 절이 없으면 빈 문자열.

        **번호 없는 `##` 에서도 끝난다.** 번호 절에서만 끊으면 마지막 절(6절)이
        그 뒤의 `## 부록`·`## 변경 이력` 을 통째로 삼켜, 거기 있는 `###` 가
        6절의 가정 항목으로 오독된다 (F044 재리뷰 관찰).
        """
        for seg in self.segments:
            if seg["num"] == num:
                return seg["text"]
        return ""

    @staticmethod
    def _parse_front(text: str) -> tuple:
        """YAML frontmatter 를 key: value 로 얕게 읽는다 (중첩 없음 — 의도).

        `(값, 두 번 이상 쓰인 키)` 를 돌려준다. **중복을 세는 것이 요점이다** —
        뒤가 이기는 조용한 동작은 `status: agreed` 뒤에 `draft` 를 두는 것만으로
        엄격도를 내려 게이트를 끈다 (F045 ㄷ, 실측: `미측정` 이 INFO → exit 0).
        """
        if not text.startswith("---"):
            return {}, []
        end = text.find("\n---", 3)
        if end == -1:
            return {}, []
        out, seen = {}, Counter()
        for line in text[3:end].splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                seen[key.strip()] += 1
                out[key.strip()] = value.strip()
        return out, sorted(k for k, count in seen.items() if count > 1)

    @staticmethod
    def _body_of(seg: dict, node_id: str) -> str:
        """`### <id> —` 헤딩 다음부터 **그 조각 안의** 다음 헤딩 전까지.

        **헤딩 판별은 `_heading_of` 하나를 쓴다** (결정 15). 전 판은 경계를
        인라인 정규식(`(?=^#{2,3}\\s|\\Z)`)으로 따로 적었고, 그래서 레벨 1 헤딩이
        경계가 **아니었다** — 요구사항 뒤에 `# 메모` 한 줄을 두면 그 아래 `[M1]` 이
        윗 노드의 본문으로 빨려 들어가, 지표를 가리키지 않는 요구사항의 판정이
        통째로 꺼졌다 (F045 리뷰 MUST-3 의 반례).

        조각 **안에서만** 읽으므로 조각 경계(레벨 1·2 헤딩)는 자연히 경계가 되고,
        같은 사실(어디서 헤딩이 끝나는가)을 적는 자리가 하나로 준다.
        """
        out, inside = [], False
        for line in seg["text"].splitlines():
            found = _NODE_RE.match(line)
            if found and f"{found.group(1)}{found.group(2)}" == node_id:
                inside = True
                continue
            if inside and _heading_of(line):
                break
            if inside:
                out.append(line)
        return "\n".join(out)

    @staticmethod
    def _parse_metrics(text: str):
        """
        성공지표 표를 읽는다. (읽은 순서, ID→칸 매핑) 을 돌려준다.

        열 수가 다르면 `malformed` 로 표시해 둔다 — 조용히 건너뛰면 그 행은
        아무도 보지 않게 된다.
        """
        order, out = [], {}
        for mid, rest in _METRIC_ROW_RE.findall(text):
            order.append(mid)
            if mid in out:
                continue  # 중복은 PLAN-ID 소관
            cells = [c.strip() for c in rest.split("|")]
            while cells and cells[-1] == "":
                cells.pop()
            if len(cells) != len(_METRIC_COLUMNS):
                out[mid] = {"malformed": True, "cells": cells}
                continue
            out[mid] = dict({"malformed": False}, **dict(zip(
                ("name", "baseline", "target", "instrument", "deadline"), cells)))
        return order, out


def _is_calendar_date(cell: str) -> bool:
    """`YYYY-MM-DD` 이고 **달력에 있는 날**인가.

    형식만 보면 `9999-99-99` 가 통과한다 (F045 ㄴ) — 자리를 채우려고 적은 값이
    기한으로 성립해 버린다. 그 날짜가 **합의 가능한 기한인가**는 여전히 판정자
    몫이다 (rubric 의 '형식만 보는 자리' 표).
    """
    if not _DATE_RE.match(cell):
        return False
    try:
        date.fromisoformat(cell)
    except ValueError:
        return False
    return True


def _unit_of(cell: str) -> str:
    """
    값 셀에서 단위를 추출한다 — 숫자와 비교 어휘를 걷어낸 나머지.

    "23%" → "%",  "12% 이하" → "%",  "200ms" → "ms",  "12" → "".
    단위가 *옳은지* 는 모른다. 현재값과 목표값이 **같은 단위인지** 만 본다.
    """
    stripped = _QUALIFIER_RE.sub("", _NUM_RE.sub("", cell))
    return re.sub(r"\s+", "", stripped)


# ---------------------------------------------------------------------------
# PLAN-PARSE — 모름을 0 으로 읽지 않는다 (fail-closed)
# ---------------------------------------------------------------------------

def _seg_lines(seg: dict) -> list:
    """조각의 줄 — **머리줄을 포함한다**.

    머리줄도 렌더되는 헤딩이므로 `_RENDER_RULE` 의 도메인 안이다. 빼 두면
    `## R4 — 제목` 이 조각 경계로 삼켜져 아무 규칙도 받지 않는다 (F045 AC8).
    """
    lines = seg["text"].splitlines()
    return ([seg["head"]] + lines) if seg["head"] else lines


def _segment_label(seg: dict) -> str:
    """조각을 사람이 읽는 이름으로. 번호 절이 아니면 제목을 쓴다."""
    return f"{seg['num']}절" if seg["num"] is not None else f"'{seg['title']}' 구역"


def _blank_separated(lines: list):
    """빈 줄로 나뉜 블록을 `(줄 번호, 줄)` 묶음으로 낸다."""
    block = []
    for index, line in enumerate(lines):
        if line.strip():
            block.append((index, line))
        elif block:
            yield block
            block = []
    if block:
        yield block


def _is_table_separator(line: str) -> bool:
    """표의 구분선인가 — `|` 와 `-` 를 **모두** 가진, 칸 문자만으로 된 줄.

    `|` 를 요구하는 이유: `---` 만으로는 thematic break·setext 밑줄과 구별되지
    않는다. 그것을 구분선으로 읽으면 바로 윗줄 **산문**이 헤더 자리가 된다.

    문자 집합에 **탭이 있다** — 없던 판에서는 `---|<TAB>---|…` 가 구분선이
    아니게 되어 그 아래 표가 통째로 안 보였다 (F044 8차 관찰). 칸을 가르는 데
    공백과 탭을 가르는 이유가 마크다운에는 없다.
    """
    stripped = _bare(line).strip()
    return "|" in stripped and "-" in stripped and set(stripped) <= set("|-: \t")


def _table_rows(lines: list) -> tuple:
    """표 **블록**의 `(데이터 행, 헤더 자리 행)`. 구분선은 어느 쪽에도 넣지 않는다.

    **블록으로 자르는 이유** (F044 6차 MUST-2): 마크다운 표의 행은 줄머리 `|` 를
    요구하지 않는다 — `M3x | 어긋난 지표 | … |` 도 `<td>` 로 렌더된다. 줄머리 `|`
    인 줄만 행으로 세면 그런 행을 **읽는 쪽**(`_METRIC_ROW_RE`)과 **세는 쪽**이
    함께 못 봐서, 4절 안에 규칙 없는 구역이 생긴다 — 결정 16 이 없애려던 그
    상태이고, 5차 MUST-2 와 같은 모양이다. 렌더 결과로는 작성자가 알아챌 수
    없다는 점까지 같다.

    행은 **두 규칙의 합집합**이다 — ① 구분선을 가진 블록(표)에 속한 줄 ② 줄머리가
    `|` 인 줄. ②를 남기는 이유: ①만 쓰면 전보다 **느슨해진다.** 구분선 없는 문단에
    `| M3x | … |` 를 적으면 표가 아니게 되어 빠져나간다. 넓히려던 수정이 다른 쪽에
    구멍을 내서는 안 되므로, 전 판이 세던 것을 그대로 품고 그 위에 더한다.

    그래서 표가 끝난 뒤 **빈 줄 다음의 산문**에 `|` 가 있어도 (줄머리가 아닌 한)
    행이 되지 않는다 — 넓힘이 삼키는 구간을 산문까지 늘리지는 않는다.

    헤더 자리를 **따로** 돌려주는 이유 (F044 5차 MUST-2): 그 자리를 무조건 빼면
    4절에 **둘째 표**를 두고 그 헤더 자리에 어긋난 지표 행을 적는 것으로 전수 검사를
    통째로 피할 수 있다. **무엇을 빼 줄지는 호출자가 정한다** (`_is_exempt_header`).
    """
    seps, heads, rows = set(), set(), set()
    for block in _blank_separated(lines):
        block_seps = {index for index, line in block if _is_table_separator(line)}
        if not block_seps:
            continue
        seps |= block_seps
        heads |= {index - 1 for index in block_seps}
        # 표는 **첫 구분선 바로 윗줄(헤더)에서 시작한다.** 그 위 산문까지 행으로
        # 세면 거짓 차단이다 — 렌더러에 따라 표가 아예 안 생기거나(python-markdown:
        # 통째로 `<p>`) 산문과 표가 갈라지는데(GFM: `<p>` + `<table>`), **어느
        # 쪽에서도 그 줄은 행이 아니다** (7차 SHOULD-2 · 8차 SHOULD-1 로 엔진 둘 실측).
        # 표 아래의 **문단 텍스트**는 반대로 `<td>` 가 되므로 그대로 센다.
        #
        # `min` 인 이유 (8차 MUST-1): 한 블록에 구분선이 여럿이면 **첫** 구분선이
        # 표의 시작이다. `max` 면 둘째 구분선 앞의 줄머리 `|` 없는 행이 통째로 빠진다.
        rows |= {index for index, _ in block if index >= min(block_seps) - 1}
    rows |= {index for index, line in enumerate(lines) if _is_row(line)}
    data, header_like = [], []
    for index, line in enumerate(lines):
        if index in seps or index not in rows:
            continue
        (header_like if index in heads else data).append(line)
    return data, header_like


def _is_exempt_header(line: str) -> bool:
    """이 행을 4절 **전수** 계산에서 헤더로 빼 줄 것인가. 둘을 모두 만족해야 한다.

    1. **기대한 열 이름**을 가졌다 — ID 칸 뒤가 `_METRIC_COLUMNS` 와 순서까지 같다.
       `_metric_header` 와 같은 자리를 같은 방식으로 읽는다 (같은 사실에 술어가
       둘이 되지 않게). 열 이름이 다르면 헤더 자리라도 데이터로 센다 (5차 MUST-2).
    2. **지표로 읽히지 않는다.** 읽히는 행까지 빼면 `read` 에는 있고 `counted` 에는
       없어 **상쇄**가 생긴다 (6차 SHOULD-1): 둘째 표 헤더를
       `| M3 | 지표 | 현재값 | … |` 로 쓰면 그 아래 어긋난 행의 미판독이 0 건이 됐다.
       5차 SHOULD-2 와 같은 급의 도메인 어긋남이고, 불변식은 하나다 — **counted ⊇ read**.
    """
    cells = _cells(line)
    return cells[1:] == list(_METRIC_COLUMNS) and not _METRIC_ROW_RE.match(line)


def _unread_regions(doc: PlanDoc) -> list:
    """
    **모든 조각에 규칙이 있다.** 규칙 없는 구역을 남기지 않는다 (ADR-026 결정 16).

    세 라운드의 차단은 전부 '규칙이 없는 구역' 으로 들어가는 문이었다 — 4절 안의
    번호 없는 `##` · 3절 안의 `## 메모` · 그리고 애초에 규칙이 없던 2·4·5절 ·
    전문 · 부록. 문을 하나씩 닫는 대신 **구역마다 규칙을 둔다.**

    | 조각 | 규칙 |
    |---|---|
    | 노드를 담는 절 | `###` 이상 헤딩 **전수**가 노드여야 한다 |
    | 그 밖의 모든 조각 | 노드처럼 **보이는데** 안 읽힌 헤딩 + 노드로 **읽힌 것**(제 절 밖) |

    '보인다' 의 판별은 `_heading_of` 하나다 (`_RENDER_RULE`) — 인용·목록 안도,
    머리줄도 함께 센다.
    """
    out = []
    for seg in doc.segments:
        kinds = _SECTION_KINDS.get(seg["num"]) if seg["num"] is not None else None
        lines = _seg_lines(seg)
        read = [n for n in doc.node_order if n[3] is seg]
        where = _segment_label(seg)

        if kinds:
            seen = [l for l in lines if _is_node_slot(l)]
            if len(seen) > len(read):
                out.append((where, "미판독", len(seen) - len(read), sorted(kinds),
                            [_visible(l) for l in seen if not _NODE_RE.match(l)][:3]))
            continue

        looks = [l for l in lines if _looks_like_node(l)]
        # **두 항의 도메인을 맞춘다** (F044 5차 SHOULD-2). `looks` 는 아는 접두만
        # 세는데 `read` 가 모든 접두를 세면, 모르는 접두의 정식 노드 하나가 하이픈
        # 헤딩 하나를 **상쇄한다**. 접두를 좁히면서 들어온 회귀다.
        read_like = [n for n in read if n[1] in _NODE_KINDS]
        if len(looks) > len(read_like):
            out.append((where, "미판독", len(looks) - len(read_like), [],
                        [_visible(l) for l in looks if not _NODE_RE.match(l)][:3]))
        for node_id, kind, _title, _seg in read:
            home = _NODE_KINDS.get(kind, ("", "?"))[1]
            out.append((where, "절밖", node_id, [kind], [f"{home}절"]))
    return out


def _visible(line: str) -> str:
    """줄을 **보이는 대로** 한 줄에 적는다 — 들여쓰기는 남기고 제어문자는 중화한다.

    들여쓰기를 지우면 원인이 가려진다 (8차 NIT-2): `  | M3 | … |` 이 멀쩡한
    `| M3 | … |` 로 찍히면 작성자는 왜 막혔는지 알 수 없다. 제어문자를 그대로
    반사하면 터미널이 그것을 **실행**한다 (8차 NIT-3) — 로컬 CLI 라 위험은 낮지만,
    입력을 출력에 싣는 자리에서 중화하지 않을 이유도 없다.
    """
    return "".join(ch if ch.isprintable() else repr(ch)[1:-1] for ch in line.rstrip())


def _samples(candidates: list) -> list:
    """센 행 중 **읽히지 않은** 것 몇 개. 어느 줄이 문제인지 지목하기 위한 것이다.

    수만 적으면 작성자가 원인을 찾지 못한다 — 특히 넓힌 판별이 뜻밖의 줄을 삼켰을
    때 그렇다 (7차 SHOULD-2). 열 이름이 어긋난 헤더 줄이 데이터로 셀 때도
    "줄머리 `|` 로 시작하라" 는 조언만으로는 오도한다 (7차 NIT-2).
    """
    return [_visible(line)[:60] for line in candidates if not _METRIC_ROW_RE.match(line)][:3]


def _unread_metric_regions(doc: PlanDoc) -> list:
    """지표 행도 **같은 분할**에서 센다 — 4절은 전수, 그 밖은 '보이는데 안 읽힘' + '절 밖'.

    행의 판별은 **4절 안팎이 같다** (`_table_rows`). 전 판은 4절 밖에서만
    줄머리 `|` 를 요구해서, 같은 규칙의 집행 지점 셋 중 하나만 고쳐진 상태였다 —
    `M3x | … |` 를 4절 밖에 적으면 빠져나갔다 (F045 AC8 (나)).
    갈리는 것은 **무엇을 세는가**뿐이다: 4절은 전수, 밖은 지표 행 꼴.
    """
    out = []
    for seg in doc.segments:
        lines = _seg_lines(seg)
        read = [m for m, s in doc.metric_rows if s is seg]
        where = _segment_label(seg)
        data, header_like = _table_rows(lines)
        if seg["num"] == 4:
            counted = data + [h for h in header_like if not _is_exempt_header(h)]
        else:
            # 4절 **밖**에는 지킬 열 이름 계약이 없다. 그래서 '헤더처럼 생겼다' 가
            # 면죄부가 될 수 없고, 헤더 자리 행도 그대로 '보인다' 에 든다 (5차 MUST-2).
            counted = [l for l in data + header_like if _looks_like_metric_row(l)]
        if len(counted) > len(read):
            out.append((where, "미판독", len(counted) - len(read), _samples(counted)))
        if seg["num"] != 4 and read:
            out.append((where, "절밖", len(read), []))
    return out


def _metric_header(doc: PlanDoc) -> list | None:
    """
    4절 **첫 표**의 열 이름(ID 칸 뒤)을 돌려준다. 헤더 자리가 없으면 None.

    칸을 **위치로** 읽으므로 이름이 어긋나면 현재값과 목표값이 조용히 뒤바뀐다 —
    읽어서 알 수 있는 사실이라 검사기가 본다.

    **분할은 `_table_rows` 하나를 쓴다** (결정 15 — 분할을 한 번만). 전 판은
    구분선 판별을 여기에 또 적어서, 줄머리 `|` 없는 헤더에 대해 세는 쪽과 다른
    답을 냈다 — 같은 사실에 술어가 둘이면 반드시 갈린다.

    None 을 **'열 이름이 맞다' 로 읽지 않는다** (F045 AC1): 헤더 줄을 지우면
    전 판은 `0 BLOCK` 이고 지표는 정상 판독됐다 — 모름을 통과로 읽는 그 모양이다.
    호출자가 '지표를 읽었는데 헤더가 None' 을 BLOCK 으로 만든다.
    """
    for seg in doc.segments:
        if seg["num"] == 4:
            _data, header_like = _table_rows(_seg_lines(seg))
            return _cells(header_like[0])[1:] if header_like else None
    return None


def _check_front(checker: str, doc: PlanDoc) -> list:
    """
    frontmatter 와 `status` 를 읽어냈는가.

    모르는 값을 가장 느슨한 `draft` 로 때우지 않는다 — 모름을 허용으로 읽으면
    엄격도가 조용히 내려가고 게이트가 꺼진다.
    """
    if not doc.front:
        return [_issue(checker, BLOCK, doc.rel,
                       "frontmatter 를 읽지 못했다 — status 를 모르면 어느 엄격도로 "
                       "판정할지 정할 수 없다. 문서 첫 줄부터 `---` 블록을 둔다")]
    out = []
    for key in doc.duplicate_front:
        out.append(_issue(checker, BLOCK, doc.rel,
                          f"frontmatter 에 `{key}` 가 두 번 이상 있다 — 뒤가 이기는 "
                          "조용한 동작이라, `status: agreed` 뒤에 `draft` 한 줄을 "
                          "두는 것만으로 엄격도가 내려가고 게이트가 꺼진다"))
    if doc.status is None:
        raw = doc.front.get("status", "(없음)")
        out.append(_issue(checker, BLOCK, doc.rel,
                          f"status 가 `{raw}` 다 — 아는 값은 {', '.join(_STATUSES)} 뿐이다. "
                          "모르는 값을 가장 느슨한 draft 로 때우면 게이트가 조용히 꺼진다"))
    return out


def _check_unread_nodes(checker: str, doc: PlanDoc) -> list:
    """노드 쪽의 **일부 미판독**과 **제 절 밖**을 보고한다 (ADR-026 결정 16)."""
    out = []
    for where, kind_of, info, kinds, samples in _unread_regions(doc):
        if kind_of == "미판독":
            example = f" (예: {' · '.join(samples)})" if samples else ""
            scope = (f"이 절은 {'/'.join(kinds)} 를 담고 `###` 이상 헤딩은 노드 전용이다"
                     if kinds else
                     "노드처럼 보이는 헤딩인데 읽지 못했다")
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: {where}",
                              f"헤딩 {info}개를 항목으로 읽지 못했다{example} — {scope}. "
                              "형식은 줄머리 `### R1 — 제목` 이고 대시는 em dash(—) 다. "
                              f"{_RENDER_RULE}"))
        else:
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: {where}",
                              f"{info} 가 제 절 밖에 있다 — {kinds[0]} 노드는 "
                              f"{samples[0]}에 있어야 한다. 절 밖의 항목은 그 절의 "
                              "규칙을 받지 않아 조용히 빠진다"))
    return out


def _check_unread_metrics(checker: str, doc: PlanDoc) -> list:
    """지표 쪽의 **일부 미판독**과 **4절 밖**을 보고한다."""
    out = []
    for where, kind_of, count, samples in _unread_metric_regions(doc):
        if kind_of == "미판독":
            example = f" (예: {' · '.join(samples)})" if samples else ""
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: {where}",
                              f"표의 행 {count}개를 지표로 읽지 못했다{example} — 행은 "
                              "줄머리 `|` 로 시작하고 ID 칸이 `M<숫자>` 여야 한다. "
                              "열 이름이 기대와 다른 **헤더 줄도 행으로 센다** — 그 "
                              f"자리를 무조건 빼면 전수 검사를 통째로 피할 수 있다. "
                              f"{_RENDER_RULE}"))
        else:
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: {where}",
                              f"지표 {count}개가 4절 밖에 있다 — 성공지표는 4절 표에만 "
                              "둔다. 밖에 두면 4절의 전수 검사를 받지 않는다"))
    return out


def _check_frame(checker: str, doc: PlanDoc) -> list:
    """문서의 **뼈대** — 펜스가 닫혔는가 · 절이 겹치지 않는가 · 지표 표의 열 이름."""
    out = []
    if doc.unclosed_fence:
        out.append(_issue(checker, BLOCK, doc.rel,
                          f"코드 펜스가 {doc.unclosed_fence}행에서 열리고 닫히지 "
                          "않았다 — 그 뒤는 **문서 끝까지 빈 줄로** 읽히므로, 거기 "
                          "적은 노드·지표를 아무 검사기도 보지 않는다"))

    for num in doc.duplicate_sections:
        out.append(_issue(checker, BLOCK, doc.rel,
                          f"{num}절이 두 번 선언됐다 — 어느 쪽이 그 절인지 정해지지 "
                          "않고, 뒤엣것의 항목이 조용히 다른 조각으로 샌다"))

    header = _metric_header(doc)
    if header is None:
        if doc.metric_order:
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: 4절",
                              "지표를 읽었는데 표의 **헤더 줄을 찾지 못했다** — "
                              f"`| ID | {' | '.join(_METRIC_COLUMNS)} |` 와 그 아래 "
                              "구분선을 둔다. 헤더를 못 찾은 것을 '열 이름이 맞다' 로 "
                              "읽으면 칸 순서 검사가 조용히 꺼진다"))
    elif header != list(_METRIC_COLUMNS):
        out.append(_issue(checker, BLOCK, f"{doc.rel} :: 4절",
                          f"표의 열 이름이 {header} 다 — 기대는 "
                          f"{list(_METRIC_COLUMNS)} 이고, 칸은 **위치로** 읽는다. "
                          "순서를 바꾸면 현재값과 목표값이 조용히 뒤바뀐다"))
    return out


def _check_zero_read(checker: str, doc: PlanDoc) -> list:
    """**전부 못 읽은 것** — 0 건을 '없다(사실)' 로 읽지 않는다 (fail-closed)."""
    out = []
    if doc.text.strip() and not doc.node_order and not doc.metric_order:
        out.append(_issue(checker, BLOCK, doc.rel,
                          "문서에 내용이 있는데 `### R1 — ` 노드도 `| M1 | … |` 지표도 "
                          "0 건 읽었다 — 빈 문서가 아니라 **형식을 못 읽은 문서**다"))

    # 절은 있는데 그 절이 담아야 할 항목을 0 건 읽은 경우
    for kind, (label, section_num) in _NODE_KINDS.items():
        if section_num not in doc.sections:
            continue  # 절 자체의 부재는 PLAN-SEC 소관
        if not doc.nodes_of(kind):
            out.append(_issue(checker, BLOCK, doc.rel,
                              f"{section_num}절({doc.sections[section_num]})이 있는데 "
                              f"`### {kind}1 — 제목` 형식의 {label} 항목을 0 건 읽었다 — "
                              f"{label}이 없는 것인지 형식이 다른 것인지 구별할 수 없다"))

    if 4 in doc.sections and not doc.metric_order:
        out.append(_issue(checker, BLOCK, doc.rel,
                          "4절(성공지표)이 있는데 `| M1 | … |` 표 행을 0 건 읽었다 — "
                          "지표가 없는 것인지 표 형식이 다른 것인지 구별할 수 없다"))

    for mid in sorted(doc.metrics):
        met = doc.metrics[mid]
        if met["malformed"]:
            out.append(_issue(checker, BLOCK, doc.rel,
                              f"{mid} 행의 열이 {len(met['cells'])}개다 — "
                              f"`| ID | {' | '.join(_METRIC_COLUMNS)} |` 형식이어야 "
                              "각 칸을 판정할 수 있다. 어긋난 행은 건너뛰지 않고 막는다"))
    return out


def check_parse(doc: PlanDoc) -> list:
    """
    문서를 **읽어내지 못한 것**을 검출한다.

    다른 모든 검사기는 이 검사기가 통과한 뒤에야 의미가 있다. 여기서 BLOCK 이
    나면 뒤의 PASS 들은 '깨끗하다' 가 아니라 '보지 못했다' 이기 때문이다.

    **전부 못 읽은 것과 일부만 못 읽은 것을 함께 본다.** 앞만 보면 한 항목이
    어긋났을 때 그 항목이 가리키던 것이 통째로 시야에서 사라진다.
    """
    checker = "PLAN-PARSE"
    out = (_check_front(checker, doc) + _check_zero_read(checker, doc)
           + _check_frame(checker, doc) + _check_unread_nodes(checker, doc)
           + _check_unread_metrics(checker, doc))
    if not out:
        out.append(_issue(checker, PASS, doc.rel, "구조를 전부 읽어냈다"))
    return out


# ---------------------------------------------------------------------------
# PLAN-ID — 키 유일성 (문서가 원장이 된 대가)
# ---------------------------------------------------------------------------

def check_id(doc: PlanDoc) -> list:
    """
    ID 가 유일한가.

    JSON 원장이라면 파서가 구조적으로 막아 줬을 것을, 마크다운이 SSOT 가 된
    이상 검사기가 떠안는다. 중복을 집합으로 접으면 **둘째 선언이 조용히 사라진다**
    — 그리고 사라진 쪽이 가리키던 지표·범위는 아무도 보지 않게 된다.
    """
    checker = "PLAN-ID"
    out = []
    for node_id in doc.duplicate_ids:
        out.append(_issue(checker, BLOCK, f"{doc.rel} :: {node_id}",
                          f"같은 ID 가 두 번 이상 선언됐다 — 참조 `[{node_id}]` 가 어느 쪽을 "
                          "가리키는지 정해지지 않고, 접으면 둘째가 조용히 사라진다"))

    for node_id, _, title, _seg in doc.node_order:
        if not title:
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: {node_id}",
                              f"제목이 비었다 — `### {node_id} — 제목` 형식으로 둔다"))

    # 모르는 접두는 **BLOCK** 이다. 처음엔 CONCERN 이었는데, 모르는 어휘를 조용히
    # 지나치는 것은 fail-closed 의 반대다 — 오타이거나 선언되지 않은 개념이고,
    # 어느 쪽이든 그 항목은 아무 검사기도 보지 않는 채로 문서에 남는다.
    unknown = {k for _, k, _, _ in doc.node_order} - set(_NODE_KINDS)
    for kind in sorted(unknown):
        out.append(_issue(checker, BLOCK, doc.rel,
                          f"`### {kind}1 — ` 처럼 모르는 접두를 썼다 — "
                          f"아는 접두는 {', '.join(sorted(_NODE_KINDS))} 와 지표 M 뿐이다. "
                          "모르는 어휘를 지나치면 그 항목은 아무도 보지 않는다"))

    if not any(r["label"] == BLOCK for r in out):
        out.append(_issue(checker, PASS, doc.rel,
                          f"ID {len(doc.node_order) + len(doc.metric_order)}건이 전부 유일하다"))
    return out


# ---------------------------------------------------------------------------
# PLAN-SEC — 필수 절 존재 + 비어 있지 않음
# ---------------------------------------------------------------------------

def check_sec(doc: PlanDoc) -> list:
    """
    필수 절이 **있고 비어 있지 않은가**.

    존재만 묻는 판정은 `code-review.md` 가 고발한 "존재·통과는 시작일 뿐이다" 의
    기획 판이다 — 빈 절과 플레이스홀더가 통과한다. 그래서 내용 유무까지 본다.
    """
    checker = "PLAN-SEC"
    out = []
    for num, title in _REQUIRED_SECTIONS:
        if num not in doc.sections:
            out.append(_issue(checker, BLOCK, doc.rel,
                              f"{num}절 '{title}' 이 없다 — `## {num}. {title}` 형식으로 둔다"))
            continue
        if doc.sections[num] != title:
            out.append(_issue(checker, INFO, doc.rel,
                              f"{num}절 제목이 '{doc.sections[num]}' 다 (표준은 '{title}')"))
        body = doc.section_text(num).strip()
        if not body:
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: {num}절",
                              f"'{doc.sections[num]}' 절이 비었다 — 절 제목만 있고 내용이 "
                              "없으면 '썼다' 와 '쓸 자리를 잡았다' 가 구별되지 않는다"))
        elif re.fullmatch(r"[\s\-*·]*(TBD|TODO|작성\s*예정|미정)[\s.\-*·]*", body, re.IGNORECASE):
            out.append(_issue(checker, CONCERN, f"{doc.rel} :: {num}절",
                              f"'{body.strip()}' 만 적혀 있다 — 플레이스홀더는 내용이 아니다"))

    if not any(r["label"] == BLOCK for r in out):
        out.append(_issue(checker, PASS, doc.rel, "필수 절이 전부 있고 비어 있지 않다"))
    return out


# ---------------------------------------------------------------------------
# PLAN-MET — 지표가 수치·단위·측정수단·기한을 갖는가
# ---------------------------------------------------------------------------

def _check_metric_values(checker: str, where: str, met: dict,
                         strict: bool, status: str | None) -> list:
    """
    지표의 현재값·목표값·단위를 판정한다.

    `미측정` 은 draft 에서 INFO, review 에서 CONCERN, agreed 에서 BLOCK —
    기준선 없이 개선을 주장할 수 없기 때문이다 (rubric P1 '관측된 지표').
    단위는 **같은지만** 본다. 단위가 옳은지는 읽어서 알 수 없다.
    """
    out = []
    baseline, target = met["baseline"], met["target"]

    if baseline == "미측정":
        label = BLOCK if strict else (CONCERN if status == "review" else INFO)
        out.append(_issue(checker, label, where,
                          "현재값이 `미측정` 이다 — 기준선 없이 목표값만 두면 개선했는지 "
                          "판정할 수 없다. 측정하거나, 측정 자체를 가정(A)으로 올린다"))
    elif not _NUM_RE.search(baseline):
        out.append(_issue(checker, BLOCK, where,
                          f"현재값 '{baseline}' 에 수치가 없다 — 수치이거나 `미측정` 이어야 한다"))

    if not _NUM_RE.search(target):
        out.append(_issue(checker, BLOCK, where,
                          f"목표값 '{target}' 에 수치가 없다 — 판정 가능한 수치를 적는다"))

    if baseline != "미측정" and _NUM_RE.search(baseline) and _NUM_RE.search(target):
        base_unit, target_unit = _unit_of(baseline), _unit_of(target)
        if base_unit != target_unit:
            out.append(_issue(checker, BLOCK, where,
                              f"현재값의 단위 '{base_unit or '(없음)'}' 와 목표값의 단위 "
                              f"'{target_unit or '(없음)'}' 가 다르다 — 같은 척도가 "
                              "아니면 비교가 성립하지 않는다"))
        elif not target_unit:
            out.append(_issue(checker, CONCERN, where,
                              f"단위가 없다 — '{baseline} → {target}' 이 무엇의 수치인지 "
                              "문서만 읽고는 알 수 없다 (%, ms, 건/주 등)"))
    return out


def check_met(doc: PlanDoc) -> list:
    """
    성공지표의 **형식**을 본다. 목표가 옳은지, 수단이 정말 그것을 재는지는 보지 않는다.

    현재값은 숫자이거나 명시적 `미측정` 이어야 한다. `미측정` 은 draft 에서 INFO,
    review 에서 CONCERN, agreed 에서 BLOCK — 기준선 없이 개선을 주장할 수 없기
    때문이다 (rubric P1 '관측된 지표').
    """
    checker = "PLAN-MET"
    out = []
    strict = doc.status == "agreed"

    for mid in sorted(doc.metrics):
        met = doc.metrics[mid]
        if met["malformed"]:
            continue  # PLAN-PARSE 가 이미 막았다

        where = f"{doc.rel} :: {mid}"
        out.extend(_check_metric_values(checker, where, met, strict, doc.status))

        if not met["instrument"]:
            out.append(_issue(checker, BLOCK, where,
                              "측정수단이 비었다 — 누가·무엇으로 재는지 없으면 기한이 와도 "
                              "충족 여부를 아무도 확인하지 못한다"))
        elif _VAGUE_RE.search(met["instrument"]):
            out.append(_issue(checker, CONCERN, where,
                              f"측정수단 '{met['instrument']}' 이 서술이지 수단이 아니다 — "
                              "도구·쿼리·대시보드 이름처럼 **지목할 수 있는 것**을 적는다"))

        if not _is_calendar_date(met["deadline"]):
            out.append(_issue(checker, BLOCK, where,
                              f"기한 '{met['deadline']}' 을 날짜로 읽을 수 없다 — "
                              "`YYYY-MM-DD` 형식의 **달력에 있는 날**이어야 한다. "
                              "'분기 내' 같은 서술도, `9999-99-99` 같은 자리 채움도 "
                              "언제 판정할지를 정하지 못한다"))

    if doc.metrics and not any(r["label"] == BLOCK for r in out):
        out.append(_issue(checker, PASS, doc.rel, "지표가 전부 수치·단위·측정수단·기한을 갖췄다"))
    return out


# ---------------------------------------------------------------------------
# PLAN-TRACE — 추적성
# ---------------------------------------------------------------------------

def check_trace(doc: PlanDoc) -> list:
    """
    요구사항↔문제↔지표의 연결과 참조 해소를 본다.

    끊긴 연결 셋을 각각 다르게 다룬다: 지표에 안 닿은 요구사항은 **왜 하는지 모르는
    일**이고, 요구사항이 안 가리키는 지표는 **아무도 책임지지 않는 숫자**이며,
    해소되지 않는 참조는 **문서가 자기 자신과 어긋난 것**이다.
    """
    checker = "PLAN-TRACE"
    out = []
    known = set(doc.nodes) | set(doc.metrics)

    for ref in sorted(doc.refs - known):
        out.append(_issue(checker, BLOCK, doc.rel,
                          f"[{ref}] 를 가리키는데 그런 항목이 없다 — 항목을 지우거나 "
                          "번호를 바꾸고 참조를 안 고친 자리다"))

    referenced_metrics = set()
    for rid, node in sorted(doc.nodes_of("R").items()):
        body_refs = {f"{k}{n}" for k, n in _REF_RE.findall(node["body"])}
        referenced_metrics |= body_refs
        if not (body_refs & set(doc.metrics)):
            out.append(_issue(checker, BLOCK, f"{doc.rel} :: {rid}",
                              "어떤 성공지표도 가리키지 않는다 — 무엇이 좋아지는지 적히지 "
                              "않은 요구사항은 완료를 판정할 수 없다"))
        if not (body_refs & set(doc.nodes_of("P"))):
            out.append(_issue(checker, CONCERN, f"{doc.rel} :: {rid}",
                              "어떤 문제도 가리키지 않는다 — 해결책이 문제 없이 먼저 선 "
                              "자리일 수 있다"))

    for mid in sorted(set(doc.metrics) - referenced_metrics):
        out.append(_issue(checker, BLOCK, f"{doc.rel} :: {mid}",
                          "어떤 요구사항도 이 지표를 가리키지 않는다 — 움직일 수단이 없는 "
                          "숫자는 목표가 아니라 바람이다"))

    if not any(r["label"] == BLOCK for r in out):
        out.append(_issue(checker, PASS, doc.rel, "요구사항·문제·지표가 서로 닿는다"))
    return out


# ---------------------------------------------------------------------------
# PLAN-SCOPE — 범위
# ---------------------------------------------------------------------------

def _scope_bucket(scope_text: str, heading: str) -> set:
    """
    한 버킷에 **귀속된** 요구사항. 항목 **머리**의 참조만 센다.

    절 전체의 참조를 긁으면 사유 안의 *인용*이 귀속으로 오독된다 —
    "[R1] 과 기한이 맞지 않는다" 라고 적은 비범위 항목이 R1 을 비범위로
    귀속시켜 버린다. 귀속은 위치가 정하고, 그 밖의 참조는 인용이다.

    **헤딩 판별은 `_heading_of` 하나를 쓴다** (결정 15). 전 판은 줄머리 `###` 를
    인라인으로 요구해서 `#### 비범위`·`- ### 비범위`·`> ### 비범위` 가 버킷이
    아니게 됐다 — 셋 다 렌더되는 헤딩인데 버킷이 통째로 사라지고, 그러면 겹침·
    미귀속 판정이 **조용히 꺼진다** (F045 리뷰 MUST-3 의 반례).

    5절의 `###` 이상 헤딩은 **버킷 이름**이다 — 노드를 담는 절이 아니므로
    `_unread_regions` 의 '전수가 노드' 규칙을 받지 않는다 (`### MVP` 는 노드처럼
    보이지도 않는다). 버킷을 가르는 것이 이 함수의 유일한 일이다.
    """
    collected, inside = [], False
    for line in scope_text.splitlines():
        head = _heading_of(line)
        if head:
            inside = head[1].startswith(heading)
            continue
        if inside:
            collected.append(line)
    return {f"{k}{n}" for k, n in _BULLET_REF_RE.findall("\n".join(collected))}


def check_scope(doc: PlanDoc) -> list:
    """
    MVP 와 비범위가 겹치지 않는가, 모든 요구사항이 둘 중 하나에 귀속되는가.

    범위 항목은 **ID 참조로** 쓴다 — 산문 bullet 로 쓰면 귀속 판정이 자연어
    판단이 되고, 그것은 rubric R1 이 열거형 결함으로 지목한 형태다 (ADR-026 결정 4).
    귀속되지 않은 요구사항은 '이번에 하는지 모르는 일' 이지 '범위 밖' 이 아니다.
    """
    checker = "PLAN-SCOPE"
    out = []
    scope_text = doc.section_text(5)
    if not scope_text.strip():
        return [_issue(checker, INFO, doc.rel, "5절(범위)을 읽지 못해 건너뛴다 — PLAN-SEC 소관")]

    mvp, out_of = _scope_bucket(scope_text, "MVP"), _scope_bucket(scope_text, "비범위")

    for rid in sorted(mvp & out_of):
        out.append(_issue(checker, BLOCK, f"{doc.rel} :: {rid}",
                          "MVP 와 비범위 양쪽에 있다 — 이번에 하는지 안 하는지가 문서 "
                          "안에서 갈렸다"))

    requirements = set(doc.nodes_of("R"))
    for rid in sorted(requirements - mvp - out_of):
        out.append(_issue(checker, BLOCK, f"{doc.rel} :: {rid}",
                          "MVP 에도 비범위에도 없다 — 범위를 **구하지 못한 것**이지 "
                          "'범위 밖' 이 아니다. 어느 쪽인지 적는다"))

    if requirements and not mvp:
        out.append(_issue(checker, BLOCK, doc.rel,
                          "MVP 절에서 요구사항 참조를 0 건 읽었다 — 범위 항목은 `[R1] 설명` "
                          "처럼 요구사항을 가리켜야 무엇을 하는지 정해진다"))

    if not any(r["label"] == BLOCK for r in out):
        out.append(_issue(checker, PASS, doc.rel, "모든 요구사항이 범위 안팎 한쪽에 귀속된다"))
    return out


# ---------------------------------------------------------------------------
# PLAN-ASSUME — 미해결 가정
# ---------------------------------------------------------------------------

def check_assume(doc: PlanDoc) -> list:
    """
    가정이 '미해결' 인 채로 status 가 올라갔는가.

    `agreed` 는 이해관계자가 합의했다는 선언이다. 미해결 가정 위에서 한 합의는
    합의가 아니라 **미룬 것**이므로 agreed 에서만 BLOCK 이다.
    """
    checker = "PLAN-ASSUME"
    out = []
    for aid, node in sorted(doc.nodes_of("A").items()):
        where = f"{doc.rel} :: {aid}"
        found = re.search(r"상태\s*:\s*(.+)", node["body"])
        if not found:
            out.append(_issue(checker, BLOCK, where,
                              "`상태:` 줄이 없다 — 해소됐는지 아닌지를 읽을 수 없다. "
                              "`상태: 미해결` 또는 `상태: 해소(근거: …)`"))
            continue
        state = found.group(1).strip()
        if state.startswith("해소"):
            if not _EVIDENCE_RE.search(state):
                out.append(_issue(checker, BLOCK, where,
                                  "'해소' 인데 근거가 없다 — 무엇을 보고 해소했는지 적지 "
                                  "않으면 해소했다는 주장만 남는다 (`해소(근거: …)`). "
                                  "'근거' 라는 글자가 아니라 `근거:` 뒤의 **내용**을 본다"))
        elif state.startswith("미해결"):
            if doc.status == "agreed":
                out.append(_issue(checker, BLOCK, where,
                                  "미해결 가정이 남은 채 status 가 `agreed` 다 — 미해결 "
                                  "위에서 한 합의는 합의가 아니라 미룬 것이다"))
            else:
                out.append(_issue(checker, CONCERN, where,
                                  "미해결 가정 — agreed 로 올리기 전에 해소하거나 "
                                  "리스크로 옮긴다"))
        else:
            out.append(_issue(checker, BLOCK, where,
                              f"상태가 '{state}' 다 — 아는 값은 '미해결' 과 "
                              "'해소(근거: …)' 뿐이다"))

    if doc.nodes_of("A") and not any(r["label"] == BLOCK for r in out):
        out.append(_issue(checker, PASS, doc.rel, "가정의 상태가 전부 읽히고 해소에 근거가 있다"))
    return out


# ---------------------------------------------------------------------------
# PLAN-VAGUE — 모호 서술
# ---------------------------------------------------------------------------

def check_vague(doc: PlanDoc) -> list:
    """가치 가설·요구사항에 측정 불가능한 서술이 쓰였는가. 전부 CONCERN (문체 판정은 판정자 몫)."""
    checker = "PLAN-VAGUE"
    out = []
    targets = [("2절(가치 가설)", doc.section_text(2))]
    targets += [(rid, node["title"] + "\n" + node["body"])
                for rid, node in sorted(doc.nodes_of("R").items())]

    for where, text in targets:
        for found in _VAGUE_RE.finditer(text):
            out.append(_issue(checker, CONCERN, f"{doc.rel} :: {where}",
                              f"'{found.group(0)}' — 측정할 수 없는 서술이다. "
                              "지표(M)로 바꾸거나, 지표를 가리키게 한다"))
    if not out:
        out.append(_issue(checker, PASS, doc.rel, "측정 불가능한 서술이 없다"))
    return out


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

#: 검사기 등록 — 커맨드·테스트·rubric·문서가 **이 하나에서** 목록을 도출한다.
#: 손으로 적은 사본을 어디에도 두지 않는다 (아홉 번째 공회전 형태 회피).
CHECKERS = {
    "PLAN-PARSE": check_parse,
    "PLAN-ID": check_id,
    "PLAN-SEC": check_sec,
    "PLAN-MET": check_met,
    "PLAN-TRACE": check_trace,
    "PLAN-SCOPE": check_scope,
    "PLAN-ASSUME": check_assume,
    "PLAN-VAGUE": check_vague,
}

_ORDER = {BLOCK: 0, CONCERN: 1, INFO: 2, PASS: 3}


def run_checks(doc: PlanDoc, only: list | None = None) -> list:
    """주어진 문서에 검사기를 돌린다. `only` 가 있으면 그것만."""
    results = []
    for name in (only or list(CHECKERS)):
        results.extend(CHECKERS[name](doc))
    return results


def load_doc(path: Path) -> PlanDoc:
    """문서 하나를 읽어 파싱한다."""
    return PlanDoc(path, path.read_text(encoding="utf-8"))


def _targets(arg: str | None) -> list:
    """
    검사 대상 문서 목록을 정한다.

    고르는 술어는 `_briefs_in` 하나다 — `_strays` 가 미끼를 판별할 때 쓰는 것과
    **같은 함수**다. 둘이 각자 glob 을 들고 있으면 대상도 미끼도 아닌 문서가
    생기고, 그 문서는 아무도 보지 않는다.
    """
    if arg:
        path = Path(arg)
        return [(path if path.is_absolute() else Path.cwd() / path).resolve()]
    return _briefs_in(_brief_dir())


def _scope_line(docs: list) -> str:
    """
    무엇을 보았는지 **먼저** 찍는다.

    "BLOCK 0" 이 '깨끗하다' 인지 '아무것도 안 봤다' 인지를 독자가 구별할 수 있어야
    한다 — 범위를 적지 않은 초록은 둘을 똑같이 보이게 만든다 (ADR-026 결정 3).
    """
    kinds = Counter(kind for doc in docs for _, kind, _, _ in doc.node_order)
    parts = [f"{kind}{kinds.get(kind, 0)}건" for kind in sorted(_NODE_KINDS)]
    metrics = sum(len(doc.metric_order) for doc in docs)
    return (f"범위: 문서 {len(docs)}건 · 노드 {' / '.join(parts)} · 지표 M{metrics}건")


def _selected_checkers(raw: str | None):
    """`--only` 를 해석한다. 모르는 이름이면 `None` — 조용히 무시하지 않는다."""
    if not raw:
        return list(CHECKERS)
    names = [c.strip().upper() for c in raw.split(",")]
    unknown = [c for c in names if c not in CHECKERS]
    if unknown:
        print(f"알 수 없는 검사기: {', '.join(unknown)}", file=sys.stderr)
        print(f"아는 것: {', '.join(CHECKERS)}", file=sys.stderr)
        return None
    return names


def _print_results(results: list, verbose: bool) -> dict:
    """판정을 심각도 순으로 출력하고 라벨별 건수를 돌려준다."""
    counts = {label: 0 for label in _ORDER}
    for res in sorted(results, key=lambda r: (_ORDER[r["label"]], r["id"], r["target"])):
        counts[res["label"]] += 1
        if res["label"] != PASS or verbose:
            print(f"{res['id']:<12} {res['label']:<8} {res['target']}\n"
                  f"{'':<21}{res['message']}")
    print("\n" + " / ".join(f"{counts[l]} {l}" for l in (BLOCK, CONCERN, INFO, PASS)))
    return counts


def _load_targets(args) -> list | None:
    """검사 대상을 읽어 파싱한다. 판정할 수 없으면 None (호출자가 종료 코드로 번역)."""
    paths = _targets(args.target)
    if not paths:
        # 대상 0 을 조용한 성공으로 읽지 않는다 (rubric P3).
        where = args.target or f"{_brief_dir()}/*.md"
        print(f"검사 대상 문서가 0 건이다 ({where}) — '깨끗하다' 가 아니라 '볼 것이 "
              "없었다' 이므로 통과로 쓰지 않는다.\n부르는 쪽이 '기획 문서가 아직 "
              "없다' 를 정상으로 다루려면, 부르기 전에 문서 존재를 확인한다 "
              "(exit 2 를 0 으로 읽지 않는다)", file=sys.stderr)
        return None

    docs = []
    for path in paths:
        if not path.is_file():
            print(f"읽을 수 없다: {path}", file=sys.stderr)
            return None
        try:
            docs.append(load_doc(path))
        except (OSError, UnicodeDecodeError) as exc:
            # 읽다 실패한 것을 트레이스백으로 터뜨리지 않는다 — '판정하지 못했다'(2)이지
            # 'BLOCK 이다'(1)가 아니다. 부르는 쪽이 둘을 구별해야 한다.
            print(f"읽지 못했다: {path} — {type(exc).__name__}: {exc}", file=sys.stderr)
            return None
    return docs


def cmd_check(args) -> int:
    """검사를 실행하고 결과를 출력한다. `--strict` 면 BLOCK 1건에 exit 1."""
    only = _selected_checkers(args.only)
    if only is None:
        return 2

    try:
        docs = _load_targets(args)
    except SharedSpaceError as exc:
        # 배치가 틀린 것은 **2 가 아니라 1** 이다. 2 로 내면 부르는 쪽의
        # '문서가 아직 없다(정상)' 분기로 흘러들어 조용히 통과한다.
        print(exc, file=sys.stderr)
        return 1
    if docs is None:
        return 2

    print(_scope_line(docs))

    results = []
    for doc in docs:
        results.extend(run_checks(doc, only))

    counts = _print_results(results, args.verbose)
    return 1 if (args.strict and counts[BLOCK]) else 0


def cmd_targets(_args) -> int:
    """
    검사 대상 문서를 한 줄씩 출력한다. 1건 이상 0 · 0건 2 · 배치 결함 1.

    **부르는 쪽이 '기획 문서가 있는가' 를 자기 glob 으로 판정하지 않게** 하려고
    둔다. 첫 판에서 `handoff.md` 는 `*-brief.md` 를, `_targets()` 는 `*.md` 를
    봐서 **두 경계가 갈렸다** — 검사기가 대상으로 보는 문서가 있는데 게이트가
    안 불리는 창이 열렸다. 같은 사실에 glob 을 둘 두지 않는다.

    종료 코드가 **셋**인 이유: '문서가 없다'(2, 정상)와 '공유 공간 선언이
    깨졌다'(1, 결함)를 한 코드로 내면 부르는 쪽이 구별할 수 없고, 구별하지
    못하는 쪽은 늘 관대한 해석을 고른다.
    """
    try:
        paths = _targets(None)
    except SharedSpaceError as exc:
        print(exc, file=sys.stderr)
        return 1
    for path in paths:
        print(path)
    return 0 if paths else 2


def cmd_shared(_args) -> int:
    """
    공유 공간 디렉토리를 **stdout 한 줄로** 출력한다 (선언 출처·쓰는 쪽은 stderr).

    거처를 외우지 말고 **묻게** 하려고 둔다. 조립기·인계 게이트·PM 에이전트가
    각자 경로를 적어 두면 사본이 셋이 되고, 셋은 갈린다.
    """
    try:
        briefs, writer, source = _shared_space()
    except SharedSpaceError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(briefs)
    print(f"선언: {source if source else '없음 — 단독 배치(내 트리)'}", file=sys.stderr)
    print(f"쓰는 쪽: {writer}", file=sys.stderr)
    return 0


def cmd_writer(_args) -> int:
    """
    brief 를 **쓸 수 있는 쪽**을 출력한다 (`planning` | `develop`).

    두 하네스 모두에 PM 역할이 있어서, 쓰는 자리가 둘이 될 수 있다. 그 사실을
    양쪽 산문에 적으면 갈리므로 **여기서 묻는다**.
    """
    try:
        _, writer, _ = _shared_space()
    except SharedSpaceError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(writer)
    return 0


def _git(args: list, cwd: Path) -> tuple:
    """`git` 을 돌리고 `(returncode, 출력)`. 터뜨리지 않는다 — 부재도 사실이다."""
    try:
        proc = subprocess.run(["git", *args], cwd=str(cwd),
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        return (127, f"{type(exc).__name__}: {exc}")
    return (proc.returncode, (proc.stdout.strip() or proc.stderr.strip()))


def cmd_sync_state(args) -> int:
    """
    공유 공간의 **내 사본이 원격과 같은가**. 0=판정해도 된다 / 1=멈춘다 / 2=확인 불가.

    기획 PC 와 개발 PC 가 같은 리포를 각자 클론하면 파일은 git 이 날라 준다.
    그래서 남는 위험은 전송이 아니라 **시점**이다 — 개발 PC 가 아직 pull 하지
    않은 brief 를 판정하고 초록을 내면, 그 초록은 **지난주 문서에 대한 것**이다.
    아무도 거짓말을 한 적이 없는데 결과가 거짓이 된다.

    세 갈래로 나누는 이유: '뒤처졌다'(확인된 사실)와 '모른다'(오프라인·upstream
    없음)는 **다른 사실**이다. 둘을 BLOCK 으로 묶으면 비행기에서 게이트가 늘
    막혀 꺼지고, 둘을 통과로 묶으면 게이트가 거짓말을 한다.
    """
    try:
        briefs, _, _ = _shared_space()
    except SharedSpaceError as exc:
        print(exc, file=sys.stderr)
        return 1

    code, top = _git(["rev-parse", "--show-toplevel"], briefs)
    if code != 0:
        print(f"공유 공간이 git 리포 안이 아니다 ({briefs}) — 신선도를 확인할 수 없다.\n"
              f"  {top}", file=sys.stderr)
        return 2
    root = Path(top)
    rel = str(briefs.relative_to(root.resolve())) if briefs.is_relative_to(root.resolve()) else "."

    code, upstream = _git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], root)
    if code != 0:
        print(f"upstream 이 없다 ({root}) — 비교 대상이 없으므로 신선도를 확인할 수 "
              f"없다. `git branch --set-upstream-to=…` 로 연결한다", file=sys.stderr)
        return 2

    if args.fetch:
        code, out = _git(["fetch", "--quiet"], root)
        if code != 0:
            print(f"원격을 가져오지 못했다 (오프라인?) — 마지막으로 가져온 시점 기준으로만 "
                  f"말할 수 있다.\n  {out}", file=sys.stderr)
            return 2
    else:
        _, gitdir = _git(["rev-parse", "--absolute-git-dir"], root)
        head = Path(gitdir) / "FETCH_HEAD"
        age = f"{int((time.time() - head.stat().st_mtime) // 60)}분 전" if head.is_file() else "기록 없음"
        print(f"· 마지막 fetch: {age} (--fetch 로 지금 확인한다)", file=sys.stderr)

    def _count(spec: str) -> int:
        code, out = _git(["rev-list", "--count", spec, "--", rel], root)
        return int(out) if code == 0 and out.isdigit() else 0

    behind = _count(f"HEAD..{upstream}")
    ahead = _count(f"{upstream}..HEAD")
    _, dirty = _git(["status", "--porcelain", "--", rel], root)

    print(f"공유 공간: {briefs}")
    print(f"upstream : {upstream} — 뒤처짐 {behind} · 앞섬 {ahead}"
          + (f" · 커밋 안 된 변경 {len(dirty.splitlines())}건" if dirty else ""))

    if behind:
        print(f"\n원격에 내가 없는 brief 커밋이 {behind}건 있다 — 지금 판정하면 그 초록은 "
              f"**내 사본에 대한 것**이지 합의된 문서에 대한 것이 아니다.\n"
              f"  git -C {root} pull", file=sys.stderr)
        return 1
    return 0


def cmd_sections(_args) -> int:
    """필수 절 목록을 출력한다 — 템플릿·문서가 이 출력에서 도출하게 하기 위한 것."""
    for num, title in _REQUIRED_SECTIONS:
        print(f"## {num}. {title}")
    return 0


def cmd_checkers(_args) -> int:
    """검사기 목록을 출력한다 — 수를 세지 않고 이름으로 가리키기 위한 것."""
    for name, func in CHECKERS.items():
        summary = (func.__doc__ or "").strip().splitlines()[0]
        print(f"{name:<12} {summary}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """파서를 따로 만든다 — 문서가 인용한 명령을 **부수효과 없이** 검증할 수 있게."""
    parser = argparse.ArgumentParser(
        prog="plan_lint.py", description="기획 산출물(제품 brief) 정합성 검사")
    subs = parser.add_subparsers(dest="command", required=True)

    check = subs.add_parser("check", help="검사 실행")
    check.add_argument("--target", help="특정 문서 경로 (미지정 시 docs/product/*.md)")
    check.add_argument("--only", help=f"검사기 지정 (쉼표 구분): {', '.join(CHECKERS)}")
    check.add_argument("--strict", action="store_true", help="BLOCK 1건이라도 있으면 exit 1")
    check.add_argument("--verbose", action="store_true", help="PASS 도 출력")
    check.set_defaults(func=cmd_check)

    subs.add_parser("targets", help="검사 대상 문서 출력 (0건 2 · 배치 결함 1)"
                    ).set_defaults(func=cmd_targets)
    subs.add_parser("shared", help="공유 공간 디렉토리 출력 (도출)"
                    ).set_defaults(func=cmd_shared)
    subs.add_parser("writer", help="brief 를 쓸 수 있는 쪽 출력 (planning | develop)"
                    ).set_defaults(func=cmd_writer)

    sync = subs.add_parser("sync-state", help="공유 공간 신선도 (0 같다 · 1 뒤처짐 · 2 확인 불가)")
    sync.add_argument("--fetch", action="store_true", help="원격을 지금 가져와서 비교")
    sync.set_defaults(func=cmd_sync_state)

    subs.add_parser("sections", help="필수 절 목록 출력").set_defaults(func=cmd_sections)
    subs.add_parser("checkers", help="검사기 목록 출력").set_defaults(func=cmd_checkers)

    return parser


def main() -> int:
    """CLI 진입점."""
    args = _build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
