# 🧭 기획용 하네스 (planning-harness)

> 제품 기획 — **PRD · 제품 brief · 요구사항 · 성공지표 · 로드맵** — 을 위한 하네스.
> 개발용 하네스(리포 루트의 `.claude/`)와 **다른 하네스**다. 변형이 아니다.
>
> 설계 결정과 그 근거는 **[ADR-026](../docs/adr/ADR-026-planning-harness.md)**.

이 하네스를 쓰려면 **이 디렉토리에서** Claude Code 를 띄운다:

```bash
cd planning-harness && claude
```

리포 루트에서 띄우면 개발 하네스가 잡힌다 — 커맨드·에이전트 발견 경로가
`$CLAUDE_PROJECT_DIR/.claude/` 라서 그렇다. 두 하네스를 한 세션에서 섞어 쓰지 않는다.

---

## 🤔 개발 하네스와 무엇이 다른가

같은 것은 **규율**이고 다른 것은 **산출물과 게이트**다.

| | 개발 하네스 | 기획 하네스 |
|---|---|---|
| 산출물 | 코드 | **문서** (제품 brief) |
| 원장 | `feature_list.json` | **문서 자신** (별도 JSON 없음) |
| 결정론 게이트 | `unittest` · `lint.py` · `mutation_guard.py` | **`plan_lint.py`** |
| 판정자 rubric | `code-review` · `qa-acceptance` | **`plan-review`** |
| 단일 권한 필드 | `passes` (QA 단독) | **`status: agreed` (사람 단독)** |
| 역할 | planner→architect→developer→reviewer→qa | **product-manager → requirements-analyst** |

문서에는 단위 테스트가 없다. 그래서 "읽어서 알 수 있는 사실" 과 "읽어서는 알 수 없는
사실" 을 가르고, 앞은 검사기가 뒤는 판정자가 본다 — ADR-025 의 관통 원칙
(**강제 지점은 비용이 아니라 관측 수단이 정한다**)을 기획 도메인에 적용한 것이다.

> **개발 단계(설계·구현·검증·배포)는 여기 없다.** 기획이 끝나면 메인 하네스의
> `/project:product-cycle` 이 이어받는다. 기획→개발 변환기를 여기 두지 않는 이유는
> 그 경로가 이미 있고, 두 번째 변환기는 두 SSOT 를 만들기 때문이다 (ADR-026 결정 14).

---

## 🗂️ 디렉토리 구조

```
planning-harness/
├── CLAUDE.md                      # ← 지금 읽는 파일
├── .claude/
│   ├── settings.json              # 권한 경계 (3-A ask / 3-B ask / 3-C deny — 미러 대상)
│   ├── agents/
│   │   ├── product-manager.md     # 문제·사용자·가치·범위 결정
│   │   └── requirements-analyst.md # 요구사항·성공지표·추적성
│   ├── commands/
│   │   └── plan-check.md          # /project:plan-check — 이 하네스의 유일한 커맨드
│   ├── rubrics/
│   │   └── plan-review.md         # 판정자 rubric (검사기가 못 보는 절반)
│   └── bin/
│       └── plan_lint.py           # 결정론 검사기
├── docs/product/
│   ├── README.md                  # 템플릿 + 표식 규약
│   └── <slug>-brief.md            # 산출물
└── tests/
    ├── test_plan_lint.py          # 3층 (기준선 · 결함 도출 · 변이 관측)
    └── fixtures/clean-brief.md    # 기준 문서 (항상 0 BLOCK)
```

---

## ⚡ 빠른 시작

```bash
cd planning-harness

# 1. 무엇을 쓰는지 본다 (목록을 외우지 않는다 — 코드가 출력한다)
python3 .claude/bin/plan_lint.py sections     # 필수 절
python3 .claude/bin/plan_lint.py checkers     # 검사기

# 2. brief 를 만든다 — docs/product/README.md 의 템플릿 또는
#    tests/fixtures/clean-brief.md 를 베껴 시작한다

# 3. 게이트
python3 .claude/bin/plan_lint.py check --strict

# 4. 검사기 자신이 관측되는지
python3 -m unittest discover -s tests
```

