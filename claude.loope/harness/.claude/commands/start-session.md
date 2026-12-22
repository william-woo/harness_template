# /project:start-session — 작업 세션 시작

새 작업 세션을 시작할 때 실행. 이전 진행 상황 파악 + 학습 조회 + 다음 작업 선택.

## 실행 순서

### Step 1. 이전 세션 컨텍스트 복원

```
/project:context-restore
```

`.claude/state/checkpoints/` 의 **가장 최근** 체크포인트를 읽어 요약 제시.
체크포인트가 없으면 아래 Step 2의 `claude-progress.txt`만 참고.

### Step 2. 히스토리 로그 확인 + 아카이빙

```bash
# claude-progress.txt 200줄 초과 시 아카이빙
LINE_COUNT=$(wc -l < claude-progress.txt 2>/dev/null || echo 0)
if [ "$LINE_COUNT" -gt 200 ]; then
  cat claude-progress.txt >> docs/progress-archive.txt
  tail -60 claude-progress.txt > /tmp/progress-tmp.txt
  mv /tmp/progress-tmp.txt claude-progress.txt
  echo "📁 claude-progress.txt 아카이브 완료 (docs/progress-archive.txt)"
fi

# 최근 히스토리 읽기
cat claude-progress.txt
git log --oneline -15
cat feature_list.json
```

### Step 3. 프로젝트 학습 요약

```
/project:learn stats
```

축적된 학습 개수와 type 별 분포를 표시. 개수가 많으면 최근 3개를 보여주고,
선택한 Feature와 관련된 키워드가 있으면 `learn search`를 권장.

### Step 4. 환경 점검

```bash
bash init.sh
```

빌드·테스트 정상 여부 확인. 실패 시 에러 메시지를 토대로 원인 분석.

### Step 5. 다음 Feature 선택

feature_list.json에서 다음 조건을 모두 만족하는 것 중 우선순위 최상위 선택:

1. `passes: false` — 아직 완료되지 않음
2. `status: "todo"` — 작업 시작 전 (`"in-progress"` 면 재개)
3. 모든 `dependencies` 의 `passes: true` — 선행 완료
4. `priority: critical → high → medium → low` 순서

선택 즉시 해당 Feature의 `status`를 `"in-progress"` 로 변경.

### Step 6. 관련 학습 사전 인출

Step 5 에서 status 를 `in-progress` 로 바꾸면 **`post-write-check.sh` 훅이 자동으로**
`learn_recall.py feature <FID>` 를 돌려 상위 5건을 띄운다. 그 출력이 보였으면 이 단계는
이미 끝난 것이다 — 읽고 구현 가이드에 반영한다.

**훅이 울리지 않는 경우가 하나 있다**: 이미 `in-progress` 인 Feature 를 **재개**할 때다
(열리는 순간이 아니므로 훅은 의도적으로 침묵한다). 그때는 직접 부른다:

```bash
python3 .claude/bin/learn_recall.py feature <FID> --source start-session
```

종료 코드를 **세 갈래로 읽는다** — 0 이 아닌 것을 전부 '학습 없음' 으로 읽으면
말뭉치 고장이 '해당 없음' 으로 둔갑한다:

| 코드 | 뜻 |
|---|---|
| 0 | 인출됨 (상위 N건) |
| 2 | 판정할 것이 없다 — 매칭 0건이거나 말뭉치 파일 자체가 없다 (문구가 서로 다르다) |
| 1 | **말뭉치를 읽지 못했다** — 결함이다. 순위를 내지 않는다 |

질의는 `title + scope + 앞 AC 2건` 이다. 2026-12-22 측정 3 이 잰 바로 그 질의이고,
F040 은 이 질의로 해당 학습을 **1위**에 올렸다 (재현: `docs/measurements/`).
자유 문구로 찾고 싶으면 `learn_recall.py recall "<질의>"`.

> `/project:learn search` 는 **표시·관리용**으로 남는다 (부분문자열 매칭). Feature 를
> 여는 경로의 인출은 위 배선이 맡는다 — 커맨드 문서에 "부르세요" 라고 적는 것은
> 배선이 아니다. `regenerate-index` 가 네 문서에 인용돼 있고 호출이 0건인 전례가 있다.

## 에이전트 추천

선택한 Feature의 상태·특성에 따라:

| 상태/특성 | 추천 에이전트 |
|---|---|
| 설계 문서 없음 + (DB/API/보안/3+ 파일 변경) | Architect 먼저 |
| 설계 완료, 구현 필요 | Developer |
| 구현 완료 (`status: review`) | Reviewer |
| 리뷰 통과 (`status: qa`) | QA |
| 재작업 필요 (NEEDS REVISION) | Developer (재구현) |

## 출력 예시

```
🔄 RESUMING CONTEXT (from .claude/state/checkpoints/20260424-1430-login-api.md)
  제목: login-api-scaffold
  브랜치: feature/F002-login
  Feature: F002 (in-progress)
  마지막 에이전트: developer

📊 LEARNINGS: 12 entries (patterns: 5, pitfalls: 4, architecture: 3)
  최근: jwt-expiry-1h (conf 8/10), bcrypt-salt-env-var (conf 9/10)

▶ 다음 작업: F002 사용자 로그인 (status: review → Reviewer 대기)
  관련 학습 2건 매칭됨 — /project:learn search login

  추천: Reviewer 에이전트 호출
```
