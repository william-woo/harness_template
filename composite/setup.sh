#!/usr/bin/env bash
#
# composite/setup.sh — 개발=Claude Code · 기획=Codex 복합 하네스 조립기
#
# 이 디렉토리는 하네스 **사본을 들고 있지 않다**. 복합 구성은 합성이지 복사가
# 아니다 — 사본을 두면 변형을 고칠 때마다 여기도 맞춰야 하고, 맞추지 않은 날부터
# 갈린다. 그래서 여기 있는 것은 조립기와 계약뿐이고, 내용은 전부 옆 디렉토리에서
# 온다.
#
# 쓰는 법:
#   bash composite/setup.sh <대상 디렉토리> [--dev <변형>] [--update]
#
#   --dev     개발 하네스로 쓸 변형. **기본값도 목록도 여기 적지 않는다** —
#             `-h` 가 둘 다 도출해서 출력한다. 적어 두면 기본을 바꾸는 날
#             문서만 옛 이름으로 남고, 그 거짓말은 아무도 안 잡는다.
#   --shared  제품 brief(공유 공간)가 어느 트리에 사는가: develop | planning.
#             기획과 개발이 **다른 PC** 에서 돌면 brief 는 두 세션이 함께 보는
#             유일한 산출물이다. 그 거처를 양쪽이 각자 적으면 갈리므로, 조립기가
#             `shared-space.json` 한 장으로 선언하고 나머지는 전부 그것을 묻는다.
#   --update  이미 있는 파일을 덮어쓴다. 기본은 **덮지 않는다**(cp -n).
#
# 지우지 않는다. 이 스크립트에는 rm·rmdir·find -delete 가 한 번도 나오지 않고,
# 그것이 의도다 — 조립기가 대상 디렉토리를 정리하기 시작하면 사람이 거기 둔 것을
# 지우는 날이 온다.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TEMPLATE=$(dirname "$HERE")
PLAN_SRC="$TEMPLATE/planning-harness-openai"

DEV_DEFAULT=claude.vela.v0.1
SHARED_DEFAULT=develop
DEV=$DEV_DEFAULT
SHARED=$SHARED_DEFAULT
TARGET=
OVERWRITE=0

die() { printf '✗ %s\n' "$*" >&2; exit 1; }

# 머리말 주석을 그대로 쓴다 — 줄 번호를 적으면 주석을 한 줄 고칠 때마다 낡는다.
# 기본값과 목록은 **그때그때 도출해서** 덧붙인다. 둘 다 주석에 적혀 있던 전 판은
# 기본을 바꾸면 주석이 거짓이 되는 구조였다 (dev_variants 는 아래에 정의돼 있지만,
# usage 는 인자 처리 때 불리므로 그 시점엔 둘 다 있다).
usage() {
  awk 'NR>1 && /^#/ {sub(/^# ?/, ""); print; next} NR>1 {exit}' "${BASH_SOURCE[0]}"
  printf '기본 변형: %s\n' "$DEV_DEFAULT"
  printf '기본 공유 공간: %s\n' "$SHARED_DEFAULT"
  printf '고를 수 있는 변형 (도출):\n'
  dev_variants | sed 's/^/  /'
}