에이전트는 직접 부른다 (커맨드로 감싸지 않았다 — 호출처가 한 곳씩이라):

```
Use the product-manager agent to scope <아이디어> for <대상 사용자>
Use the requirements-analyst agent to fill sections 3,4,6 of docs/product/<slug>-brief.md
```

---

## 🔨 주요 명령어

```bash
python3 .claude/bin/plan_lint.py check --strict                          # 게이트 (BLOCK → exit 1)
python3 .claude/bin/plan_lint.py check --target docs/product/x-brief.md  # 한 건만
python3 .claude/bin/plan_lint.py check --only PLAN-MET --verbose         # 검사기 지정
python3 .claude/bin/plan_lint.py sections                                # 필수 절 (도출)
python3 .claude/bin/plan_lint.py checkers                                # 검사기 목록 (도출)
python3 -m unittest discover -s tests                                    # 검사기의 관측
```

---

## 🚦 게이트 출력 읽는 법

```
범위: 문서 1건 · 노드 A2건 / P1건 / R3건 / U1건 · 지표 M2건
0 BLOCK / 0 CONCERN / 0 INFO / <검사기 수만큼> PASS
```

**범위 줄을 먼저 읽는다.** `0 BLOCK` 만 보면 *깨끗하다* 와 *아무것도 안 봤다* 가
똑같이 보인다.

| exit | 뜻 |
|---|---|
| `0` | 검사를 마쳤다 |
| `1` | `--strict` 인데 BLOCK 이 있다 |
| `2` | **판정하지 못했다** — 대상 0건 · 읽을 수 없음 · 모르는 검사기. **통과가 아니다** |

### 공유 공간 — brief 는 **여기 아닌 곳**에 살 수도 있다 (ADR-028)

복합 구성에서는 brief 가 **개발 트리**에 산다. 정하는 것은 `shared-space.json`
한 장이고, 답하는 것은 검사기다 — **경로를 외우지 않는다**:

```bash
python3 .claude/bin/plan_lint.py shared        # brief 가 사는 디렉토리 (stdout 한 줄)
python3 .claude/bin/plan_lint.py writer        # 쓸 수 있는 쪽 (planning | develop)
python3 .claude/bin/plan_lint.py sync-state --fetch   # 내 사본이 원격과 같은가
```

선언이 **없으면** 단독 배치다 — 이 트리의 `docs/product/`. 그것은 fail-open 이
아니다(공유할 상대가 없으면 갈릴 수 없다). **fail-closed 가 걸리는 곳은 선언이
있는데 해소되지 않을 때**다: 선언이 둘 · JSON 깨짐 · `writer` 가 모르는 값 ·
가리키는 곳이 없음 · 공유 공간 **밖**에 brief 가 남음 — 전부 거부한다.

| 코드 | `targets` | `sync-state` |
|---|---|---|
| 0 | 문서 있다 | 원격과 같다 |
| 1 | **배치 결함** | **뒤처졌다 — 멈춘다** |
| 2 | 문서 없다 (정상) | 확인 불가 (오프라인·upstream 없음) |

배치 결함을 2 로 내면 부르는 쪽의 '문서 없음 — 정상' 분기로 흘러들어 **조용히
통과**한다. 기획·개발이 다른 PC 에서 돌 때 이것이 실제로 벌어졌다 — 원격에
brief 가 있는데 당겨 받지 않은 사본의 `targets` 가 2 를 냈다.

### fail-closed 가 이 하네스의 중심이다

문서가 원장이 되면 JSON 파서가 공짜로 주던 둘을 잃는다 — **키 유일성**과
**'읽었다' 의 보장**. `json.load` 는 실패하면 예외를 던지지만 정규식은 **0건을
돌려준다**. 그래서 `PLAN-PARSE` 와 `PLAN-ID` 가 그 둘을 떠안는다:

- 요구사항 절이 있는데 `### R1 — ` 을 0 건 읽었으면 **BLOCK** (요구사항이 없는
  문서가 아니라 **우리가 못 읽은 문서**다)
