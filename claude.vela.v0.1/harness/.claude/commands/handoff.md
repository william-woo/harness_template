# /project:handoff — 세션 인계

작업 세션을 마무리하고 다음 에이전트/세션에 깔끔하게 인계한다.
구조화된 체크포인트 + `claude-progress.txt` 히스토리 로그를 모두 생성한다.

## 실행 순서

### Step 1. 코드 상태 확인

```bash
npm test              # 테스트 통과 (프로젝트 CLAUDE.md의 실제 명령어로 대체)
npm run lint          # 린트 통과
python3 .claude/bin/lint.py check --strict   # 거버넌스 정합성 게이트 (BLOCK 있으면 exit 1)

# 하네스 자신의 스위트와 변이 가드 (F042 AC7 ②)
#
# **왜 여기인가**: 전에는 `unittest` 를 부르는 커맨드·에이전트·rubric 이 **0건**이었고
# `mutation_guard` 는 rubric(판정자의 증거 요구)에만 있었다. 그래서 리뷰 라운드
# **밖의 커밋**은 어느 쪽에도 걸리지 않았고, F042 가 연 두 발생 지점이 전부 그
# 구간이었다. 도구가 없던 게 아니라 **부르는 데가 없었다**.
#
# 변이 가드의 `--base` 는 **작업 트리**와 비교하므로 커밋 전에 돈다. base 는 적지 않고
# 도출한다 — 이 브랜치가 갈라져 나온 지점이다.
if [ -d tests ]; then
  python3 -m unittest discover -s tests
  HARNESS_TEST_EXIT=$?
  [ "$HARNESS_TEST_EXIT" -eq 0 ] || echo "⛔ 하네스 스위트 exit $HARNESS_TEST_EXIT — 인계 전에 고친다"

  if [ -f tests/mutation_guard.py ]; then
    # 기본 브랜치가 없는 배치(단독 클론·초기 리포)에서는 base 를 못 구한다.
    # 그때는 **건너뛰지 않고 말한다** — '안 돌렸다' 와 '통과' 는 다른 사실이다.
    MG_BASE=$(git merge-base HEAD main 2>/dev/null || git rev-parse HEAD~1 2>/dev/null)
    if [ -n "$MG_BASE" ]; then
      python3 tests/mutation_guard.py --base "$MG_BASE"
      MG_EXIT=$?
      [ "$MG_EXIT" -eq 0 ] || echo "⛔ 변이 가드 exit $MG_EXIT — 이번 변경이 만든 판정 중 아무 테스트도 요구하지 않는 것이 있다"
    else
      echo "⚠️ 변이 가드 base 를 구하지 못했다 (기본 브랜치·선행 커밋 없음) — 돌리지 않았다. 통과가 아니다"
    fi
  fi
fi

# 결과를 verify-loop 에 **기록**한다 (루프를 쓰는 경우). 기록이 없으면 judge 의 pass 가
# 거부된다 — '안 돌렸다' 가 '통과' 로 읽히던 경로를 그렇게 막는다.
#   verify_loop.py record <FXXX> --grader test     --verdict pass|revision
#   verify_loop.py record <FXXX> --grader lint     --verdict pass|revision
#   verify_loop.py record <FXXX> --grader mutation --verdict pass|revision

# 기획 하네스 게이트 (ADR-026 결정 12 · 결정 24 — 복합 구성)
#
# 디렉토리 이름도 호스트도 적지 않는다. 기준은 하나다 — **최상위 디렉토리 아래
# 점-디렉토리의 `bin/plan_lint.py`**. `planning-harness/`(Claude Code)든
# `planning-harness-openai/`(Codex)든, **둘 다 있든** 같은 규칙으로 걸린다.
#
# 전 판은 `[ -d planning-harness ]` 와 `.claude/bin/` 을 고정 문자열로 봤다.
# 그래서 개발=Claude·기획=Codex 복합 구성에서 게이트가 **영영 안 걸렸다** —
# 조건이 거짓이라 아무 출력 없이 통과한다. '기획 문서가 없다' 와 '배선이 없다' 가
# 똑같아 보이는 모양이고, 이 하네스가 반복해서 고발해 온 fail-open 이다.
for PLAN_LINT in */.*/bin/plan_lint.py; do
  [ -f "$PLAN_LINT" ] || continue
  case "$PLAN_LINT" in */./*|*/../*) continue ;; esac   # 글로브의 `.`·`..` 전개 제외
  PLAN_DIR=${PLAN_LINT%%/*}
  PLAN_CFG=${PLAN_LINT#*/}; PLAN_CFG=${PLAN_CFG%%/*}

  # 검사기 **자신의 관측**은 문서 유무와 무관하게 돈다 — 검사기가 고장 나면 여기서 잡힌다
  ( cd "$PLAN_DIR" && python3 -m unittest discover -s tests )
  PLAN_TEST_EXIT=$?
  [ "$PLAN_TEST_EXIT" -eq 0 ] || echo "⚠️ $PLAN_DIR 기획 테스트 exit $PLAN_TEST_EXIT — 검사기의 판정이 관측되지 않는다"

  # **신선도를 먼저 본다** (ADR-028). 기획과 개발이 다른 PC 에서 돌면 brief 는
  # git 이 날라 주지만, 내가 아직 pull 하지 않은 창이 열린다. 그 창에서는
  # `targets` **조차 거짓**이다 — 실측에서 원격에 brief 가 1건 있는데 개발 PC 의
  # `targets` 는 exit 2('문서 없음, 정상')를 냈다. 그 2 를 믿고 건너뛰면
  # 게이트는 PC 를 쪼개는 순간 조용히 꺼진다.
  ( cd "$PLAN_DIR" && python3 "$PLAN_CFG"/bin/plan_lint.py sync-state --fetch )
  case $? in
    0) : ;;   # 원격과 같다 — 판정해도 된다
    1) echo "⛔ $PLAN_DIR 공유 공간이 뒤처졌다 — pull 하고 다시 인계한다. 지금 판정하면 거짓 초록이다"
       continue ;;
    *) echo "⚠️ $PLAN_DIR 공유 공간 신선도를 확인하지 못했다 (오프라인 · upstream 없음 · git 아님) — 아래 판정은 **내 사본**에 대한 것이다" ;;
  esac

  # 대상 유무는 **검사기에게 묻는다**. 종료 코드를 네 갈래로 읽는다 —
  # 0 이 아닌 것을 전부 '문서 없음' 으로 읽으면 고장이 건너뜀으로 둔갑한다
  ( cd "$PLAN_DIR" && python3 "$PLAN_CFG"/bin/plan_lint.py targets ) > /dev/null 2>&1
  case $? in
    0) ( cd "$PLAN_DIR" && python3 "$PLAN_CFG"/bin/plan_lint.py check --strict )
       PLAN_LINT_EXIT=$?
       [ "$PLAN_LINT_EXIT" -eq 0 ] || echo "⚠️ $PLAN_DIR plan_lint exit $PLAN_LINT_EXIT — 1=BLOCK, 2=판정 불가. 둘 다 통과가 아니다" ;;
    1) echo "⛔ $PLAN_DIR 배치가 틀렸다 ('문서 없음' 이 아니다) — 이유를 본다:"
       ( cd "$PLAN_DIR" && python3 "$PLAN_CFG"/bin/plan_lint.py targets ) ;;
    2) : ;;   # 기획 문서가 아직 없다 — 정상
    *) echo "⚠️ $PLAN_DIR plan_lint targets 가 예상 밖 종료 — 검사기 자체가 고장 났을 수 있다. '문서 없음' 이 아니다" ;;
  esac
done

git status            # 커밋되지 않은 변경사항 확인
```

