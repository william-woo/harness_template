#!/usr/bin/env python3
"""
verify_loop.py — Loop 2 (검증 루프) 정형화 (claude.loope 전용)

LangChain "loop engineering" 의 Loop 2(Verification Loop)를 하네스에 이식한 것.
하네스는 이미 Reviewer→NEEDS REVISION→재시도 + QA 게이트 + 3회 에스컬레이션 규칙을
갖고 있으나, **rubric 이 암묵적이고 재시도 상태가 코드화돼 있지 않다**. 이 헬퍼가:

  ① 명시적 rubric 로드 (.claude/rubrics/<name>.md — MUST/SHOULD 체크리스트)
  ② grader 판정을 **이력**으로 추적 (.claude/state/verify-loop/<feature>.json 의 attempts)
  ③ 재시도 예산 집계 + 에스컬레이션 자동 판정 (기본 3회)
  ④ grader 종류 구분 — 결정론(lint/design-review/qa-browser/test) vs LLM-judge(reviewer/qa)

즉 "이미 도는 루프를 명시적·유계(bounded)로 만든다" (프레임워크를 짓지 않음 — Karpathy).

## 상태는 전이하지 않고 **파생**한다 (ADR-024)

`status`·`revision_count`·`gates_*` 는 저장된 값이 아니라 `attempts` 의 **순수 함수**다
(`_derive`). 이벤트마다 전이시키면 `status` 하나가 서로 독립인 네 사실(판정·게이트·예산·
종결)을 4값 enum 에 접게 되고, 모든 규칙이 "둘이 어긋나면 누가 이기나" 로만 표현된다 —
세 라운드의 결함이 전부 거기서 났다. 게다가 직전 1건만 보고 재계산하므로 **같은 두 사실이
순서에 따라 다른 결론**을 냈다 (`lint fail → reviewer pass` 는 통과, 반대 순서는 아님).

차원을 접지 말고 3개로 나눠 각각 이력에서 집계한다:

  판정   마지막 판정 이벤트 — judge(reviewer·qa) 전부 + architect 의 `fail`(설계 거부)
  게이트  결정론 grader **별 마지막** verdict. `pass` 가 아닌 것이 하나라도 있으면 broken
  예산   **마지막 architect 이벤트 이후**의 judge `revision` 수

  failed     ← 판정 == fail
  passed     ← 판정 == pass  그리고  broken 없음  그리고  예산 미소진
  escalated  ← 예산 소진
  in-loop    ← 그 외

저장은 소비자 호환을 위해 유지하되(`hill_climb.py` 가 `status`/`revision_count` 를 읽는다)
**신뢰하지 않는다** — 읽을 때마다 이력에서 다시 계산한다. 그래서 상태 파일을 손으로 고쳐도
다음 `record` 가 바로잡는다.

## 건수와 **항목 본문**은 다른 것이다 (F034)

`--must 3 --should 6` 은 **몇 건인지**만 남긴다. 무엇이었는지는 `--notes` 에 섞여 들어가는데,
`notes` 는 한 줄 요약이라 개행이 공백이 되고 2000자에서 잘린다. 그래서 F020 재검토 때
3차 리뷰의 SHOULD 6건·CONSIDER 6건 중 **어느 것도 기록에서 복원되지 않았다** — 루프가
"재시도 상태를 코드화한다"(ADR-014) 고 선언했는데 정작 재시도를 유발한 근거가 루프 밖에 있었다.

`--item` 은 항목 본문을 **건수와 별도로** 보존한다. 절단은 `notes` 에만 적용되고
항목 본문에는 적용되지 않는다 — 개행도 그대로 남는다 (한 줄 요약이 아니기 때문이다).
대신 attempt 하나의 항목 **총량**에 상한이 있고, 넘으면 **부작용 없이 거부**한다.
말없이 잘라 두면 다음 사람은 잘렸다는 사실조차 모른다.

사용법:
  python3 .claude/bin/verify_loop.py start F001 --rubric code-review
  python3 .claude/bin/verify_loop.py record F001 --grader lint --verdict pass
  python3 .claude/bin/verify_loop.py record F001 --grader reviewer --verdict revision --must 1 --should 2 --notes "docstring 누락"
  python3 .claude/bin/verify_loop.py record F001 --grader reviewer --verdict revision \
      --must 1 --should 1 \
      --item "MUST-1: _derive 가 미기록 게이트를 통과로 읽는다 (verify_loop.py:210)" \
      --item "SHOULD-1: notes 절단 경계에 테스트가 없다"
  python3 .claude/bin/verify_loop.py record F001 --grader reviewer --verdict pass
  python3 .claude/bin/verify_loop.py record F001 --grader architect --verdict pass --notes "범위 축소 결정"  # 에스컬레이션 해제
  python3 .claude/bin/verify_loop.py status F001
  python3 .claude/bin/verify_loop.py rubric code-review     # rubric 표시
  python3 .claude/bin/verify_loop.py list                   # 진행중 루프
  python3 .claude/bin/verify_loop.py self                   # 점검

상태 위치: .claude/state/verify-loop/<feature>.json (런타임 gitignore)
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _project_root() -> Path:
    """하네스 루트 ($CLAUDE_PROJECT_DIR > 스크립트 위치 기준 parent×3)."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and Path(env).is_dir():
        return Path(env)
    return Path(__file__).resolve().parent.parent.parent


_ROOT = _project_root()
_STATE = _ROOT / ".claude" / "state" / "verify-loop"
_RUBRICS = _ROOT / ".claude" / "rubrics"

_ESCALATION_THRESHOLD = 3  # NEEDS REVISION N회 → 에스컬레이션 (reviewer.md 규칙과 일치)

# grader 종류 (LangChain: 결정론 grader vs LLM-judge grader).
# 결정론 = 프로그램이 pass/fail 판정 / judge = 에이전트가 판단.
# `mutation` 은 `tests/mutation_guard.py` 다 — "이번 변경이 만든 판정 중 아무
# 테스트도 요구하지 않는 것이 있는가". F021 에서 **세 라운드 연속** 같은 결함이
# 그 지적을 고친 커밋에서 재발했고, 세 번 다 처방이 산문이라 샜다 (3차 MUST-1 ·
# 5차 MUST-2 · 6차 MUST-3). 결정론 grader 로 두어 루프에 기록이 남게 한다.
_DETERMINISTIC = {"lint", "design-review", "qa-browser", "test", "mutation"}
_JUDGE = {"reviewer", "qa"}
# 에스컬레이션 처리자 — 재검토를 **수행한** 역할이고, 판정을 낸 역할과 달라야 한다.
# 루프를 닫지는 못한다 (판정은 judge 의 몫) — 예산을 갱신할 뿐이다 (ADR-024 결정 3).
_ESCALATION_HANDLER = {"architect"}