# 고를 수 있는 변형을 **도출한다** — "handoff 배선을 가진 Claude Code 하네스" 가
# 기준이다. 목록을 적어 두면 변형이 늘거나 보관소로 옮겨질 때마다 낡는다.
dev_variants() {
  local d
  for d in "$TEMPLATE"/*/harness/.claude/commands/handoff.md; do
    [ -f "$d" ] || continue
    d=${d#"$TEMPLATE/"}
    printf '%s\n' "${d%%/*}"
  done
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dev)    DEV=${2:-}; shift 2 || die "--dev 에 변형 이름이 없다" ;;
    --shared) SHARED=${2:-}; shift 2 || die "--shared 에 값이 없다" ;;
    --update) OVERWRITE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*)       die "모르는 옵션: $1" ;;
    *)        [ -z "$TARGET" ] || die "대상 디렉토리가 둘이다: $TARGET, $1"
              TARGET=$1; shift ;;
  esac
done

[ -n "$TARGET" ] || { usage; exit 2; }

DEV_SRC="$TEMPLATE/$DEV/harness"
if [ ! -d "$DEV_SRC/.claude" ]; then
  die "개발 하네스를 찾을 수 없다: $DEV
  고를 수 있는 것 (도출):
$(dev_variants | sed 's/^/    /')"
fi
[ -d "$PLAN_SRC" ] || die "기획 하네스 포트가 없다: $PLAN_SRC"

# 공유 공간은 **둘 중 하나**다. 모르는 값을 기본으로 때우지 않는다 — 조립은
# 한 번 하고 그 결과를 오래 쓰므로, 여기서 조용히 넘어간 오타가 몇 주 뒤에
# "게이트가 왜 안 걸리지" 로 돌아온다.
case "$SHARED" in
  develop|planning) ;;
  *) die "--shared 는 develop 또는 planning 이다: '$SHARED'" ;;
esac

mkdir -p "$TARGET"
TARGET=$(cd "$TARGET" && pwd)

CP=(cp -R)
[ "$OVERWRITE" -eq 1 ] || CP=(cp -Rn)

printf '복합 하네스 조립\n'
printf '  개발 (Claude Code) : %s\n' "$DEV"
printf '  기획 (Codex)       : %s\n' "$(basename "$PLAN_SRC")"
printf '  공유 공간 (brief)  : %s 쪽\n' "$SHARED"
printf '  대상               : %s\n' "$TARGET"
printf '  기존 파일          : %s\n\n' \
       "$([ "$OVERWRITE" -eq 1 ] && echo '덮어쓴다 (--update)' || echo '덮지 않는다')"

# 1) 개발 하네스를 대상 루트에 편다.
#    실패를 `|| true` 로 삼키지 않는다 — 조립이 반쯤 된 트리를 '성공' 으로 보고하면
#    그 다음 검증이 무엇을 재는지 알 수 없게 된다.
"${CP[@]}" "$DEV_SRC"/. "$TARGET"/
printf '✓ 개발 하네스 → %s\n' "$TARGET"

# 2) 기획 하네스를 **하위 디렉토리로** 둔다. 루트에 섞지 않는 이유는 두 호스트의
#    발견 경로가 서로를 보지 않기 때문이다 — README 의 "두 호스트 경계" 참조.
"${CP[@]}" "$PLAN_SRC" "$TARGET"/
printf '✓ 기획 하네스 → %s/%s\n' "$TARGET" "$(basename "$PLAN_SRC")"

# 3) Codex 가 대상 루트에서 읽을 진입 포인터. 이미 있으면 손대지 않는다 —
#    이 파일은 쓰는 사람이 고쳐 가는 것이지 조립기가 소유하는 것이 아니다.
if [ -e "$TARGET/AGENTS.md" ]; then
  printf '· AGENTS.md 는 이미 있다 — 그대로 둔다\n'
else
  cp "$HERE/AGENTS.md.tpl" "$TARGET/AGENTS.md"
  printf '✓ 루트 AGENTS.md (Codex 진입 포인터)\n'
fi

# 4) 공유 공간 선언 — **brief 거처가 적히는 유일한 자리**
#
#    기획과 개발이 다른 PC 에서 돌면 brief 는 둘이 함께 보는 유일한 산출물이다.
#    거처를 양쪽 산문에 적으면 갈리고, 갈린 날부터 한쪽은 아무도 안 보는 곳에
#    쓴다. 그래서 여기 한 장만 쓰고 검사기·게이트·에이전트는 전부 **묻는다**
#    (`plan_lint.py shared`).
#
#    경로는 **선언 파일 기준 상대**다. 그래서 같은 형식이 두 배치를 다 표현한다.
PLAN_NAME=$(basename "$PLAN_SRC")
case "$SHARED" in
  develop)  BRIEFS="docs/product" ;;
  planning) BRIEFS="$PLAN_NAME/docs/product" ;;
esac

if [ -e "$TARGET/shared-space.json" ] && [ "$OVERWRITE" -eq 0 ]; then
  printf '· shared-space.json 은 이미 있다 — 그대로 둔다\n'
else
  cat > "$TARGET/shared-space.json" <<JSON
{
  "briefs": "$BRIEFS",
  "writer": "planning"
}
JSON
  printf '✓ shared-space.json (brief 거처 선언 → %s)\n' "$BRIEFS"
fi

# 선언한 곳이 **없으면 검사기가 거부한다** (fail-closed). 조립기가 만들어 둔다.
mkdir -p "$TARGET/$BRIEFS"
if [ ! -e "$TARGET/$BRIEFS/README.md" ]; then
  cp "$PLAN_SRC/docs/product/README.md" "$TARGET/$BRIEFS/README.md"
  printf '✓ %s/README.md (템플릿 + 표식 규약)\n' "$BRIEFS"
fi

# ---------------------------------------------------------------------------
# 조립했다고 끝이 아니다 — **돌려 본다**
#
# 여기서 게이트의 탐색 식(`*/.*/bin/plan_lint.py`)을 다시 적지 않는다. 적으면 같은
# 사실에 경계가 둘이 되고, 둘은 갈린다. 그 사실("개발 하네스의 인계 게이트가 이
# 배치에서 기획 하네스를 찾는가")은 상류 리포의 테스트가 handoff 문서에서 식을
# 꺼내 와 강제한다. 여기서는 **조립한 것이 실제로 도는지**만 본다.
# ---------------------------------------------------------------------------
printf '\n검증\n'

PLAN_DIR="$TARGET/$(basename "$PLAN_SRC")"
# 설정 디렉토리 이름을 적지 않고 **도출한다** — 검사기의 테스트가 쓰는 기준과 같다
# (점으로 시작하고 `bin/plan_lint.py` 를 품은 디렉토리). 하나가 아니면 바로 멈춘다.
PLAN_CFG=$(for d in "$PLAN_DIR"/.*/bin/plan_lint.py; do
             [ -f "$d" ] || continue
             d=${d#"$PLAN_DIR/"}; printf '%s\n' "${d%%/*}"
           done)
case $(printf '%s' "$PLAN_CFG" | grep -c .) in
  1) ;;
  *) die "기획 하네스의 설정 디렉토리가 하나여야 하는데 아니다: [$PLAN_CFG]" ;;
esac

if ( cd "$PLAN_DIR" && python3 -m unittest discover -s tests ) >/dev/null 2>&1; then
  printf '  ✓ 기획 검사기의 관측이 돈다\n'
else
  printf '  ✗ 기획 검사기의 관측이 실패한다 — 직접 돌려 본다:\n'
  printf '      cd %s && python3 -m unittest discover -s tests\n' "$PLAN_DIR"
fi

# `set -e` 아래에서 `cmd; case $?` 는 **먼저 죽는다** — 0 이 아닌 종료가 곧 중단이라
# 종료 코드를 읽을 기회가 오지 않는다. 실측으로 드러났다: `targets` 가 정상적으로
# exit 2('문서 없음')를 낸 배치에서 검증 블록 절반과 안내가 통째로 사라졌다.
# 그래서 코드를 **받아 두고** 분기한다.
# 공유 공간을 **검사기에게 묻는다**. 여기서 우리가 다시 계산하면 선언의 소비자가
# 둘이 되고, 둘은 갈린다 — 조립기가 맞다고 믿는 곳과 게이트가 보는 곳이 다르면
# 그 차이는 아무도 안 잡는다.
SHARED_EXIT=0
SHARED_DIR=$( cd "$PLAN_DIR" && python3 "$PLAN_CFG"/bin/plan_lint.py shared 2>/dev/null ) \
  || SHARED_EXIT=$?
if [ "$SHARED_EXIT" -eq 0 ]; then
  printf '  ✓ 공유 공간: %s\n' "$SHARED_DIR"
else
  printf '  ✗ 공유 공간을 확정하지 못했다 — 게이트가 판정을 거부한다. 직접 본다:\n'
  printf '      cd %s && python3 %s/bin/plan_lint.py shared\n' "$PLAN_DIR" "$PLAN_CFG"
fi

PLAN_TARGETS_EXIT=0
( cd "$PLAN_DIR" && python3 "$PLAN_CFG"/bin/plan_lint.py targets ) >/dev/null 2>&1 \
  || PLAN_TARGETS_EXIT=$?
case $PLAN_TARGETS_EXIT in
  0) printf '  ✓ 기획 문서가 있다 — 인계 게이트가 판정한다\n' ;;
  1) printf '  ✗ 배치가 틀렸다 ("문서 없음" 이 아니다) — 이유를 본다:\n'
     printf '      cd %s && python3 %s/bin/plan_lint.py targets\n' "$PLAN_DIR" "$PLAN_CFG" ;;
  2) printf '  · 기획 문서가 아직 없다 (정상) — 첫 brief 를 쓰면 게이트가 켜진다\n' ;;
  *) printf '  ✗ 검사기가 예상 밖 종료 — "문서 없음" 이 아니다. 직접 본다:\n'
     printf '      cd %s && python3 %s/bin/plan_lint.py targets\n' "$PLAN_DIR" "$PLAN_CFG" ;;
esac

printf '\n다음\n'
printf '  개발 : cd %s && claude\n' "$TARGET"
printf '  기획 : cd %s && codex\n' "$PLAN_DIR"
printf '  경계 : %s/README.md 의 "두 호스트 경계"\n' "$HERE"