- `status` 가 모르는 값이면 가장 느슨한 `draft` 로 때우지 않고 **BLOCK**
- 같은 ID 가 두 번이면 **BLOCK** (접으면 둘째가 조용히 사라진다)

구별하지 않으면 뒤의 검사기가 한꺼번에 공회전한다 — TRACE 는 고아 0건으로,
SCOPE 는 교집합 ∅ 로, MET 은 대상 0 으로 전부 초록이 된다.

---

## 🤖 Autonomous Mode — 승인 경계 셋

개발 하네스와 **같은 경계**를 쓴다. 하네스 종류와 무관한 사용자 지시이기 때문이다.

| 경계 | 대상 | 이 하네스에서의 강제 |
|---|---|---|
| **3-A 삭제** | `rm`/`rmdir`/`unlink`/`shred`/`git clean`/`trash`/`find … -delete` | `permissions.ask` (선언) |
| **3-B PR** | `gh pr create` / `gh pr merge` | `permissions.ask` (선언) |
| **3-C Atlassian** | 커넥터 **전체** (변경·조회 가리지 않고) | **`permissions.deny` — 전면 거부** |

그 밖(파일 편집·커밋·`git push`·테스트·검사기)은 **승인 없이 자율 진행**한다.

### 변경 도구 이름을 열거하지 않는 이유

전 판은 `createConfluencePage` 식으로 **이름을 열거**했다. 그 목록은 메인 하네스의
훅 정규식·vela `settings.json` 에 이은 **셋째 사본**이었고, 셋을 맞추는 검사기는
어디에도 없었다. 더 나쁜 것은 "새 도구가 생기면 어떻게 되는가" 의 답이 사본마다
달랐다는 것이다 — 메인 훅은 정규식이라 자동으로 잡지만, 열거는 **조용히 빠진다**.

그래서 열거를 없애고 **커넥터 전체**를 거부한다. 새 도구도 같은 날부터 막힌다.
조회까지 막히는 것은 감수한다 — 이 하네스는 Atlassian 을 읽지도 쓰지도 않고,
Codex 포트는 아예 **MCP 서버를 등록하지 않는다**. 두 포트가 같은 폭으로 막는
상태를 메인 리포의 `tests/test_planning_openai_port.py` 가 지킨다.

### 3-C 를 ask 가 아니라 deny 로 둔 이유

3-C 철칙은 "**허락한 대상에만 쓴다**" 이고, 그것을 지탱하는 것은 `permissions.ask`
가 아니라 **대상 허용 목록**(`atlassian-targets.json`)과 그것을 강제하는 PreToolUse
훅이다. `ask` 는 호출마다 사람에게 묻지만 **대상을 제한하지 못한다** — 긴 자율 작업
끝의 승인 피로 한 번이면 엉뚱한 스페이스에 발행되고, 되돌려도 알림·이력은 남는다.

v0.1 에는 그 apparatus 가 없다. 그래서 `ask` 로 반쪽만 막는 대신 **전면 거부**한다.
기획 산출물을 Confluence 에 발행할 일이 생기면 그 apparatus 를 갖춘 **vela 계열
하네스에서** 한다 — 여기에 사본을 만들지 않는다.

### 훅이 없다는 것

메인 하네스의 `pre-bash-auto-boundary-check.sh`(2차 패턴 매칭)를 **복사하지 않았다** —
사본이 둘이면 갈린다. 그 대가로 선언 규칙이 못 잡는 삭제 경로가 남는다:

- 복합 명령 — `rm old.md ; mkdir new` 는 패턴 매칭을 빠져나간다
- 스크립트 내부 삭제 — `python3 -c "Path(...).unlink()"`

**에이전트가 행동 규칙으로 막는다**: 삭제 전 확인하고, 삭제가 필요하면 **새 디렉토리를
쓰는 쪽을 먼저 검토**한다.

---

## 🪢 메인 거버넌스와의 경계