#: judge 가 루프를 **닫으려면** 기록돼 있어야 하는 결정론 게이트 (F042 AC7).
#:
#: `_derive` 는 기록되지 않은 게이트를 `gates` 에 담지 않는다. 그래서 `broken` 이 비고,
#: `verdict == "pass" and not broken` 이 성립해 **미기록이 통과로 읽힌다**. 실측
#: (2026-11-24): 루프 15 중 `passed` 10, 그 중 결정론 게이트 기록이 **0건인 것이 8**
#: 이었다 — `test` 기록을 가진 루프가 하나, `mutation` 기록을 가진 루프도 하나다.
#:
#: `_DETERMINISTIC` **전체가 아니다**: `design-review`·`qa-browser` 는 CLAUDE.md 의
#: 호출 기준대로 조건부다 (UI·IA 변경이 없으면 안 부르는 것이 맞다). 여기 있는 셋은
#: 변경 종류와 무관하게 **항상 돌릴 수 있는 것**이다.
#:
#: 거처가 `_record_locked` 이고 `_derive` 가 **아닌** 이유: 파생에 넣으면 이미 닫힌
#: 루프의 라벨이 **소급해 뒤집힌다**. 과거를 다시 판정하는 것은 이 모듈의 계약
#: (요약은 `attempts` 의 순수 함수)과도 어긋난다 — 기록 시점에 막는다.
#:
#: 정직하게: 이 모듈은 아무것도 **실행하지 않는다**. 기록은 측정이 아니라 **주장**이고,
#: 이 게이트가 바꾸는 것은 조용한 누락을 **보이는 주장**으로 만드는 것뿐이다.
#: 거짓 기록은 막지 못한다.
_REQUIRED_GATES = {"test", "lint", "mutation"}

_VERDICTS = ("pass", "revision", "fail")
# `_print_loop` 가 직접 첨자하는 키들 — 없으면 목록 전체가 죽는다.
# `_derive` 도 grader·verdict 를 읽으므로 같은 필터가 파생 입력까지 보장한다.
_REQUIRED_ATTEMPT_KEYS = {"n", "grader", "kind", "verdict"}

#: attempt 하나가 보존할 수 있는 항목 본문의 **총 문자수** (F034).
#:
#: 상한이 필요한 이유는 `notes` 때와 같다 — 100KB 짜리 입력이 그대로 저장되면 `list` 가
#: 통째로 읽을 수 없게 된다. 처분이 **절단이 아니라 거부**인 이유는 다르다: 항목 본문은
#: 재검토가 읽을 **근거**이고, 말없이 자르면 다음 사람은 잘렸다는 사실조차 모른다
#: (`notes` 로 그 일이 실제로 일어났다 — 그것이 이 기능의 존재 이유다).
#: 거부는 부작용이 없고 이유를 말하므로, 리뷰어가 나눠 적으면 그대로 다 남는다.
#:
#: 40000 자는 실측 기준 **한 라운드가 닿을 수 없는 값**이다 — F020 루프 파일 전체(14 라운드)가
#: 12KB 다. 즉 정상 사용에서는 이 경계가 보이지 않는다.
_ITEMS_BUDGET = 40000