> `lint --strict` 가 여기 있는 이유: ADR-015 결정 2 는 "`handoff` 전 `lint --strict` 가
> 이 게이트다" 라고 적었는데 **이 문서가 부르지 않았다**. 실제 호출은 `product-cycle` 의
> 배포 단계 한 곳뿐이었고, 그 흐름을 타지 않는 세션(대부분)에서는 LINT-SSOT 가 영영
> 돌지 않았다 (F021 재리뷰 SHOULD-3). 선언한 게이트는 배선까지 해야 게이트다.
>
> `plan_lint` 도 같은 이유로 여기 있다. 기획 문서를 고치는 커밋이 기획 흐름을 **타지
> 않을 때**가 있고, handoff 가 그 구간을 지나는 유일한 공통 경로다 — 문서에 "부르세요"
> 라고 적는 것은 배선이 아니다 (`regenerate-index` 는 네 문서에 인용돼 있고 호출은
> 0건이며 그래서 `docs/index.md` 가 6개월 낡았다). 기획 하네스가 없는 다운스트림에서는
> 글로브가 **0 건으로 전개**돼 루프가 한 번도 돌지 않는다 — 아무 일도 일어나지 않는다.
>
> 대상을 **글로브로 도출**하는 이유 (ADR-026 결정 24): 전 판은 `[ -d planning-harness ]` 와
> `.claude/bin/` 을 **고정 문자열로** 봤다. 그래서 개발=Claude·기획=Codex 복합 구성
> (`planning-harness-openai/` + `.codex/bin/`)에서 게이트가 **영영 안 걸렸다** — 조건이
> 거짓이라 아무 출력 없이 통과한다. **'기획 문서가 없다' 와 '배선이 없다' 가 똑같아
> 보이는** 모양이고, 이 하네스가 반복해서 고발해 온 fail-open 이다. 이름을 적는 대신
> **"점-디렉토리 아래 `bin/plan_lint.py` 를 품었는가"** 로 판별하니, 호스트가 늘어도
> 여기를 고치지 않고 따라간다 (`test_plan_lint.py` 의 `_config_dir` 과 같은 규약).
>
> 조건을 `plan_lint.py targets` 로 **묻는** 이유: 첫 판은 여기서 `*-brief.md` 를
> 보고 검사기는 `*.md` 를 봐서 **두 경계가 갈렸다** — 검사기가 대상으로 삼는
> 문서가 있는데 게이트는 안 불리는 창이 열렸다 (F044 리뷰 MUST-2). 같은 사실에
> glob 을 둘 두지 않는다.
>
> 종료 코드를 **세 갈래**로 읽는 이유: `if … targets; then` 으로 쓰면 0 이 아닌
> 모든 종료가 '문서 없음' 이 된다. 그러면 **검사기를 망가뜨린 커밋이 곧 게이트를
> 끈다** — 재리뷰가 import 한 줄을 깨뜨려 실측했고, 그때 블록은 아무 출력 없이
> exit 0 이었다 (MUST-1). 같은 이유로 **테스트는 조건 밖**에 둔다. 조건 안에 두면
> 검사기를 잡을 유일한 수단이 검사기의 건강에 달리게 된다.

