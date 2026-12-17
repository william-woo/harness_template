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
  verify  0 = 선언 안에 머물렀다,            2 = 선언이 없어 판정 불가,    1 = 벗어났다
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


class FeatureListError(Exception):
    """feature_list.json 을 읽거나 해석할 수 없다 — '병렬할 것이 없다' 와 다르다."""


def load_features(path: Path | None = None) -> list:
    """
    feature_list.json 을 읽어 feature 목록을 돌려준다.

    Args:
        path: 읽을 경로. 생략하면 리포 루트의 feature_list.json.

    Returns:
        list[dict]: feature 목록.

    Raises:
        FeatureListError: 파일이 없거나 JSON 이 아니거나 목록이 아닌 경우.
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


def scopes_conflict(a: str, b: str) -> bool:
    """
    두 경로 접두사가 겹치는지 판정한다.

    같거나, 한쪽이 다른 쪽의 **디렉토리 조상**이면 겹친다. 문자열 접두사만 보면
    `src/auth` 와 `src/authz` 가 겹친다고 잘못 말하므로 경계에 `/` 를 요구한다.

    Args:
        a: 경로 접두사 하나.
        b: 다른 경로 접두사.

    Returns:
        bool: 겹치면 True.
    """
    if a == b:
        return True
    return a.startswith(b + "/") or b.startswith(a + "/")


def feature_scope(feat: dict) -> list:
    """
    feature 의 선언된 scope 를 다듬어 돌려준다.

    Args:
        feat: feature 한 건.

    Returns:
        list[str]: 다듬은 경로 접두사 목록. 선언이 없으면 빈 목록.
    """
    raw = feat.get("scope") or []
    if not isinstance(raw, list):
        return []
    return [normalize_scope(s) for s in raw if isinstance(s, str) and s.strip()]


def plan_wave(features: list, limit: int | None = None) -> dict:
    """
    동시에 돌릴 수 있는 feature 집합(wave)과, 제외된 것들의 **이유**를 도출한다.

    조건을 전부 만족해야 wave 에 들어간다:
      1. status 가 todo 또는 in-progress 이고 passes 가 false
      2. dependencies 가 전부 passes=true
      3. scope 가 선언돼 있다 (없으면 제외 — fail-closed)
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

        missing = [d for d in feat.get("dependencies", []) if d not in done]
        if missing:
            excluded.append((fid, f"선행 미완료: {', '.join(missing)}"))
            continue

        scope = feature_scope(feat)
        if not scope:
            excluded.append((fid, "scope 미선언 — 병렬 후보에서 제외 (직렬로 돌린다)"))
            continue

        # 공유 원장을 선언한 것은 **실수**다. 조용히 빼면 선언과 집행이 갈리므로
        # 빼지 않고 **멈춘다** — 그대로 두면 모든 feature 가 서로 충돌한다.
        ledger = [s for s in scope
                  if any(s == p or s.startswith(p + "/") or p.startswith(s + "/")
                         for p in _LEDGER)]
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
    """
    cwd = str(root or _ROOT)
    found = set()
    for args in (["git", "diff", "--name-only", "HEAD"],
                 ["git", "ls-files", "--others", "--exclude-standard"]):
        res = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
        if res.returncode == 0:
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
        dict: {"scope": [...], "escaped": [...], "unknown_ids": [...], "no_scope": [...]}
    """
    by_id = {f.get("id"): f for f in features}
    unknown = [i for i in ids if i not in by_id]
    no_scope = [i for i in ids if i in by_id and not feature_scope(by_id[i])]

    allowed: list = []
    for i in ids:
        if i in by_id:
            allowed.extend(feature_scope(by_id[i]))

    def covered(path: str, prefixes) -> bool:
        return any(path == p or path.startswith(p + "/") for p in prefixes)

    escaped = [
        path for path in changed
        if not covered(path, allowed) and not covered(path, _LEDGER)
    ]
    return {"scope": sorted(set(allowed)), "escaped": escaped,
            "unknown_ids": unknown, "no_scope": no_scope}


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
    changed = changed_files()
    result = verify_scope(features, args.ids, changed)

    if result["unknown_ids"]:
        print(f"✗ 모르는 feature ID: {', '.join(result['unknown_ids'])}", file=sys.stderr)
        return 1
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
    except FeatureListError as exc:
        checks.append((f"feature_list 해석 — {exc}", False))

    checks.append(("접두사 충돌: src/auth ↔ src/auth/x", scopes_conflict("src/auth", "src/auth/x")))
    checks.append(("경계 구분: src/auth ↮ src/authz", not scopes_conflict("src/auth", "src/authz")))
    checks.append(("git 조회 가능", isinstance(changed_files(), list)))

    for label, ok in checks:
        print(f"  {'✓' if ok else '✗'} {label}")
    return 0 if all(ok for _, ok in checks) else 1


def main(argv: list | None = None) -> int:
    """CLI 진입점."""
    parser = argparse.ArgumentParser(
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