def _now() -> str:
    """UTC ISO 타임스탬프."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _grader_kind(grader: str) -> str:
    """grader 이름 → 표시용 종류(deterministic|judge|handler).

    미등록 이름은 여기 오지 않는다 — `cmd_record` 가 먼저 거부한다 (MUST-2).
    예전엔 미등록을 **judge 로 승격**시켰고, judge 의 pass 는 루프를 통과시키므로
    `--grader Lint` 오타 하나가 게이트를 통째로 건너뛰었다. 권한이 큰 쪽을 기본값으로
    두는 것이 fail-open 이다.

    이 값은 attempt 에 **라벨**로만 남는다. `_derive` 는 저장된 `kind` 가 아니라 grader
    이름으로 분류한다 — 저장된 라벨을 믿으면 손으로 고친 `kind` 하나가 판정을 바꾼다.
    """
    if grader in _DETERMINISTIC:
        return "deterministic"
    if grader in _ESCALATION_HANDLER:
        return "handler"
    return "judge"


# feature id·rubric 이름은 **파일 경로 성분**이 된다. 검증 없이 쓰면 상태 디렉토리를
# 벗어난다 (실측: `start ../../pwn` → `.claude/pwn.json` 생성).
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _safe_name(value: str, what: str) -> str:
    """경로 성분으로 쓸 이름을 검증한다. 위반이면 SystemExit(2).

    화이트리스트로 거르고 `..` 를 따로 막는다 — `.` 가 허용 문자라 `..` 만으로도
    상위로 갈 수 있기 때문이다.
    """
    name = (value or "").strip()
    if not _NAME_RE.match(name) or ".." in name:
        print(f"[verify-loop] ❌ 잘못된 {what}: {value!r}")
        print("  영숫자로 시작하고 영숫자·`.`·`_`·`-` 만, 64자 이내 (`..` 불가)")
        raise SystemExit(2)
    return name


def _loop_path(feature: str) -> Path:
    """feature 의 루프 상태 파일 경로."""
    return _STATE / f"{_safe_name(feature, 'feature id')}.json"


def _clean_item(text: str) -> str:
    """항목 본문에서 **터미널 제어문자만** 지운다 — 개행·탭은 남긴다 (F034).

    `notes` 는 개행까지 공백으로 바꾼다. 한 줄 요약이라 여러 줄로 번지면 다른 판정 항목과
    구분이 안 되기 때문이다. 항목 본문은 반대다 — 여러 줄인 것이 정상이고, `_print_loop`
    가 이어지는 줄을 들여쓰기로 묶으므로 섞이지 않는다.

    남기는 것은 `\\t`(09)·`\\n`(0a) 둘뿐이다. `\\r`(0d)·ESC(1b)는 지운다 — 캐리지 리턴은
    출력된 줄을 덮어쓸 수 있고 ESC 는 ANSI 주입이다 (`notes` 에서 실측된 경로).
    """
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", text)


def _normalize_items(attempt: dict) -> dict:
    """attempt 의 보존 항목을 **읽을 수 있는 것만** 남기고, 읽지 못한 수를 따로 적는다.

    읽기 실패를 조용한 0건으로 읽으면 에스컬레이션 재검토가 **빈 근거 위에서** 돈다 —
    이 리포가 반복해 고쳐 온 "모르는 것을 괜찮음으로 읽는" 결함이다. 그래서
    "항목이 원래 없다"(키 자체가 없는 옛 파일)와 "보존이 깨졌다"(비문자열·비리스트)를
    **다른 사실로** 남긴다.

    `items_unreadable` 은 **단조**다 — 정리된 내용을 저장하고 나면 다음 읽기에서는 셀
    것이 없으므로, 이미 기록된 수를 함께 본다. 올려 적는 위조는 더 의심스러워질 뿐이라
    안전한 방향이고, 내려 적는 위조는 `max` 가 막는다.
    """
    raw = attempt.get("items")
    if isinstance(raw, list):
        good = [c for c in (_clean_item(x) for x in raw if isinstance(x, str)) if c.strip()]
        lost = sum(1 for x in raw if not isinstance(x, str))
    else:
        # 리스트가 아니다 — 몇 건이었는지 알 수 없다. 0 으로 적으면 "원래 없음" 과
        # 구별되지 않으므로 **최소 1건 유실**로 적는다 (모르는 것을 0 으로 읽지 않는다).
        # `items` 키 자체가 없는 경우만 0 이다 — 그때는 아래 `prior` 가 사실을 쥐고 있다.
        good, lost = [], 0 if "items" not in attempt else 1
    prior = attempt.get("items_unreadable")
    lost = max(lost, prior if isinstance(prior, int) and not isinstance(prior, bool) else 0)
    if good:
        attempt["items"] = good
    else:
        attempt.pop("items", None)
    if lost:
        attempt["items_unreadable"] = lost
    else:
        attempt.pop("items_unreadable", None)
    return attempt


def _collect_items(args) -> tuple:
    """`--item` 입력을 정리한다 → `(항목 목록, 거부 사유 or None)`.

    순수 함수다 — 검증(`cmd_record`)과 기록(`_record_locked`) 두 곳이 같은 답을 봐야 한다.
    한쪽에만 두면 "검증한 것" 과 "저장한 것" 이 갈린다 (이 파일이 `_safe_name` 으로 한 번
    겪은 일이다 — 검증은 feature 에만 걸려 있었다).
    """
    items = [c for c in (_clean_item(x) for x in (getattr(args, "item", None) or []))
             if c.strip()]
    total = sum(len(x) for x in items)
    if total > _ITEMS_BUDGET:
        return [], (f"항목 본문 총 {total}자 > 상한 {_ITEMS_BUDGET}자 — 기록하지 않았다.\n"
                    "  항목 본문은 절단하지 않는다(그게 이 필드의 존재 이유다). "
                    "라운드를 나눠 기록하거나 본문을 줄여라.")
    return items, None


def _derive(attempts: list, threshold: int) -> dict:
    """판정 이력 → 요약 필드. **순수 함수** — 변이도 I/O 도 없다 (ADR-024 결정 1).

    전이 사슬(현재 상태 × 이벤트 → 다음 상태)을 쓰지 않는 이유는 모듈 docstring 에 있다.
    여기서는 독립인 세 차원을 각각 **전체 이력**에서 집계하고, 넷째로 그 셋을 합친다.

    Args:
        attempts: append-only 판정 이력 (`_read_loop` 가 필수 키를 보장한 원소들)
        threshold: 에스컬레이션 임계 — judge revision 몇 회에 멈출 것인가

    Returns:
        dict: 상태 파일에 그대로 병합할 요약 필드
            (`status`/`revision_count`/`gates_passed`/`gates_broken`,
             해당될 때만 `escalated_at`/`escalation_acked`)
    """
    verdict = None              # 차원 ① 판정
    gates: dict[str, str] = {}  # 차원 ② 게이트 (grader → **마지막** verdict)
    budget, escalated_at, acked = 0, None, None   # 차원 ③ 예산
    for a in attempts:
        grader, v, ts = a.get("grader"), a.get("verdict"), a.get("ts")
        if grader in _ESCALATION_HANDLER:
            # 재검토가 있었다 — 예산을 **갱신**한다. 이것이 없어서 ack 뒤 예산이 1회뿐이었고
            # rev 8 짜리 feature 는 architect 왕복 6회를 요구했다 (ADR-024 실측 4).
            if budget >= threshold:
                # 실제로 **막혀 있던 것을 푼 경우만** ack 으로 기록한다. 예산이 남아 있는데
                # 들른 architect 까지 ack 으로 적으면, 있지도 않은 에스컬레이션이 해제된
                # 것처럼 보인다 — 이 ADR 이 없애려는 종류의 조용한 거짓이다.
                acked = {"by": grader, "at": ts, "note": a.get("notes", "")}
            budget, escalated_at = 0, None
            if v == "fail":
                # 설계 거부는 설계자의 고유 권한이다. 예전엔 architect 의 verdict 가
                # pass·revision·fail 모두 같은 결과였다 — 필수 인자인데 의미가 없었다.
                verdict = "fail"
        elif grader in _JUDGE:
            verdict = v
            if v == "revision":
                budget += 1
                if budget == threshold:
                    escalated_at = ts   # 언제 넘었는지 — 없으면 "재검토 대기" 인지 모른다
        elif grader in _DETERMINISTIC:
            # 덮어쓴다 — 게이트는 **마지막** 결과만 유효하다. fail→pass 와 pass→fail 이
            # 대칭이 되고, 그래서 순서 의존이 사라진다 (ADR-024 실측 1).
            gates[grader] = v
    # 결정론 `revision` 도 "아직 통과 못 함" 이다. `fail` 만 broken 으로 보면 드라이버가
    # 포기한 루프(마지막이 revision)가 통과로 읽힌다.
    broken = sorted(g for g, v in gates.items() if v != "pass")
    exhausted = budget >= threshold

    if verdict == "fail":
        status = "failed"
    elif verdict == "pass" and not broken and not exhausted:
        status = "passed"
    elif exhausted:
        status = "escalated"
    else:
        status = "in-loop"

    # `status` 는 **표시용 요약**이다. 동작을 바꾸는 코드는 이 합쳐진 값이 아니라
    # 차원 필드를 읽는다 (ADR-024 결정 8). 예산 차원을 불리언으로 함께 내보내는 이유는
    # 비교식을 호출처에 두면 **호출처마다 임계 정규화를 다시** 해야 하기 때문이다 —
    # `cycle_driver._vl_norm` 은 `revision_count` 만 정규화하고 `escalation_threshold`
    # 는 정규화하지 않는다. 그 누락이 곧 다음 라운드의 결함이 된다.
    summary = {"status": status, "revision_count": budget,
               "budget_exhausted": exhausted,
               "gates_passed": sorted(g for g, v in gates.items() if v == "pass"),
               "gates_broken": broken}
    if escalated_at:
        summary["escalated_at"] = escalated_at
    if acked:
        summary["escalation_acked"] = acked
    return summary


def _apply_derived(loop: dict) -> dict:
    """루프의 요약 필드를 이력에서 다시 계산해 덮어쓴다.

    저장 직전·읽기 직후 양쪽에서 부른다. 요약 필드는 전부 파생이므로 **손으로 고쳐도
    다음 record 가 바로잡는다** — 실측 7(사람이 `status` 를 직접 교정하고
    `status_restored` 같은 키를 남긴 것)의 필요 자체를 없앤다.
    """
    derived = _derive(loop["attempts"], loop["escalation_threshold"])
    for key in ("escalated_at", "escalation_acked"):
        loop.pop(key, None)   # 파생되지 않으면 남아 있으면 안 된다 (ack 으로 해제된 뒤 등)
    loop.update(derived)
    return loop


def _quarantine(path: Path, why: str) -> None:
    """손상·비정형 상태 파일을 `*.corrupt-<ts>` 로 치우고 None 을 돌려준다.

    삭제하지 않는 이유: 원인을 남겨야 다음 사람이 무슨 일이 있었는지 안다.
    파싱 오류와 형태 오류가 **같은 주소**를 쓰게 모아 둔다 — 갈라 두면 한쪽만 고친다.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    quarantined = path.with_suffix(f".json.corrupt-{stamp}")
    try:
        os.replace(path, quarantined)
    except OSError:
        pass
    print(f"[verify-loop] ⚠️ 상태 파일 {why} — {quarantined.name} 로 보존하고 새로 시작")
    return None


