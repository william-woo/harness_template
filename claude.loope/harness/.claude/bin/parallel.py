#!/usr/bin/env python3
"""
parallel.py — 독립 feature 의 병렬 실행 계획과 집행 (F046 / ADR-027).

하네스는 오랫동안 "한 번에 하나" 였다. 그 규율은 **한 에이전트**에게는 여전히
옳지만, 서로 의존하지 않고 서로 다른 파일을 건드리는 feature 를 직렬로 미는 것은
그냥 느린 것이다. 이 도구는 "동시에 돌려도 되는 집합" 을 **도출**한다.

핵심은 두 가지다:

1. **의존성은 이미 데이터에 있다** — `dependencies` 가 전부 `passes: true` 면 돌 수 있다.
2. **충돌은 데이터에 없었다** — 두 feature 가 같은 파일을 건드리는지 아무도 적지 않았다.
   그래서 `scope` 를 둔다. 없으면 **병렬 후보에서 뺀다**(fail-closed).

왜 fail-closed 인가: 선언이 없는 것을 '충돌 없음' 으로 읽으면 선언을 안 하는 쪽이
늘 빠르다. 그러면 아무도 안 적고, 전부 병렬로 돌다가 서로의 편집을 덮는다.
"없으면 못 돈다" 가 유일하게 안전한 기본값이다.

그리고 **선언은 사람이 한다** — 사람이 적은 것은 반드시 실제와 갈린다. 그래서
`verify` 가 구현 뒤 실제 변경 파일을 선언과 대조한다. 선언(scope) + 집행(verify) 는
Atlassian 허용 목록(allowlist) + 훅과 같은 구조다.

서브커맨드:
  plan              돌릴 수 있는 wave 를 도출해 출력한다 (제외된 것은 **이유와 함께**)
  verify <ID…>      실제 변경 파일이 선언한 scope 안에 머물렀는지 본다
  self              자기 점검 — 스키마·경계·종료 코드 계약

종료 코드 (세 갈래 — 0 이 아닌 것을 전부 '없음' 으로 읽으면 고장이 건너뜀이 된다):
  plan    0 = 병렬 이득이 있는 wave(2건 이상), 2 = 병렬할 것이 없다(정상), 1 = 오류
  verify  0 = 선언 안에 머물렀다,            2 = 판정 불가(선언 없음·형식 오류·git 조회 실패),
                                            1 = 벗어났다

**인자가 틀린 것은 1 이다** (argparse 기본값 2 를 덮는다). `CLAUDE.md` 의 세션
체크리스트가 "exit 2 면 병렬할 것이 없다는 뜻이고 정상" 이라고 읽도록 지시하므로,
기본값을 두면 **오타와 잘못된 플래그가 '정상' 으로 읽힌다**.

닫지 못한 한 구멍: 이 **파일 자체가 없으면** 인터프리터가 2 로 끝난다 — 도구 안에서
고칠 수 없다. 호출부가 `plan` 의 2 를 '정상' 으로 읽기 전에 파일 실재를 봐야 한다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_FEATURE_LIST = _ROOT / "feature_list.json"

#: 병렬 후보가 되려면 이 상태여야 한다. `in-progress` 를 넣는 이유는 중단된 작업의
#: 재개도 병렬의 대상이기 때문이다 — 이미 누가 잡고 있다는 뜻이 아니다.
_RUNNABLE_STATUS = ("todo", "in-progress")

#: **공유 원장** — 모든 feature 가 건드리지만 **직렬로만** 쓰이는 것들.
#:
#: feature 마다 status 가 바뀌고 QA 가 `passes` 를 쓰므로, 이것을 scope 에 적으면
#: **모든 feature 가 서로 충돌하고 병렬이 영영 0 건이 된다** (2026-12-17 자기 적용에서
#: 드러났다). 그렇다고 그냥 두면 `verify` 가 매번 이탈로 보고한다.
#:
#: 답은 "scope 의 대상이 아니다" 다 — 이 파일들은 sub-agent 가 아니라 **supervisor 와
#: QA 가 직렬로** 쓴다 (ADR-027 결정 7). 쓰기가 직렬이면 충돌 판정의 대상이 아니다.
_LEDGER = (
    "feature_list.json",        # status·passes — QA 단독 권한, 직렬
    "claude-progress.txt",      # 세션 인계 로그 — supervisor 가 쓴다
    ".claude/state",            # 하네스 런타임 상태 (analytics·checkpoints…)
)


#: scope 문법이 금지하는 glob 메타문자. scope 는 **경로 접두사**이지 패턴이 아니다.
_SCOPE_META = "*?[]"

#: scope 에 올 수 없는 경로 세그먼트. 전부 "정규형이 아니다" 의 인스턴스다.
_BAD_SEGMENTS = ("", ".", "..")


class FeatureListError(Exception):
    """feature_list.json 을 읽거나 해석할 수 없다 — '병렬할 것이 없다' 와 다르다."""


class GitError(Exception):
    """
    git 조회가 실패했다 — **'변경 0 건' 과 다르다.**

    범위를 구하지 못한 것을 0 으로 읽으면 `verify` 는 어디서 돌려도 초록이다.
    이 리포가 반복해서 겪은 모양이라(모름을 0 으로 읽는 게이트) 예외로 올린다.
    """


def load_features(path: Path | None = None) -> list:
    """
    feature_list.json 을 읽어 feature 목록을 돌려준다.

    Args:
        path: 읽을 경로. 생략하면 리포 루트의 feature_list.json.

    Returns:
        list[dict]: feature 목록.

    Raises:
        FeatureListError: 파일이 없거나 JSON 이 아니거나 목록이 아니거나,
            항목 중에 객체가 아닌 것이 있는 경우. 스키마가 틀렸을 때 raw traceback
            대신 **무엇이 틀렸는지**를 말하기 위해 여기서 막는다.
    """
    target = path or _FEATURE_LIST
    if not target.exists():
        raise FeatureListError(f"feature_list.json 이 없다: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FeatureListError(f"feature_list.json 을 해석할 수 없다: {exc}") from exc
    if not isinstance(data, list):
        raise FeatureListError("feature_list.json 의 최상위는 목록이어야 한다")
    bad = [i for i, item in enumerate(data) if not isinstance(item, dict)]
    if bad:
        raise FeatureListError(
            f"feature 항목이 객체가 아니다 — 인덱스 {', '.join(str(i) for i in bad)}")
    return data


def normalize_scope(entry: str) -> str:
    """
    scope 한 줄을 비교 가능한 형태로 다듬는다.

    scope 는 **경로 접두사**다 — glob 이 아니다. glob 끼리 겹치는지 판정하는 것은
    일반적으로 어렵고, 어려운 판정은 틀린 답을 조용히 낸다. 접두사는 결정 가능하고,
    실제로 필요한 경우(`src/auth/`, `.claude/bin/parallel.py`)를 전부 덮는다.

    Args:
        entry: 선언된 경로. 앞의 `./` 와 양끝 공백을 떼고, 뒤의 `/` 를 없앤다.

    Returns:
        str: 다듬은 경로.

    Note:
        `lstrip("./")` 를 쓰면 안 된다 — **문자 집합**을 떼므로 `.claude/bin/x.py` 가
        `claude/bin/x.py` 가 된다. 이 하네스의 경로는 대부분 점으로 시작하므로 거의
        모든 선언이 조용히 망가졌다 (2026-12-17 자기 적용에서 드러났다: 선언한 파일이
        '선언 밖' 으로 보고됐다). 접두사는 접두사로 뗀다.
    """
    cleaned = entry.strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/")


def scope_syntax_error(entry) -> str | None:
    """
    scope 한 줄이 허용 문법에 맞는지 판정한다 — **허용 문법의 단일 정의**다.

    scope 는 **리포 루트 기준 상대 경로의 정규형**이다. 그 밖의 표기는 받지 않는다.
    받으면 "아무 파일과도 매칭되지 않는 접두사" 가 되어 **겹치지 않는다고 읽히고**,
    그 방향이 과대 병렬이다 — 두 에이전트가 같은 파일을 쓰고 한쪽이 조용히 사라진다.
    `.` 하나가 그중 가장 위험한데, `planner.md` 가 "넓게 적어라" 고 지시하므로
    **지시를 따른 자연스러운 선언**이기 때문이다.

    왜 정규화를 넓히지 않고 **문법을 닫는가**: 인스턴스를 하나씩 정규화하면 다음
    표기가 또 뚫린다 (`.` 다음은 `./`, 그다음은 `a/./b`, `a/../a/b`, `a//b`…).
    문법을 닫으면 **열거가 끝난다** — 모르는 표기는 전부 거부 쪽으로 떨어진다.
    거부는 `scope 미선언` 과 같은 fail-closed 방향(직렬로 돈다)이고, 사유만 다르다.

    Args:
        entry: 선언된 scope 한 줄. 문자열이 아닐 수도 있다 (스키마는 사람이 적는다).

    Returns:
        str | None: 문법에 맞으면 None, 아니면 거부 사유.
    """
    if not isinstance(entry, str):
        return f"문자열이 아니다: {entry!r}"
    cleaned = normalize_scope(entry)
    if not cleaned:
        return f"빈 경로: {entry!r}"
    if cleaned.startswith("/") or cleaned.startswith("~"):
        return f"리포 루트 기준 상대 경로가 아니다: {entry!r}"
    if "\\" in cleaned:
        return f"경로 구분자는 '/' 다: {entry!r}"
    meta = [c for c in _SCOPE_META if c in cleaned]
    if meta:
        return f"glob 이 아니라 경로 접두사다 ({''.join(meta)} 는 못 쓴다): {entry!r}"
    bad = [seg for seg in cleaned.split("/") if seg in _BAD_SEGMENTS]
    if bad:
        return (f"정규형이 아니다 — 빈·'.'·'..' 세그먼트는 못 쓴다 "
                f"({', '.join(repr(s) for s in bad)}): {entry!r}")
    return None


def path_under(path: str, prefix: str) -> bool:
    """
    `path` 가 `prefix` 와 같거나 그 **아래**인가 — 접두사 술어의 **유일한 정의**다.

    경계는 `/` 로 끊는다. 문자열 접두사만 보면 `src/auth` 가 `src/authz` 를 덮는다고
    답하고, 그 답을 믿으면 영영 직렬로 돈다. 반대로 경계를 풀면 과대 병렬로 넘어간다.

    충돌 판정(`scopes_conflict`)·원장 판정·이탈 판정(`verify_scope`)이 **전부 이 함수
    하나**를 쓴다. 전 판에서는 같은 술어가 세 곳에 따로 적혀 있었고, 같은 사실의 사본이
    둘 이상이면 반드시 갈린다.

    Args:
        path: 판정 대상 경로.
        prefix: 기준이 되는 경로 접두사.

    Returns:
        bool: path 가 prefix 안이면 True.
    """
    return path == prefix or path.startswith(prefix + "/")


def scopes_conflict(a: str, b: str) -> bool:
    """
    두 경로 접두사가 겹치는지 판정한다 — `path_under` 의 **대칭 꼴**이다.

    같거나, 한쪽이 다른 쪽의 디렉토리 조상이면 겹친다.

    Args:
        a: 경로 접두사 하나.
        b: 다른 경로 접두사.

    Returns:
        bool: 겹치면 True.
    """
    return path_under(a, b) or path_under(b, a)


def scope_of(feat: dict) -> dict:
    """
    feature 의 scope 선언을 **판정해서** 돌려준다 — 유효한 것과 거부 사유를 함께.

    문법 오류를 조용히 버리면 선언이 **좁아지고**, 좁아진 선언은 과대 병렬이다.
    그래서 버리는 대신 사유를 들고 올라가고, `plan`·`verify` 가 그 feature 를 멈춘다.

    Args:
        feat: feature 한 건.

    Returns:
        dict: {"scope": [유효한 접두사…], "errors": [거부 사유…]}
    """
    raw = feat.get("scope")
    if raw is None:
        return {"scope": [], "errors": []}
    if not isinstance(raw, list):
        return {"scope": [], "errors": [f"scope 는 목록이어야 한다: {raw!r}"]}

    scope, errors = [], []
    for entry in raw:
        err = scope_syntax_error(entry)
        if err:
            errors.append(err)
        else:
            scope.append(normalize_scope(entry))
    return {"scope": scope, "errors": errors}


def feature_scope(feat: dict) -> list:
    """
    feature 의 **유효한** scope 접두사 목록.

    Args:
        feat: feature 한 건.

    Returns:
        list[str]: 다듬은 경로 접두사 목록. 선언이 없으면 빈 목록.

    Note:
        문법 오류 항목은 여기서 빠진다. 오류를 **보려면** `scope_of` 를 쓴다 —
        호출부가 오류를 먼저 보지 않으면 좁아진 선언을 그대로 믿게 된다.
    """
    return scope_of(feat)["scope"]


def _dependencies(feat: dict) -> list:
    """
    feature 의 선행 목록. 목록이 아니면 **문맥과 함께** 멈춘다.

    Args:
        feat: feature 한 건.

    Returns:
        list: 선행 feature ID 목록.

    Raises:
        FeatureListError: dependencies 가 목록이 아닌 경우 (raw TypeError 대신).
    """
    deps = feat.get("dependencies", [])
    if not isinstance(deps, list):
        raise FeatureListError(
            f"{feat.get('id', 'UNKNOWN')} 의 dependencies 가 목록이 아니다: {deps!r}")
    return deps


def plan_wave(features: list, limit: int | None = None) -> dict:
    """
    동시에 돌릴 수 있는 feature 집합(wave)과, 제외된 것들의 **이유**를 도출한다.

    조건을 전부 만족해야 wave 에 들어간다:
      1. status 가 todo 또는 in-progress 이고 passes 가 false
      2. dependencies 가 전부 passes=true
      3. scope 가 **허용 문법으로** 선언돼 있다 (없거나 틀리면 제외 — fail-closed)
      4. 이미 wave 에 든 feature 와 scope 가 겹치지 않는다

    우선순위(critical→low)와 ID 순으로 훑으므로, 겹칠 때는 **더 급한 쪽이 남는다**.

    Args:
        features: feature 목록.
        limit: wave 의 최대 크기. None 이면 제한 없음.

    Returns:
        dict: {"wave": [feature…], "excluded": [(id, 이유)…]}
    """
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    done = {f.get("id") for f in features if f.get("passes") is True}

    candidates = sorted(
        (f for f in features
         if f.get("status") in _RUNNABLE_STATUS and f.get("passes") is not True),
        key=lambda f: (order.get(f.get("priority"), 9), str(f.get("id"))),
    )

    wave: list = []
    taken: list = []        # wave 가 이미 가져간 경로 접두사
    excluded: list = []

    for feat in candidates:
        fid = feat.get("id", "UNKNOWN")

        missing = [d for d in _dependencies(feat) if d not in done]
        if missing:
            excluded.append((fid, f"선행 미완료: {', '.join(missing)}"))
            continue

        declared = scope_of(feat)
        # 형식 오류는 **미선언과 사유를 구별해서** 뺀다. 방향은 같은 fail-closed 지만,
        # "안 적었다" 와 "적었는데 못 읽는다" 는 사람이 할 일이 다르다.
        if declared["errors"]:
            excluded.append((fid, "scope 형식 오류 — " + " / ".join(declared["errors"])))
            continue

        scope = declared["scope"]
        if not scope:
            excluded.append((fid, "scope 미선언 — 병렬 후보에서 제외 (직렬로 돌린다)"))
            continue

        # 공유 원장을 선언한 것은 **실수**다. 조용히 빼면 선언과 집행이 갈리므로
        # 빼지 않고 **멈춘다** — 그대로 두면 모든 feature 가 서로 충돌한다.
        ledger = [s for s in scope if any(scopes_conflict(s, p) for p in _LEDGER)]
        if ledger:
            excluded.append((fid, f"scope 에 공유 원장이 있다: {', '.join(ledger)} — "
                                  "원장은 supervisor·QA 가 직렬로 쓴다. 선언에서 뺀다"))
            continue

        clash = [(s, t) for s in scope for t in taken if scopes_conflict(s, t)]
        if clash:
            s, t = clash[0]
            excluded.append((fid, f"scope 충돌: {s} ↔ 이미 잡힌 {t}"))
            continue

        if limit is not None and len(wave) >= limit:
            excluded.append((fid, f"--max {limit} 초과 — 다음 wave"))
            continue

        wave.append(feat)
        taken.extend(scope)

    return {"wave": wave, "excluded": excluded}


def changed_files(root: Path | None = None) -> list:
    """
    작업 트리에서 실제로 바뀐 파일을 모은다 — 추적 중인 변경 + 추적 안 되는 신규.

    신규 파일을 빼면 안 된다. feature 구현에서 가장 흔한 변경이 **새 파일**이고,
    그것을 못 보는 검증은 가장 흔한 이탈을 놓친다.

    Args:
        root: git 리포 루트. 생략하면 이 파일 기준.

    Returns:
        list[str]: 리포 루트 기준 상대 경로 목록 (정렬·중복 제거).

    Raises:
        GitError: 두 조회 중 **하나라도** 실패한 경우. 실패를 '변경 0 건' 으로 읽으면
            git 이 아닌 곳에서도, 커밋이 없는 리포에서도 `verify` 가 초록이 된다 —
            범위를 **구하지 못한 것**을 **없는 것**으로 읽는 고전적인 고장이다.
            한쪽만 실패해도 멈추는 이유: 반쪽 목록으로 판정하면 나머지 반쪽의
            이탈이 통째로 안 보인다.
    """
    cwd = str(root or _ROOT)
    found = set()
    for args in (["git", "diff", "--name-only", "HEAD"],
                 ["git", "ls-files", "--others", "--exclude-standard"]):
        res = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
        if res.returncode != 0:
            # git 은 실패하면 usage 를 통째로 뱉는다. 첫 줄에 이유가 있고, 나머지를
            # 그대로 올리면 `self` 의 점검 목록이 화면 밖으로 밀려 안 읽힌다.
            detail = next((l for l in res.stderr.splitlines() if l.strip()), "(출력 없음)")
            raise GitError(
                f"`{' '.join(args)}` 가 {cwd} 에서 실패했다 "
                f"(exit {res.returncode}): {detail.strip()[:200]}")
        found.update(line for line in res.stdout.splitlines() if line.strip())
    return sorted(found)


def verify_scope(features: list, ids: list, changed: list) -> dict:
    """
    실제 변경 파일이 선언한 scope 의 합집합 안에 머물렀는지 본다.

    **합집합으로 보는 이유와 그 한계**: wave 가 끝난 트리에는 여러 feature 의 변경이
    섞여 있다. 어느 파일이 어느 feature 의 것인지는 선언 없이 가를 수 없고, 선언으로
    가르면 검증이 선언을 검증하는 순환이 된다. 그래서 여기서 잡는 것은 "**아무도
    선언하지 않은 곳**을 건드렸다" 이고, "A 가 B 의 구역을 건드렸다" 는 못 잡는다.
    그 한계는 ADR-027 에 적혀 있다.

    Args:
        features: feature 목록.
        ids: 이번 wave 의 feature ID 목록.
        changed: 실제 변경 파일 (리포 루트 기준 상대 경로).

    Returns:
        dict: {"scope": [...], "escaped": [...], "unknown_ids": [...],
               "no_scope": [...], "bad_scope": [(id, [사유…])…]}

    Note:
        `bad_scope` 가 비지 않았으면 **판정하지 않는다** — 호출부가 먼저 본다.
        `plan` 과 같은 문법을 쓴다: 한쪽만 닫으면 `plan` 이 뺀 선언을 `verify` 가
        믿고 통과시킨다.
    """
    by_id = {f.get("id"): f for f in features}
    unknown = [i for i in ids if i not in by_id]

    declared = {i: scope_of(by_id[i]) for i in ids if i in by_id}
    bad_scope = [(i, d["errors"]) for i, d in declared.items() if d["errors"]]
    no_scope = [i for i, d in declared.items() if not d["errors"] and not d["scope"]]

    allowed: list = []
    for d in declared.values():
        allowed.extend(d["scope"])

    def covered(path: str, prefixes) -> bool:
        return any(path_under(path, p) for p in prefixes)

    escaped = [
        path for path in changed
        if not covered(path, allowed) and not covered(path, _LEDGER)
    ]
    return {"scope": sorted(set(allowed)), "escaped": escaped,
            "unknown_ids": unknown, "no_scope": no_scope, "bad_scope": bad_scope}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cmd_plan(args: argparse.Namespace) -> int:
    """`plan` 서브커맨드 — wave 와 제외 사유를 출력한다."""
    features = load_features()
    result = plan_wave(features, limit=args.max)
    wave, excluded = result["wave"], result["excluded"]

    if args.json:
        print(json.dumps(
            {"wave": [{"id": f.get("id"), "title": f.get("title"),
                       "scope": feature_scope(f)} for f in wave],
             "excluded": [{"id": i, "reason": r} for i, r in excluded]},
            ensure_ascii=False, indent=2))
    else:
        print(f"병렬 wave — {len(wave)} 건")
        for f in wave:
            print(f"  {f.get('id')}  [{f.get('priority', '?')}]  {f.get('title', '')}")
            for s in feature_scope(f):
                print(f"        scope: {s}")
        if excluded:
            print(f"\n제외 — {len(excluded)} 건 (이유를 적는다. 안 적으면 "
                  "'왜 안 걸렸지' 를 사람이 매번 추측한다)")
            for fid, reason in excluded:
                print(f"  {fid}: {reason}")

    # 1건짜리 wave 는 직렬과 같다 — '병렬할 것이 없다' 로 읽는 편이 정직하다.
    return 0 if len(wave) >= 2 else 2


def _cmd_verify(args: argparse.Namespace) -> int:
    """`verify` 서브커맨드 — 실제 변경이 선언 안에 머물렀는지 판정한다."""
    features = load_features()
    try:
        changed = changed_files()
    except GitError as exc:
        # 구하지 못한 범위를 '0 건' 으로 읽으면 여기는 어디서 돌려도 초록이다.
        print(f"· 판정 불가 — 변경 파일을 구하지 못했다: {exc}", file=sys.stderr)
        return 2
    result = verify_scope(features, args.ids, changed)

    if result["unknown_ids"]:
        print(f"✗ 모르는 feature ID: {', '.join(result['unknown_ids'])}", file=sys.stderr)
        return 1
    if result["bad_scope"]:
        for fid, errors in result["bad_scope"]:
            print(f"· {fid} 의 scope 형식 오류 — " + " / ".join(errors), file=sys.stderr)
        print("  선언을 읽을 수 없으면 판정할 기준이 없다. scope 를 고치고 다시 돌린다.",
              file=sys.stderr)
        return 2
    if result["no_scope"]:
        print(f"· scope 미선언: {', '.join(result['no_scope'])} — 판정할 기준이 없다",
              file=sys.stderr)
        return 2

    print(f"선언된 scope ({len(result['scope'])}):")
    for s in result["scope"]:
        print(f"  {s}")
    print(f"\n실제 변경 {len(changed)} 건")

    if result["escaped"]:
        print(f"\n✗ 선언 밖 변경 {len(result['escaped'])} 건 — 선언이 사실과 다르다:")
        for p in result["escaped"]:
            print(f"  {p}")
        print("\n  scope 를 고치거나, 그 파일을 건드리지 않게 한다. 둘 중 하나는 해야 한다 —\n"
              "  선언이 거짓이면 다음 wave 의 충돌 판정이 통째로 거짓이 된다.\n"
              "\n  wave 와 무관한 파일이 섞여 있다면 **wave 를 깨끗한 트리에서 시작하지\n"
              "  않은 것**이다. 공유 원장(feature_list.json·claude-progress.txt·\n"
              "  .claude/state)은 이미 제외돼 있으므로, 남은 것은 진짜 선언 밖이다.")
        return 1

    print("\n✓ 선언 안에 머물렀다")
    return 0


def _cmd_self(_args: argparse.Namespace) -> int:
    """`self` 서브커맨드 — 의존성 0 과 경계 판정을 스스로 확인한다."""
    checks = []
    checks.append(("feature_list.json 실재", _FEATURE_LIST.exists()))
    try:
        features = load_features()
        checks.append(("feature_list 해석", True))
        checks.append((f"feature {len(features)} 건 읽음", len(features) > 0))
        declared = sum(1 for f in features if feature_scope(f))
        checks.append((f"scope 선언 {declared}/{len(features)} 건", True))
        # **실제 원장**에 문법을 걸어 본다 — fixture 만 보는 점검은 배치의 결함을
        # 못 본다 (ADR-025 '관측의 접지'; 이 도구의 `lstrip("./")` 가 그렇게 숨었다).
        malformed = [f.get("id") for f in features if scope_of(f)["errors"]]
        checks.append((f"scope 형식 오류 {len(malformed)} 건"
                       + (f": {', '.join(str(i) for i in malformed)}" if malformed else ""),
                       not malformed))
    except FeatureListError as exc:
        checks.append((f"feature_list 해석 — {exc}", False))

    checks.append(("접두사 충돌: src/auth ↔ src/auth/x", scopes_conflict("src/auth", "src/auth/x")))
    checks.append(("경계 구분: src/auth ↮ src/authz", not scopes_conflict("src/auth", "src/authz")))
    checks.append(("문법: '.' 은 거부", scope_syntax_error(".") is not None))
    checks.append(("문법: glob 은 거부", scope_syntax_error("src/*.py") is not None))
    checks.append(("문법: 'src/a.py' 는 통과", scope_syntax_error("src/a.py") is None))

    try:
        changed_files()
        checks.append(("git 조회 가능", True))
    except GitError as exc:
        # 전 판은 `isinstance(changed_files(), list)` 였다 — 실패해도 빈 목록이라
        # **git 이 없는 곳에서도 ✓** 였다. 점검이 실패를 못 보면 점검이 아니다.
        checks.append((f"git 조회 가능 — {exc}", False))

    for label, ok in checks:
        print(f"  {'✓' if ok else '✗'} {label}")
    return 0 if all(ok for _, ok in checks) else 1


class _Parser(argparse.ArgumentParser):
    """
    인자 오류를 **1(오류)** 로 끝내는 파서 — argparse 기본값 2 를 덮는다.

    이 도구에서 2 는 `plan` 의 "병렬할 것이 없다(정상)" 이고, `CLAUDE.md` 의 세션
    체크리스트가 그렇게 읽으라고 **지시**한다. 기본값을 두면 오타 서브커맨드와
    잘못된 플래그가 **'정상' 으로 읽힌다** — 고장이 건너뜀으로 둔갑하는 모양이다.

    `add_subparsers` 가 `parser_class` 를 호출자의 타입으로 잡으므로 하위 파서도
    같은 규칙을 물려받는다 (`plan --bogus` 는 하위 파서가 낸다).
    """

    def error(self, message: str):
        """인자 오류 — usage 를 보이고 1 로 끝낸다."""
        self.print_usage(sys.stderr)
        print(f"✗ {self.prog}: {message}", file=sys.stderr)
        raise SystemExit(1)


def main(argv: list | None = None) -> int:
    """CLI 진입점."""
    parser = _Parser(
        prog="parallel.py",
        description="독립 feature 의 병렬 실행 계획과 집행 (F046 / ADR-027)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="돌릴 수 있는 wave 를 도출한다")
    p_plan.add_argument("--max", type=int, default=None, help="wave 최대 크기")
    p_plan.add_argument("--json", action="store_true", help="JSON 으로 출력")
    p_plan.set_defaults(func=_cmd_plan)

    p_verify = sub.add_parser("verify", help="변경이 선언 안에 머물렀는지 본다")
    p_verify.add_argument("ids", nargs="+", help="이번 wave 의 feature ID")
    p_verify.set_defaults(func=_cmd_verify)

    p_self = sub.add_parser("self", help="자기 점검")
    p_self.set_defaults(func=_cmd_self)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FeatureListError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
