#!/usr/bin/env bash
# .claude/hooks/session-end.sh
# Stop 훅 — 세션 종료 시 미커밋 변경사항 경고 + analytics 이벤트 append

set -eo pipefail

UNCOMMITTED=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')

if [ "$UNCOMMITTED" -gt "0" ]; then
  echo "" >&2
  echo "⚠️  [harness] 세션 종료 전 체크리스트:" >&2
  echo "   - 미커밋 변경사항 ${UNCOMMITTED}개 존재" >&2
  echo "   - /project:handoff 실행을 권장합니다" >&2
  echo "   - 최소한 wip 커밋: git commit -am 'wip: 작업 내용'" >&2
fi

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$(pwd)}"
ANALYTICS_FILE="$PROJECT_DIR/.claude/state/analytics.jsonl"
RECALL="$PROJECT_DIR/.claude/bin/learn_recall.py"

# 학습 신선도 보고 (F050 AC4) — **보고하되 강제하지 않는다**.
# 강제하면 빈 학습이 쌓이고, 쌓인 빈 학습은 인출을 더 나쁘게 만든다.
# 기준선은 직전 session_end 이벤트의 learn_total 이다.
LEARN_TOTAL=""
if [ -f "$RECALL" ]; then
  LEARN_JSON=$(python3 "$RECALL" capture-report --json 2>/dev/null || true)
  python3 "$RECALL" capture-report >&2 2>/dev/null || true
  if [ -n "$LEARN_JSON" ]; then
    LEARN_TOTAL=$(printf '%s' "$LEARN_JSON" | python3 -c "
import json, sys
try:
    total = json.load(sys.stdin).get('total')
except Exception:
    total = None
# 말뭉치를 못 읽었으면 **기준선을 쓰지 않는다** — 틀린 기준선은 다음 세션의
# 포획 건수를 영영 틀리게 만든다. 모르면 비워 두고 직전 기준선을 살려 둔다.
print(total if isinstance(total, int) else '')
" 2>/dev/null || true)
  fi
fi

# analytics 이벤트 append (실패해도 세션 종료 막지 않음)
if [ -d "$PROJECT_DIR/.claude/state" ]; then
  UNCOMMITTED="$UNCOMMITTED" LEARN_TOTAL="$LEARN_TOTAL" python3 -c "
import json, datetime, os
entry = {'ts': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
         'event': 'session_end',
         'uncommitted': int(os.environ.get('UNCOMMITTED', '0') or 0)}
total = os.environ.get('LEARN_TOTAL', '')
if total.strip():
    entry['learn_total'] = int(total)
print(json.dumps(entry, ensure_ascii=False))
" >> "$ANALYTICS_FILE" 2>/dev/null || true
fi

# Stop 훅은 exit 0으로 종료 허용, exit 2로 종료 차단 가능
# 미커밋이 있어도 강제 차단하지 않음 (경고만)
exit 0