def _read_loop(path: Path) -> dict | None:
    """상태 파일 하나를 **안전하게** 읽는다. 손상이면 옆으로 치우고 None.

    한 파일이 깨졌다고 `list` 가 정상 파일까지 못 보여주거나 `record` 가 영구히
    실패하면, 그 feature 의 루프는 되살릴 수 없다 (실측: torn JSON 1건에 세 명령 모두
    traceback). 삭제하지 않고 `*.corrupt-<ts>` 로 보존해 원인을 남긴다.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError, OSError) as exc:
        # 디렉토리·권한 오류까지 "손상" 으로 보고 **rename** 하면 안 된다 — 예전엔
        # `IsADirectoryError` 에 디렉토리를 통째로 옆으로 치웠다. 읽기 실패 종류를 좁힌다.
        if isinstance(exc, OSError) and not isinstance(exc, (IsADirectoryError, PermissionError)):
            raise
        if isinstance(exc, (IsADirectoryError, PermissionError)):
            print(f"[verify-loop] ⚠️ 상태 파일을 읽을 수 없음(건너뜀): {path.name} — "
                  f"{type(exc).__name__}")
            return None
        return _quarantine(path, f"손상 ({type(exc).__name__}: {str(exc)[:60]})")
    # 형태까지 본다 — 파싱만 통과한 비정형은 소비 지점에서 KeyError/AttributeError 가 된다.
    if not isinstance(data, dict) or not isinstance(data.get("attempts"), list):
        # 예전엔 여기서 None 만 돌려줬고, 그러면 자동 start 가 그 파일을 **덮어썼다**.
        # "손상은 삭제하지 않고 보존한다" 는 약속이 파싱 오류에만 적용됐던 것이다.
        return _quarantine(path, "형태 오류(최상위 dict + attempts list 아님)")

    # `feature` 키는 **파일명이 SSOT** 다. 예전엔 `setdefault` 라 키가 있으면 그대로
    # 믿었고, 내용이 다른 feature 를 가리키면 `_save` 가 **다른 파일에 써서** 원본은
    # 영영 갱신되지 않았다 (락은 F001, 쓰기는 F002 — 교차 lost update).
    data["feature"] = path.stem
    data["escalation_threshold"] = _as_count(
        data.get("escalation_threshold"), _ESCALATION_THRESHOLD, minimum=1)
    if not isinstance(data.get("rubric"), str) or not data["rubric"].strip():
        data["rubric"] = "code-review"
    # attempt 원소도 소비 지점(`_print_loop` 의 `a['n']`)이 직접 첨자한다 — 필수 키가
    # 없는 원소 하나에 `list` 가 통째로 죽었다. dict 여부만으로는 부족하다.
    data["attempts"] = [_normalize_items(a) for a in data["attempts"]
                        if isinstance(a, dict) and _REQUIRED_ATTEMPT_KEYS <= a.keys()]
    # 저장된 `status`·`revision_count`·`gates_*` 는 **읽지 않는다** — 이력에서 다시 센다.
    # 그래서 `revision_count: "3"` 같은 타입 오염이 방어 대상이 아니라 아예 없는 상태가 된다
    # (예전엔 `+= 1` 이 TypeError 로 매 record 마다 같은 자리에서 죽는 영구 wedge 였다).
    return _apply_derived(data)


def _as_count(value: object, default: int, minimum: int = 0) -> int:
    """정수 입력을 안전하게 읽는다 (bool 은 정수가 아니다).

    `escalation_threshold` 는 파생이 아니라 **입력**이라 여전히 검증이 필요하다 —
    None 이면 `>=` 비교가 터지고 0 이면 모든 루프가 즉시 에스컬레이션한다.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        return default
    return value