### Step 2. 변경사항 커밋

```bash
git add -A
# 미완성 상태면 wip, 완료면 feat/fix
git commit -m "wip(FXXX): [현재까지 작업 내용]"
# 또는
# git commit -m "feat(FXXX): [구현 내용]"
```

### Step 3. feature_list.json status 업데이트

상황에 맞는 status로 변경:

| 상황 | status |
|---|---|
| 구현 중 | `in-progress` |
| 구현 완료, Reviewer 대기 | `review` |
| 리뷰 통과, QA 대기 | `qa` |
| QA 통과 | `done` (동시에 `passes: true`) |

### Step 4. 구조화된 체크포인트 저장

```
/project:context-save "<현재 작업의 짧은 제목>"
```

이 커맨드가 자동으로 `.claude/state/checkpoints/<timestamp>-<title>.md` 를 생성하고 다음을 기록한다:
- git 상태 스냅샷 (branch, files_modified, recent log)
- Summary / Decisions Made / Remaining Work / Notes 4개 섹션
- frontmatter에 `branch`, `feature_id`, `agent` 포함

### Step 5. claude-progress.txt 에 요약 append

체크포인트 파일의 **경로와 한 줄 요약**을 `claude-progress.txt`에 다음 형식으로 append:

```
============================================================
[YYYY-MM-DD HH:MM] [에이전트명]: [작업 요약]
============================================================
작업한 Feature: [FXXX]
작업 내용:
  - [구체적으로 한 일 1]
  - [구체적으로 한 일 2]

현재 상태: [in-progress | review | qa | done]
feature status: [변경 전] → [변경 후]

체크포인트: .claude/state/checkpoints/<timestamp>-<title>.md

파일 변경:
  - 추가: [파일 목록]
  - 수정: [파일 목록]

다음 세션 할 일:
  - [ ] [구체적인 다음 작업]

주의사항:
  - [알아야 할 중요 정보나 함정]
============================================================
```

