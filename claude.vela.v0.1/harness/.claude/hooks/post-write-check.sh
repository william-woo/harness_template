#!/usr/bin/env bash
# .claude/hooks/post-write-check.sh
# PostToolUse(Write|Edit|MultiEdit) 훅 — 파일 작성 후 무결성 검증
#
# feature_list.json 보호 정책:
#   1) 항목 삭제 금지 (cancelled status로만 표시)
#   2) passes: true → false/null 되돌리기 금지 (QA 재검증 없이)
#   3) acceptance_criteria 개수 감소 금지 (기준 약화)
#   4) status 역행 금지 (done→todo 등, review→in-progress만 예외)
#   5) 필수 필드 누락 금지

set -eo pipefail

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"

INPUT=$(cat)

# tool_input.file_path 추출
if command -v python3 >/dev/null 2>&1; then
  FILE=$(echo "$INPUT" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    ti = d.get('tool_input', {})
    print(ti.get('file_path') or ti.get('path') or '')
except Exception:
    print('')
")
elif command -v jq >/dev/null 2>&1; then
  FILE=$(echo "$INPUT" | jq -r '(.tool_input.file_path // .tool_input.path) // ""')
else
  exit 0
fi

if [ -z "$FILE" ]; then
  exit 0
fi

# ── feature_list.json 무결성 검증 ──────────────────
if echo "$FILE" | grep -qE '(^|/)feature_list\.json$'; then
  if ! command -v python3 >/dev/null 2>&1; then
    exit 0
  fi

  PREV_TMP=$(mktemp)
  CURR_TMP=$(mktemp)
  trap 'rm -f "$PREV_TMP" "$CURR_TMP"' EXIT

  # HEAD 버전 — git repo 루트 기준 상대경로 계산 후 조회 (없으면 빈 파일 = 초기 생성으로 간주)
  REPO_ROOT=$(git -C "$(dirname "$FILE")" rev-parse --show-toplevel 2>/dev/null || true)
  if [ -n "$REPO_ROOT" ]; then
    REL_PATH="${FILE#"$REPO_ROOT/"}"
    git -C "$REPO_ROOT" show HEAD:"$REL_PATH" > "$PREV_TMP" 2>/dev/null || : > "$PREV_TMP"
  else
    : > "$PREV_TMP"
  fi

  if [ ! -f "$FILE" ]; then
    echo "🚫 [harness] feature_list.json 파일을 찾을 수 없음" >&2
    exit 2
  fi
  cp "$FILE" "$CURR_TMP"

  VIOLATION=$(python3 - "$PREV_TMP" "$CURR_TMP" <<'PYEOF'
import json, sys, os

prev_path, curr_path = sys.argv[1], sys.argv[2]

def load(path):
    try:
        if os.path.getsize(path) == 0:
            return None
        with open(path) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return "PARSE_ERROR"

curr = load(curr_path)
if curr == "PARSE_ERROR":
    print("현재 feature_list.json JSON 파싱 실패")
    sys.exit(0)
if curr is None:
    print("feature_list.json이 비어있음")
    sys.exit(0)
if not isinstance(curr, list):
    print("feature_list.json은 배열이어야 합니다")
    sys.exit(0)

# 필수 필드 검증
required = ("id", "status", "passes")
for i, f in enumerate(curr):
    if not isinstance(f, dict):
        print(f"[{i}] 객체가 아님")
        sys.exit(0)
    for req in required:
        if req not in f:
            print(f"[{i}] '{req}' 필드 누락 (id={f.get('id','?')})")
            sys.exit(0)

# 중복 id 검증
ids = [f["id"] for f in curr]
dups = {x for x in ids if ids.count(x) > 1}
if dups:
    print(f"중복 id 감지: {sorted(dups)}")
    sys.exit(0)

# 이전 버전과 비교 (HEAD 없으면 스킵)
prev = load(prev_path)
if prev is None or prev == "PARSE_ERROR":
    sys.exit(0)
if not isinstance(prev, list):
    sys.exit(0)

prev_by_id = {f["id"]: f for f in prev if isinstance(f, dict) and "id" in f}
curr_by_id = {f["id"]: f for f in curr if isinstance(f, dict) and "id" in f}

# 1) 항목 삭제 감지
missing = set(prev_by_id) - set(curr_by_id)
if missing:
    print(f"항목 삭제 감지: {sorted(missing)} — 삭제 금지, status를 'cancelled'로 표시하세요")
    sys.exit(0)

status_order = {"todo": 0, "in-progress": 1, "review": 2, "qa": 3, "done": 4}

for fid, prev_f in prev_by_id.items():
    curr_f = curr_by_id.get(fid)
    if curr_f is None:
        continue

    # 2) passes: true → 다른 값 되돌리기
    if prev_f.get("passes") is True and curr_f.get("passes") is not True:
        print(f"{fid}: passes 되돌리기 감지 (true → {curr_f.get('passes')}) — QA 재검증 필요")
        sys.exit(0)

    # 3) acceptance_criteria 개수 감소
    prev_ac = prev_f.get("acceptance_criteria") or []
    curr_ac = curr_f.get("acceptance_criteria") or []
    if isinstance(prev_ac, list) and isinstance(curr_ac, list):
        if len(curr_ac) < len(prev_ac):
            print(f"{fid}: acceptance_criteria 감소 감지 ({len(prev_ac)} → {len(curr_ac)}) — 기준 약화 금지")
            sys.exit(0)

    # 4) status 역행 (done → 다른 상태, review → todo 등)
    #    예외: review → in-progress (NEEDS REVISION 시 허용)
    #    예외: * → cancelled (취소는 허용)
    p_st = prev_f.get("status")
    c_st = curr_f.get("status")
    if c_st == "cancelled":
        continue
    if p_st in status_order and c_st in status_order:
        if status_order[c_st] < status_order[p_st]:
            if not (p_st == "review" and c_st == "in-progress"):
                print(f"{fid}: status 역행 감지 ({p_st} → {c_st})")
                sys.exit(0)
PYEOF
)

  if [ -n "$VIOLATION" ]; then
    echo "🚫 [harness] feature_list.json 무결성 위반" >&2
    echo "   $VIOLATION" >&2
    exit 2
  fi

  # ── Feature 가 열리는 순간 학습을 인출한다 (F050 AC1) ──────────────
  # 여기가 **배선**이다. 문서에 "인출하세요" 라고 적는 것은 배선이 아니다 —
  # `regenerate-index` 는 네 문서에 인용돼 있고 호출은 0건이며 그래서
  # docs/index.md 가 6개월 낡았다. 하네스가 Feature 가 열리는 것을 실제로
  # 보는 지점은 여기 하나뿐이고, 훅은 에이전트의 기억력에 기대지 않는다.
  #
  # **비교 기준은 `HEAD` 다 — 직전 편집이 아니다.** 위에서 `PREV_TMP` 에
  # `git show HEAD:<경로>` 를 담았고, 훅은 그것 말고 과거를 기억하지 않는다.
  # 그래서 정확한 서술은 이렇다:
  #   · `HEAD` 가 `todo`/부재 + 워킹트리가 `in-progress`  → **운다**
  #   · `HEAD` 가 이미 `in-progress`                      → **침묵한다** (재개)
  #   · 커밋 전에 같은 파일을 다시 기록하면 `HEAD` 는 그대로이므로 **다시 운다**
  # 셋째 줄을 전 판 주석은 "매 편집마다 울리지 않는다" 라고 적었고 ADR-030 결정 2 는
  # "재개할 때는 울리지 않는다" 라고 적었다 — 둘 다 **커밋 뒤에만 참**이었다.
  # 동작이 아니라 서술을 고친 이유: 직전 상태를 따로 기억하려면 훅 전용 상태
  # 파일(일곱째 저장소)이 필요한데, ADR-030 결정 1 이 저장소를 더하지 않기로 한
  # 바로 그 이유가 여기에도 그대로 적용된다. 그리고 `HEAD` 는 커밋되기 전까지
  # 유일하게 **지속되는** 기준이다. 셋 다 `tests/test_learn_recall.py` 의
  # `GitFixtureHookTest` 가 git 리포로 고정한다 — 비-git tmp 에서는 `prev` 가 늘
  # 비어 있어 '침묵' 분기에 **한 번도 도달하지 않는다**.
  OPENED=$(python3 - "$PREV_TMP" "$CURR_TMP" <<'PYEOF'
import json, sys, os

def load(path):
    try:
        if os.path.getsize(path) == 0:
            return None
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, list) else None
    except (json.JSONDecodeError, OSError):
        return None

prev, curr = load(sys.argv[1]), load(sys.argv[2])
if curr is None:
    sys.exit(0)
prev_st = {f["id"]: f.get("status") for f in (prev or [])
           if isinstance(f, dict) and "id" in f}
for f in curr:
    if not isinstance(f, dict) or f.get("status") != "in-progress":
        continue
    # HEAD 가 이미 in-progress 였으면 '여는 순간' 이 아니다 (재개 — 침묵).
    # prev 는 HEAD 이므로, 커밋 전에는 같은 전이가 편집마다 다시 울린다.
    if prev_st.get(f.get("id")) != "in-progress":
        print(f.get("id", ""))
PYEOF
) || OPENED=""

  RECALL="$PROJECT_DIR/.claude/bin/learn_recall.py"
  if [ -n "$OPENED" ] && [ -f "$RECALL" ]; then
    for FID in $OPENED; do
      # 인출이 0건이어도(exit 2) 말뭉치를 못 읽어도(exit 1) 편집을 막지 않는다.
      # 다만 **조용하지는 않다** — 두 경우의 문구가 서로 다르고, 호출 자체는
      # analytics.jsonl 에 남는다 (learn_recall.py 가 스스로 기록한다).
      python3 "$RECALL" feature "$FID" --source post-write-hook >&2 || true
    done
  fi
fi

# ── .env 파일 직접 수정 경고 ──────────────────────
if echo "$FILE" | grep -qE '(^|/)\.env(\.[^/]+)?$'; then
  echo "⚠️  [harness] .env 파일이 수정되었습니다." >&2
  echo "   시크릿 값이 git에 커밋되지 않도록 .gitignore 확인 필수." >&2
fi

exit 0