def _load(feature: str) -> dict | None:
    """루프 상태를 읽는다 (없거나 손상이면 None)."""
    p = _loop_path(feature)
    return _read_loop(p) if p.exists() else None


def _save(loop: dict) -> None:
    """루프 상태를 **원자적으로** 저장한다 (락으로 read-modify-write 보호).

    `write_text` 는 truncate 후 쓰므로 중단되면 **직전까지의 판정 이력이 사라진다**
    (실측: 쓰기 중단 → 파일이 `{"feature": "F100` 만 남음). 동시 `record` 두 건이
    서로를 덮어쓰는 것도 실측됐다 (20건 동시 → 11건만 기록).
    """
    _STATE.mkdir(parents=True, exist_ok=True)
    feature = loop.get("feature")
    if not isinstance(feature, str) or not feature.strip():
        raise ValueError("루프 상태에 feature 이름이 없습니다 — 저장 대상을 알 수 없습니다")
    target = _loop_path(feature)
    fd, tmp = tempfile.mkstemp(dir=str(_STATE), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(loop, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@contextlib.contextmanager
def _loop_lock(feature: str):
    """read-modify-write 를 직렬화한다 (stdlib `fcntl`, Linux 전제).

    reviewer·qa sub-agent 가 병렬로 돌 수 있고 `reviewer.md` 는 결정론 grader 를
    먼저 기록하라고 권한다 — 그 조합이 실제로 lost update 를 만들었다.
    """
    _STATE.mkdir(parents=True, exist_ok=True)
    lock_path = _STATE / f".{_safe_name(feature, 'feature id')}.lock"
    with open(lock_path, "w", encoding="utf-8") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except OSError:
            pass          # 락을 못 걸어도 진행한다 — 없는 것보다 낫고, 막지는 않는다
        yield


def cmd_start(args) -> int:
    """feature 의 검증 루프를 개시한다 (rubric 바인딩).

    이미 루프가 있으면 **거부**한다 (`--force` 로만 리셋). 예전엔 조용히 덮어써서
    에스컬레이션 직전의 revision 카운터를 0 으로 되돌릴 수 있었다 — 판정 위조 경로다.
    그리고 **에스컬레이션된 루프는 `--force` 로도** 리셋되지 않는다 (아래).
    """
    feature = _safe_name(args.feature, "feature id")
    # rubric 도 `_RUBRICS / f"{rubric}.md"` 로 **경로 성분**이 된다. 커밋 1731d3e 는
    # "rubric 이름도 같은 검증" 이라 적었지만 실제로는 feature 에만 걸려 있었다.
    rubric = _safe_name(args.rubric or "code-review", "rubric 이름")
    existing = _load(feature)
    # 라벨이 아니라 **예산 차원**을 읽는다 (ADR-024 결정 8). `_derive` 의 분류는
    # `failed` 를 `escalated` 보다 앞에 두므로(순서는 5차 SHOULD-1 로 표에 고정),
    # 예산이 소진돼도 마지막 judge 가 `fail` 이면 라벨은 `failed` 가 된다. 라벨을
    # 보던 게이트는 그 한 번의 `fail` 에 가려 통째로 열렸다 (6차 MUST-1 — 옆문 B).
    if existing is not None and existing["budget_exhausted"]:
        # 2차 리뷰가 "조용한 리셋" 을 막으면서 **명시적 리셋**은 열어 뒀고, 그 바람에
        # `start --force` 가 에스컬레이션 우회로가 됐다 (실측: revision ×3 → pass 는 exit 1,
        # 그러나 `start --force` → pass 는 exit 0 으로 `passed`). 이력을 지우면 예산도
        # 함께 지워지므로, `record` 쪽 게이트만 막는 것으로는 "architect 기록이 유일한
        # 해제 수단" 이 성립하지 않는다.
        print(f"[verify-loop] ❌ {feature} 는 에스컬레이션 상태다 "
              f"(revision {existing['revision_count']}/{existing['escalation_threshold']}) — "
              "`--force` 로도 리셋되지 않는다.", file=sys.stderr)
        print("   이력을 지워 에스컬레이션을 없애는 것은 재검토가 아니다. "
              "재검토를 **수행한** 역할이 기록한다:", file=sys.stderr)
        print(f"   verify_loop.py record {feature} --grader architect "
              f"--verdict pass --notes \"<무엇을 결정했는지>\"", file=sys.stderr)
        return 1
    if existing is not None and not getattr(args, "force", False):
        print(f"[verify-loop] ❌ {feature} 루프가 이미 있습니다 "
              f"(시도 {len(existing['attempts'])}회, revision {existing['revision_count']}).")
        print("  이력을 지우고 다시 시작하려면 `--force`. 이어서 기록하려면 `record` 를 쓰십시오.")
        return 1
    rubric_file = _RUBRICS / f"{rubric}.md"
    if not rubric_file.exists():
        avail = ", ".join(p.stem for p in _RUBRICS.glob("*.md")) or "(없음)"
        print(f"[verify-loop] ⚠️ rubric '{rubric}' 없음 — 사용 가능: {avail}")
        print(f"  계속 진행하나 rubric 없이 기록됩니다 (.claude/rubrics/{rubric}.md 권장).")
    with _loop_lock(feature):
        _start_locked(feature, rubric)
    print(f"[verify-loop] 개시: {feature} (rubric={rubric}, 에스컬레이션 임계 {_ESCALATION_THRESHOLD}회)")
    print(f"  다음: grader 가 채점 후 `record {feature} --grader <name> --verdict pass|revision|fail`")
    return 0


def cmd_record(args) -> int:
    """grader 의 판정을 루프에 기록하고 에스컬레이션을 판정한다."""
    feature = args.feature
    # 입력 검증을 **부작용 앞**에 둔다 — 예전에는 `--verdict bogus` 여도 자동 start 가
    # 먼저 돌아 빈 상태 파일이 생긴 뒤 exit 1 이었다.
    if args.verdict not in _VERDICTS:
        print(f"[verify-loop] ❌ verdict 오류: {args.verdict} (pass|revision|fail)")
        return 1
    for label, val in (("--must", args.must), ("--should", args.should)):
        if val is not None and val < 0:
            print(f"[verify-loop] ❌ {label} 는 0 이상이어야 합니다: {val}")
            return 1
    # 항목 상한도 **부작용 앞**에서 본다 — 자동 start 가 먼저 돌면 거부해 놓고 빈 상태
    # 파일만 남는다 (`--verdict bogus` 에서 실측된 그 경로).
    _, item_error = _collect_items(args)
    if item_error:
        print(f"[verify-loop] ❌ {item_error}")
        return 1
    if args.grader not in _DETERMINISTIC | _JUDGE | _ESCALATION_HANDLER:
        # 예전엔 경고만 하고 **judge 로 기록**했다. judge 의 pass 는 루프를 통과시키므로
        # `--grader Lint`(대소문자)·`lnt`(오타) 하나로 게이트를 건너뛸 수 있었다.
        # 등록부가 곧 계약이다 — 새 grader 가 필요하면 등록부에 추가한다.
        print(f"[verify-loop] ❌ 미등록 grader: {args.grader!r}")
        print(f"  결정론: {', '.join(sorted(_DETERMINISTIC))}")
        print(f"  judge:  {', '.join(sorted(_JUDGE))}")
        return 1
    # read-modify-write 를 **락 안**에서 한다. reviewer·qa sub-agent 가 병렬로 돌면
    # 서로의 기록을 덮어썼다 (실측: 동시 20건 → 3건만 남음).
    with _loop_lock(feature):
        return _record_locked(args, feature)


def _start_locked(feature: str, rubric: str) -> dict:
    """락을 쥔 상태에서 새 루프를 만든다 (자동 개시 경로가 공유한다)."""
    loop = {
        "feature": feature,
        "rubric": rubric,
        "attempts": [],
        "escalation_threshold": _ESCALATION_THRESHOLD,
        "started": _now(),
    }
    _apply_derived(loop)      # 빈 이력의 파생 = in-loop / revision 0 / 게이트 없음
    _save(loop)
    return loop


def _record_locked(args, feature: str) -> int:
    """락을 쥔 상태에서 판정 1건을 기록한다 (cmd_record 의 본체)."""
    loop = _load(feature)
    if loop is None:
        print(f"[verify-loop] ⚠️ {feature} 루프 없음 — 자동 개시합니다 (start 생략 허용).")
        # `cmd_start` 를 부르면 같은 락을 다시 잡는다 (flock 은 같은 프로세스에선
        # 재진입되지만 의존하지 않는다). 락 안에서 쓰는 경로를 따로 둔다.
        loop = _start_locked(feature, _safe_name(args.rubric or "code-review", "rubric 이름"))
    kind = _grader_kind(args.grader)
    # 에스컬레이션 게이트 — 예산이 소진된 동안 judge 의 `pass` 로는 루프를 닫지 못한다.
    # 파생만으로도 상태는 `escalated` 로 남지만, 기록을 받아 두면 이후 architect 재검토가
    # 예산을 갱신하는 순간 **judge 가 다시 보지 않은 pass** 가 루프를 통과시킨다. 그래서
    # 받지 않는다.
    #
    # `revision`·`fail` 과 결정론 grader 는 막지 않는다 — 전부 "아직 안 됐다" 는 증거이고,
    # 증거 기록을 막은 것이 바로 무인 드라이버를 세운 원인이었다 (ADR-024 실측 9).
    # 게이트 1 과 같은 이유로 예산 필드를 읽는다 — ADR-024 가 진단한 "독립인 사실을
    # 한 enum 에 접으면 둘이 어긋날 때 누가 이기나로만 표현된다" 가 게이트 자리에서
    # 재현된 것이었다 (6차 MUST-1 실측 — 옆문 A).
    if loop["budget_exhausted"] and args.grader in _JUDGE and args.verdict == "pass":
        print(f"[verify-loop] ❌ {feature} 는 에스컬레이션 상태다 "
              f"(revision {loop['revision_count']}/{loop['escalation_threshold']}).",
              file=sys.stderr)
        print("   Planner+Architect 재검토 없이 닫지 않는다. 재검토를 마쳤으면 "
              "재검토를 **수행한** 역할이 기록한다:", file=sys.stderr)
        print(f"   verify_loop.py record {feature} --grader architect "
              f"--verdict pass --notes \"<무엇을 결정했는지>\"", file=sys.stderr)
        print("   (판정을 낸 당사자가 자기 에스컬레이션을 승인할 수는 없다 — ADR-024 결정 3)",
              file=sys.stderr)
        return 1
    # 게이트 3 — judge 의 `pass` 로 루프를 닫으려면 **필수 결정론 게이트가 기록돼** 있어야
    # 한다. `_derive` 는 미기록 게이트를 `gates` 에 담지 않으므로, 막지 않으면 "안 돌렸다"
    # 가 `broken` 이 비는 것으로 나타나 **통과로 읽힌다** (F042 AC7 실측: passed 10 중 8이
    # 결정론 기록 0건). `revision`·`fail` 과 결정론 grader 는 막지 않는다 — 게이트 2 와
    # 같은 이유로, 증거 기록을 막은 것이 무인 드라이버를 세운 원인이었다.
    if args.grader in _JUDGE and args.verdict == "pass":
        recorded = {a.get("grader") for a in loop["attempts"]}
        missing = sorted(_REQUIRED_GATES - recorded)
        if missing:
            print(f"[verify-loop] ❌ {feature} 는 필수 결정론 게이트가 기록되지 않았다: "
                  f"{', '.join(missing)}", file=sys.stderr)
            print("   judge 의 pass 는 루프를 닫는다. 안 돌린 게이트는 '통과' 가 아니라 "
                  "'모름' 이고, 기록이 없으면 파생이 그 둘을 구별하지 못한다.", file=sys.stderr)
            print("   돌리고 결과를 기록한다 (실패해도 기록한다 — 그것도 증거다):",
                  file=sys.stderr)
            for gate, how in (("test", "python3 -m unittest discover -s tests"),
                              ("lint", "python3 .claude/bin/lint.py check --strict"),
                              ("mutation", "python3 tests/mutation_guard.py --base <리뷰 base>")):
                if gate in missing:
                    print(f"     {how}", file=sys.stderr)
                    print(f"     verify_loop.py record {feature} --grader {gate} "
                          f"--verdict pass|revision --notes \"<무엇을 돌렸는지>\"",
                          file=sys.stderr)
            return 1
    attempt = {
        "n": len(loop["attempts"]) + 1,
        "grader": args.grader,
        "kind": kind,
        "verdict": args.verdict,
        "ts": _now(),
    }
    if args.must is not None:
        attempt["must"] = args.must
    if args.should is not None:
        attempt["should"] = args.should
    if args.notes:
        # 제어문자를 지우고 길이를 자른다 — `status` 출력이 터미널에 그대로 렌더돼
        # ANSI escape 주입이 가능했고, 100KB notes 가 그대로 저장됐다.
        # 개행·탭도 공백으로 — notes 는 한 줄 요약이고, `status` 출력이 여러 줄로
        # 번지면 다른 판정 항목과 구분이 안 된다.
        #
        # **절단은 여기까지다** (F034). 항목 본문(`items`)은 자르지 않는다 — 한 줄 요약의
        # 예산에 판정 근거를 밀어 넣은 것이 애초에 근거가 사라진 경위다.
        clean = re.sub(r"[\x00-\x1f\x7f]", " ", args.notes)
        attempt["notes"] = clean[:2000] + ("…(절단)" if len(clean) > 2000 else "")
    items, _ = _collect_items(args)     # 상한 위반은 `cmd_record` 가 이미 거부했다
    if items:
        attempt["items"] = items
    loop["attempts"].append(attempt)
    # 전이 분기는 없다 — 기록은 append, 결론은 이력 전체에서 다시 센다 (ADR-024 결정 1).
    _apply_derived(loop)
    _save(loop)

    grade_note = ""
    if args.must is not None:
        grade_note = f" (MUST {args.must}" + (f", SHOULD {args.should}" if args.should is not None else "") + ")"
    icon = {"pass": "✅", "revision": "🔄", "fail": "❌"}[args.verdict]
    print(f"[verify-loop] {icon} {feature} #{attempt['n']} — {args.grader}({kind}) → {args.verdict}{grade_note}")
    # 운영자에게 **무엇을 하라고 지시하는 출력은 판정 사이트**다 (ADR-024 결정 8).
    # 라벨을 보던 때는 예산이 소진된 `failed` 루프에 "재작업 필요" 라고 안내했는데,
    # 그 재작업의 종착점인 judge `pass` 는 위 게이트가 거부한다 — 도구가 안내한 길을
    # 도구가 막았다 (6차 SHOULD-3 실측).
    if loop["budget_exhausted"]:
        since = loop.get("escalated_at", "?")
        if loop["status"] == "failed":
            print("  REJECTED — 그리고 예산도 소진됐다. 재작업만으로는 닫히지 않는다.")
        print(f"  🚨 ESCALATION — NEEDS REVISION {loop['revision_count']}회 도달 "
              f"(임계 {loop['escalation_threshold']}, {since} 부터).")
        print("     Planner+Architect 재검토 필요 · Feature 분해 검토 · /project:learn add (pitfall).")
        print(f"     재검토를 **수행한** 역할이 기록해야 풀린다: "
              f"record {feature} --grader architect --verdict pass --notes \"<결정 내용>\"")
    elif loop["status"] == "passed":
        print(f"  통과 — 총 {attempt['n']}회 시도, revision {loop['revision_count']}회.")
    elif loop["status"] == "failed":
        print("  REJECTED — 재작업 필요.")
    else:
        broken = loop.get("gates_broken") or []
        gate_note = f" · 미통과 게이트 {', '.join(broken)}" if broken else ""
        print(f"  진행중 — revision {loop['revision_count']}/{loop['escalation_threshold']}{gate_note}.")
    return 0


def _print_loop(loop: dict) -> None:
    """루프 상태를 사람이 읽게 출력한다 (요약 필드는 전부 이력에서 파생된 값)."""
    st = loop["status"]
    badge = {"passed": "✅ PASSED", "failed": "❌ FAILED",
             "escalated": "🚨 ESCALATED", "in-loop": "🔄 IN-LOOP"}.get(st, st)
    # 예산은 "마지막 architect 재검토 이후" 다 — ack 가 있었으면 그 사실을 함께 보여야
    # `attempts` 의 revision 개수와 이 숫자가 달라 보이는 것이 오해가 되지 않는다.
    acks = sum(1 for a in loop["attempts"] if a.get("grader") in _ESCALATION_HANDLER)
    since = f" (architect 재검토 {acks}회 이후)" if acks else ""
    print(f"  {loop['feature']}  [{badge}]  rubric={loop['rubric']}  "
          f"revision {loop['revision_count']}/{loop['escalation_threshold']}{since}")
    gates = loop.get("gates_passed")
    if gates:
        print(f"    통과한 결정론 게이트: {', '.join(gates)}")
    broken = loop.get("gates_broken")
    if broken:
        print(f"    ❌ 미통과 결정론 게이트: {', '.join(broken)} — 통과 전에는 passed 불가")
    for a in loop["attempts"]:
        extra = ""
        if "must" in a:
            extra = f" (MUST {a['must']}, SHOULD {a.get('should','?')})"
        if a.get("notes"):
            extra += f" — {a['notes']}"
        print(f"    #{a.get('n','?')} {a.get('grader','?')}({a.get('kind','?')}) "
              f"→ {a.get('verdict','?')}{extra}")
        _print_items(a)


def _print_items(attempt: dict) -> None:
    """한 라운드의 판정 항목 본문을 그 라운드 아래에 들여써서 출력한다 (F034).

    건수(`MUST 3, SHOULD 6`)는 위 줄에 이미 있다. 여기 있는 것은 **무엇이었는가** 이고,
    에스컬레이션을 재검토하는 Planner·Architect 가 읽을 유일한 기록이다.

    이어지는 줄까지 들여쓰므로 여러 줄 항목이 다음 라운드와 섞이지 않는다 — `notes` 가
    개행을 공백으로 바꾸던 이유를 들여쓰기로 해결한다(자르지 않고).
    """
    for i, item in enumerate(attempt.get("items") or [], start=1):
        lines = item.splitlines() or [""]
        print(f"       {i}. {lines[0]}")
        for cont in lines[1:]:
            print(f"          {cont}")
    lost = attempt.get("items_unreadable")
    if isinstance(lost, int) and not isinstance(lost, bool) and lost > 0:
        # 조용한 0건으로 읽지 않는다 — '항목이 원래 없음' 과 '보존이 깨짐' 은 다른 사실이다.
        print(f"       ⚠️ 읽을 수 없는 항목 {lost}건 — 항목이 없는 것이 아니라 "
              "보존이 깨진 것이다 (재검토 근거가 비어 있다)")


def cmd_status(args) -> int:
    """특정 feature 의 루프 상태를 표시한다."""
    loop = _load(args.feature)
    if loop is None:
        print(f"[verify-loop] {args.feature} 루프 없음")
        return 0
    print(f"[verify-loop] 상태 — {args.feature}")
    _print_loop(loop)
    return 0


def cmd_list(args) -> int:
    """모든 진행중/완료 루프를 나열한다."""
    if not _STATE.exists() or not any(_STATE.glob("*.json")):
        print("[verify-loop] 루프 없음 — `start <feature>` 로 개시")
        return 0
    # `_read_loop` 를 쓴다 — 손상 파일 1건에 목록 전체가 죽으면 정상 루프까지 못 본다.
    # 방어가 두 주소에 흩어지면 하나만 고치게 된다 (이 리포가 일곱 번 겪은 일).
    loops = [lp for lp in (_read_loop(p) for p in sorted(_STATE.glob("*.json"))) if lp]
    print(f"[verify-loop] 루프 {len(loops)}개")
    for loop in loops:
        _print_loop(loop)
    return 0


def cmd_rubric(args) -> int:
    """rubric 을 표시하거나 목록을 나열한다."""
    if args.name:
        rf = _RUBRICS / f"{_safe_name(args.name, 'rubric 이름')}.md"
        if not rf.exists():
            print(f"[verify-loop] rubric '{args.name}' 없음")
            return 1
        print(rf.read_text(encoding="utf-8"))
        return 0
    rubrics = sorted(p.stem for p in _RUBRICS.glob("*.md")) if _RUBRICS.exists() else []
    print(f"[verify-loop] rubric 목록: {', '.join(rubrics) or '(없음)'}")
    return 0


def cmd_self(args) -> int:
    """환경·상태 점검."""
    print("[verify-loop] ── self check ──")
    print(f"  Python: {sys.version.split()[0]} (stdlib only)")
    print(f"  프로젝트 루트: {_ROOT}")
    rubrics = sorted(p.stem for p in _RUBRICS.glob("*.md")) if _RUBRICS.exists() else []
    print(f"  rubrics: {', '.join(rubrics) or '(없음 — .claude/rubrics/ 생성 권장)'}")
    n = len(list(_STATE.glob("*.json"))) if _STATE.exists() else 0
    print(f"  진행/완료 루프: {n}개")
    print(f"  grader 종류: 결정론={sorted(_DETERMINISTIC)} / judge={sorted(_JUDGE)}"
          f" / 에스컬레이션 처리자={sorted(_ESCALATION_HANDLER)}")
    print(f"  에스컬레이션 임계: judge revision {_ESCALATION_THRESHOLD}회 "
          f"(결정론 grader 의 revision 은 예산을 쓰지 않는다)")
    print("  상태 모델: 파생 — status/revision_count/gates_* 는 attempts 의 순수 함수 (ADR-024)")
    print(f"  판정 근거 보존: --item 은 절단하지 않는다 (라운드당 총 {_ITEMS_BUDGET}자 상한, "
          "넘으면 부작용 없이 거부) · --notes 는 한 줄 요약(2000자 절단)")
    return 0


def main() -> None:
    """CLI 진입점."""
    parser = argparse.ArgumentParser(description="Loop 2 검증 루프 정형화 (claude.loope 전용)")
    sub = parser.add_subparsers(dest="command")

    p_start = sub.add_parser("start", help="검증 루프 개시")
    p_start.add_argument("feature", help="Feature ID (예: F001)")
    p_start.add_argument("--rubric", help="rubric 이름 (기본 code-review)")
    p_start.add_argument("--force", action="store_true",
                         help="기존 루프가 있어도 이력을 지우고 새로 개시")

    p_rec = sub.add_parser("record", help="grader 판정 기록")
    p_rec.add_argument("feature", help="Feature ID")
    p_rec.add_argument("--grader", required=True, help="grader 이름 (lint|design-review|qa-browser|reviewer|qa …)")
    p_rec.add_argument("--verdict", required=True, help="pass|revision|fail")
    p_rec.add_argument("--must", type=int, help="MUST 미해결 건수 (judge grader)")
    p_rec.add_argument("--should", type=int, help="SHOULD 건수 (judge grader)")
    p_rec.add_argument("--notes", help="판정 메모 (**한 줄 요약** — 개행은 공백이 되고 2000자에서 절단)")
    p_rec.add_argument("--item", action="append", metavar="TEXT",
                       help="판정 항목 본문 1건 (반복 가능). MUST/SHOULD/CONSIDER 각 항목을 "
                            "따로 넘긴다. **절단되지 않고** 개행도 보존된다 — `status` 가 "
                            "라운드별로 다시 보여준다 (F034)")
    p_rec.add_argument("--rubric", help="루프 미개시 시 자동 개시할 rubric")
    # `--ack-escalation` 은 삭제했다 (ADR-024 결정 3). 플래그는 **자기 주장**이라
    # 판정을 낸 reviewer 가 임의 문자열 한 줄로 자기 에스컬레이션을 닫을 수 있었다.
    # 유일한 ack 는 `--grader architect` 기록이고, 그것은 주장이 아니라 **이력**이다.

    p_st = sub.add_parser("status", help="특정 feature 루프 상태")
    p_st.add_argument("feature", help="Feature ID")

    sub.add_parser("list", help="모든 루프 나열")

    p_ru = sub.add_parser("rubric", help="rubric 표시/목록")
    p_ru.add_argument("name", nargs="?", help="rubric 이름 (생략 시 목록)")

    sub.add_parser("self", help="환경 점검")

    args = parser.parse_args()
    handlers = {
        "start": cmd_start, "record": cmd_record, "status": cmd_status,
        "list": cmd_list, "rubric": cmd_rubric, "self": cmd_self,
    }
    if args.command is None:
        parser.print_help()
        sys.exit(0)
    sys.exit(handlers[args.command](args))


if __name__ == "__main__":
    main()