`planning-harness/` 는 리포 루트의 **여섯째 최상위 디렉토리**다. 메인 `lint.py` 는 이
디렉토리의 **문서 내용을 판정하지 않는다** — `mirror-files` 는 `.claude/` 상대 경로만
내고, `check_ssot` 의 비교 쌍은 `.claude/` 와 `docs/adr/` 둘뿐이다.

**`check_content_overlay` 도 보지 않는다** (ADR-026 결정 19-bis). 결정 19 까지는
사본이 넷(메인 + 활성 3 변형)이고 전부 변형 루트 안이라 '사본이 둘 이상인 파일'
조건을 만족했다. 사본을 템플릿 루트 한 벌로 줄이면서 그 경로가 끊겼다 — 템플릿
루트는 어느 변형 루트에도 속하지 않고, 메인에서 본 `src/harness_template/` 는
중첩 리포라 `git ls-files` 에 잡히지 않는다. 남은 메인 한 벌은 사본이 하나라
비교 대상이 아니다.

그래서 **가드를 검사기에서 테스트로 옮겼다**: `tests/test_planning_mirror.py`
(메인 리포). 이것은 "문서가 정합한가" 가 아니라 "사본이 같은가" 이고, 둘은 다른
사실이다.

그래서 **경계를 숨기지 않고 적는다**:

| 누가 | 무엇을 보는가 |
|---|---|
| 메인 `lint.py` | 이 디렉토리가 **거버넌스 그래프에 연결돼 있는가** — `feature_list.json` 의 Feature(LINT-FL/AC/STALE)와 `docs/adr/ADR-026`(LINT-ADR). **사본 동일성은 더 이상 보지 않는다** |
| 메인 `tests/test_planning_mirror.py` | **메인 ↔ 템플릿 2 사본이 같은가** — 누락·잉여·불일치를 양방향으로 |
| `plan_lint.py` + `tests/` | 그 안의 **문서가 정합한가** (PLAN-\*) |

> **배포**: 이 하네스는 `src/harness_template/planning-harness/` 에 **한 벌**로
> 실려 나간다 (ADR-026 결정 19-bis). 다운스트림은 변형 디렉토리와 이 디렉토리를
> **각각** 가져간다. 고칠 때는 **2 사본을 같은 커밋에서** 맞춘다 — 잊으면
> `test_planning_mirror` 가 막는다 (`lint --strict` 가 아니다).

> ### ⚠️ 검사기를 고치면 **사본이 셋**이다 (ADR-026 결정 23)
>
> 같은 하네스의 **Codex 포트**가 `src/harness_template/planning-harness-openai/` 에
> 있다. 산문은 호스트 기제가 달라 다시 썼지만, 아래 셋은 **바이트 동일**이다:
>
> | 파일 | 사본 |
> |---|---|
> | `.claude/bin/plan_lint.py` | 메인 · 템플릿 · 포트(`.codex/bin/`) |
> | `tests/test_plan_lint.py` | 메인 · 템플릿 · 포트 |
> | `tests/fixtures/clean-brief.md` | 메인 · 템플릿 · 포트 |
>
> 갈라 놓으면 **변이 관측이 한쪽에서만 돈다** — 돌지 않는 쪽은 BLOCK 판정이 꺼져
> 있어도 아무도 모른다. 메인 리포의 `tests/test_planning_openai_port.py` 가 해시로
> 강제하고, 산문은 **양방향 대응표**로 묶는다 (한쪽에 파일이 생기면 표가 먼저 틀린다).
>
> 검사기가 호스트 중립일 수 있는 이유: 루트를 `parents[2]` 로 잡고, 설정 디렉토리를
> `_config_dir` 로 **도출**한다 (점으로 시작하고 `bin/plan_lint.py` 를 품은 디렉토리 —
> 0 개나 2 개면 즉시 실패). 그래서 **경로 리터럴을 새로 심지 않는다.**