### Step 6. 학습 기록 (해당 시)

먼저 이번 세션의 포획 건수를 **본다**:

```bash
python3 .claude/bin/learn_recall.py capture-report
```

> **보고하되 강제하지 않는다.** "0건" 이 나와도 그것만으로 학습을 적지 않는다 —
> 강제하면 빈 학습이 쌓이고, 쌓인 빈 학습은 인출 품질을 **떨어뜨린다**(말뭉치가
> 커질수록 IDF 가 희석된다). 0건이 반복될 때 물어야 할 것은 "왜 안 적었나" 가
> 아니라 "정말 비자명한 것이 없었나" 다. 2026-12 는 커밋 23건에 포획 0건이었다.
>
> 기준선(직전 `session_end` 의 `learn_total`)이 없으면 **"모름"** 이라고 나온다.
> 0 으로 읽지 않는다 — 모르는 것을 0 으로 읽는 것이 이 하네스가 네 번 고친 결함이다.

이 세션에서 발견한 비자명한 패턴·함정·결정이 있으면:

```
/project:learn add
```

자동 기록 예:
- Reviewer가 MUST 이슈 발견 → type: `pitfall`
- QA가 엣지케이스 회귀 발견 → type: `pitfall`
- Architect가 ADR 확정 → type: `architecture`
- Developer가 비자명한 구현 패턴 발견 → type: `pattern`

### Step 7. analytics 이벤트 append (자동)

회고(`/project:retro`)에서 통계로 활용할 수 있도록 핸드오프 이벤트를 기록.
**bash 환경변수 + Python os.environ 패턴** (heredoc 보간을 쓰지 않음 — 특수문자 안전):

```bash
mkdir -p .claude/state
export FEATURE_ID="${FEATURE_ID:-}"
export AGENT="${AGENT:-}"
export STATUS_FROM="${STATUS_FROM:-}"
export STATUS_TO="${STATUS_TO:-}"
export FILES_CHANGED=$(git diff --name-only HEAD 2>/dev/null | wc -l | tr -d ' ' || echo 0)

python3 - <<'PY' >> .claude/state/analytics.jsonl
import json, datetime, os
entry = {
  "ts": datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
  "event": "handoff",
  "feature_id": os.environ.get("FEATURE_ID",""),
  "agent": os.environ.get("AGENT",""),
  "status_from": os.environ.get("STATUS_FROM",""),
  "status_to": os.environ.get("STATUS_TO",""),
  "files_changed": int(os.environ.get("FILES_CHANGED","0") or 0),
}
print(json.dumps({k:v for k,v in entry.items() if v not in (None,"",0)}, ensure_ascii=False))
PY
```

환경변수가 비어있어도 `event:handoff` + `ts` 만 있는 최소 이벤트가 기록됨.
장기적으로 누적되어 `/project:retro` 가 분석한다.

## 인계 조건

| 상황 | feature status | 다음 에이전트 |
|---|---|---|
| 구현 완료, 테스트 통과 | `review` | Reviewer |
| 리뷰 APPROVED | `qa` | QA |
| QA PASS | `done` + passes:true | Planner (다음 Feature) |
| 설계 필요 | `in-progress` | Architect |
| 리뷰 NEEDS REVISION | `in-progress` | Developer |

## 리뷰 반복 에스컬레이션

같은 Feature에서 NEEDS REVISION **3회 이상** 반복되면:
- `claude-progress.txt`에 `[ESCALATION]` 태그 기록
- Planner + Architect 에이전트를 호출하여 설계 재검토
- Feature를 더 작은 단위로 분해할지 검토
- 동시에 `/project:learn add` 로 `pitfall` 등록 권장

## 체크리스트

- [ ] 모든 변경사항 커밋됨
- [ ] 테스트 실패 없음
- [ ] feature_list.json status 업데이트 완료
- [ ] `/project:context-save` 로 구조화된 체크포인트 저장 완료
- [ ] `claude-progress.txt` 한 줄 요약 append 완료
- [ ] 다음 작업 명확히 기술됨
- [ ] (선택) 새 학습 `/project:learn add`
- [ ] (선택) `python3 .claude/bin/backup.py sync` 로 산출물을 백업 리포에 동기화