섞지 않는 이유: 기획 검사기(PLAN-\*)를 메인 `lint.py` 에 넣으면, **기획 문서가 없는
배치에서 그 검사기가 '대상 없음' 경로를 일상적으로 지난다** — fail-open 구조를 새로
하나 더 만든다. 실제로 변형들은 `plan_lint.py` 를 갖되 brief 는 **0건**으로 받는다
(`docs/product/` 에 템플릿 README 만 간다). 그 배치에서 `targets` 는 exit 2 를 내고
handoff 는 건너뛴다 — 그것이 설계된 경로이고, 같은 상황을 메인 `lint.py` 안에서
만들면 초록으로 보인다는 것이 차이다.

> **이 경계가 곧 위험이다.** 아무도 안 보는 디렉토리는 `docs/index.md` 처럼 조용히
> 낡는다(2026-05-21 이후 미갱신 — ADR 4건 수록 / 실제 24건). 그래서 Feature 등재와
> ADR 연결을 **배선으로** 두고, 메인 `/project:handoff` 의 게이트 블록이 이 하네스의
> 문서가 있을 때 `plan_lint --strict` 를 **조건부로 부른다**. 문서에 "부르세요" 라고
> 적는 것은 배선이 아니다.

---

## 📏 작성 규율

### 문서에 리터럴을 적지 않는다
검사기 개수·필수 절 목록·규칙 번호 범위를 문면에 적지 않는다. **세는 명령**으로 쓴다
(`plan_lint.py checkers` / `sections`). 적어 둔 숫자는 반드시 낡는다.

### 모르면 모른다고 적는다
근거 없는 수치를 현재값에 적느니 `미측정` + 가정(A)이 낫다. `미측정` 은 검사기가
보고 판정자에게 넘기지만, **지어낸 수치는 아무도 못 잡는다**.

### 검사기를 고쳐서 BLOCK 을 없애지 않는다
BLOCK 이 나면 **문서를 고친다**. 검사기가 틀렸다고 판단되면 `tests/test_plan_lint.py`
의 `DEFECTS` 에 **반례를 먼저 더하고** 그 다음에 검사기를 고친다. 순서를 뒤집으면
고친 것을 아무도 지켜 주지 않는다.

### 집행 지점은 전수로
요구사항·지표를 바꿨으면 그것을 인용하는 **모든 자리**를 함께 고친다 —
`grep -n "\[R1\]" docs/product/*.md`. 기획 문서에서 가장 흔한 결함이 "요구사항 표만
고치고 범위 절·로드맵·가치 가설은 안 고침" 이다.

---

## 🧩 v0.1 이 하지 않는 것

정직하게 적는다 — 선언만 하고 짓지 않으면 rubric 이 없는 게이트를 믿는다.

| 안 하는 것 | 왜 |
|---|---|
| `verify_loop` 기록 | `plan-lint` 는 미등록 grader 다. 등재하려면 메인의 loop 오버레이를 건드려야 해 격리가 깨진다. 재시도 유계화가 **실제로** 필요해지면 그때 (ADR-026 결정 10) |
| 기획→`feature_list.json` 변환 | 메인 `/project:product-cycle` 이 이미 하는 일. 둘째 변환기는 두 SSOT 를 만든다 (결정 14) |
| 기획 사이클 커맨드 | `product-cycle --from=plan --to=plan` 과 중복. 커맨드 서브디렉토리는 `render_commands` 의 비재귀 glob 에서 소실되기도 한다 (결정 11) |
| 외부 발행 (Confluence) | 대상 허용 목록 apparatus 가 없다. vela 계열에서 한다 |
| 사업·제안 기획 / 화면 기획 | 범위 밖 — 역할·산출물·rubric 이 통째로 다르다 |
| 전용 훅 | 사본이 둘이면 갈린다. 위 "훅이 없다는 것" 참조 |

---

## 🔗 참고

- [ADR-026 — 기획용 하네스](../docs/adr/ADR-026-planning-harness.md)
- [ADR-025 — 관측의 접지와 게이트 배선](../docs/adr/ADR-025-observation-grounding-and-gate-wiring.md)
- [개발 하네스 가이드](../CLAUDE.md)
- `.claude/rubrics/plan-review.md` — 판정자 rubric
- `docs/product/README.md` — 템플릿 + 표식 규약
