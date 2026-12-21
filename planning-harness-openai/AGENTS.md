# 🧭 기획용 하네스 — Codex 포트 (planning-harness-openai)

> 제품 기획 — **PRD · 제품 brief · 요구사항 · 성공지표 · 로드맵** — 을 위한 하네스의
> **OpenAI Codex 포트**. Claude Code 판은 `planning-harness/` 이고, 설계 결정과 그
> 근거는 그쪽과 **같은 ADR** 에 있다: **ADR-026**.
>
> 이 파일은 Codex 가 프로젝트에 진입할 때 읽는 최상위 지침서다.

이 하네스를 쓰려면 **이 디렉토리에서** Codex 를 띄운다:

```bash
cd planning-harness-openai && codex
```

Codex 는 `.agents/skills` 를 **현재 디렉토리에서 리포 루트까지 거슬러** 훑는다.
여기서 띄우면 `$CWD/.agents/skills` 가 바로 걸린다. 포트를 리포 루트에 통째로
풀었다면 루트에서 띄워도 같다.

> **AGENTS.md 는 교체가 아니라 누적이다.** Codex 는 git 루트부터 현재 디렉토리까지
> 내려오며 `AGENTS.md` 를 **이어 붙인다**. 상위 리포에 개발용 `AGENTS.md` 가 있으면
> 그것과 이 파일이 **함께** 적용된다 — Claude Code 판이 "리포 루트에서 띄우면 개발
> 하네스가 잡힌다" 고 경고하는 자리와 **모양이 다르다**. 섞이면 곤란한 규칙(산출물·
> 원장·게이트)이 상위에 있으면, 포트를 독립 리포로 떼거나 상위 `AGENTS.md` 에서
> 기획 세션을 예외로 적는다.

---

## 🤔 개발 하네스와 무엇이 다른가

같은 것은 **규율**이고 다른 것은 **산출물과 게이트**다.

| | 개발 하네스 | 기획 하네스 |
|---|---|---|
| 산출물 | 코드 | **문서** (제품 brief) |
| 원장 | `feature_list.json` | **문서 자신** (별도 JSON 없음) |
| 결정론 게이트 | 테스트 · 린터 | **`plan_lint.py`** |
| 판정자 rubric | 코드 리뷰 · 인수 | **`plan-review`** |
| 단일 권한 필드 | 완료 마킹 | **`status: agreed` (사람 단독)** |
| 역할 | 기획→설계→구현→리뷰→QA | **product-manager → requirements-analyst** |

문서에는 단위 테스트가 없다. 그래서 "읽어서 알 수 있는 사실" 과 "읽어서는 알 수 없는
사실" 을 가르고, 앞은 검사기가 뒤는 판정자가 본다 — ADR-025 의 관통 원칙
(**강제 지점은 비용이 아니라 관측 수단이 정한다**)을 기획 도메인에 적용한 것이다.

> **개발 단계(설계·구현·검증·배포)는 여기 없다.** 기획이 끝나면 개발 하네스가
> 이어받는다. 기획→개발 변환기를 여기 두지 않는 이유는 두 번째 변환기가 두 SSOT 를
> 만들기 때문이다 (ADR-026 결정 14).

---

## 🗂️ 디렉토리 구조

```
planning-harness-openai/
├── AGENTS.md                           # ← 지금 읽는 파일 (Codex 루트 지침)
├── .codex/
│   ├── config.toml                     # 샌드박스·승인 경계 (신뢰한 프로젝트에서만 적재)
│   ├── bin/
│   │   └── plan_lint.py                # 결정론 검사기 — Claude 판과 **바이트 동일**
│   └── rubrics/
│       └── plan-review.md              # 판정자 rubric (검사기가 못 보는 절반)
├── .agents/skills/                     # Codex 가 훑는 리포 레벨 스킬
│   ├── product-manager/SKILL.md        #   문제·사용자·가치·범위 결정
│   ├── requirements-analyst/SKILL.md   #   요구사항·성공지표·추적성
│   └── plan-check/SKILL.md             #   결정론 게이트 실행
├── docs/product/
│   ├── README.md                       # 템플릿 + 표식 규약
│   └── <slug>-brief.md                 # 산출물
└── tests/
    ├── test_plan_lint.py               # 3층 — Claude 판과 **바이트 동일**
    └── fixtures/clean-brief.md          # 기준 문서 (항상 0 BLOCK)
```

---

## ⚡ 빠른 시작

```bash
cd planning-harness-openai

# 1. 무엇을 쓰는지 본다 (목록을 외우지 않는다 — 코드가 출력한다)
python3 .codex/bin/plan_lint.py sections     # 필수 절
python3 .codex/bin/plan_lint.py checkers     # 검사기

# 2. brief 를 만든다 — docs/product/README.md 의 템플릿 또는
#    tests/fixtures/clean-brief.md 를 베껴 시작한다

# 3. 게이트
python3 .codex/bin/plan_lint.py check --strict

# 4. 검사기 자신이 관측되는지
python3 -m unittest discover -s tests
```

역할은 **스킬로 전환**한다:

```
$product-manager        이 아이디어를 <대상 사용자> 기준으로 범위까지 잡아 줘
$requirements-analyst   docs/product/<slug>-brief.md 의 3·4·6절을 채워 줘
$plan-check             게이트를 돌려 줘
```

`$` 없이 평문으로 말해도 Codex 가 스킬 설명과 맞으면 알아서 집는다. 명시적으로
부르고 싶으면 `$이름`, 목록은 `/skills`.

---

## 🔨 주요 명령어

```bash
python3 .codex/bin/plan_lint.py check --strict                          # 게이트 (BLOCK → exit 1)
python3 .codex/bin/plan_lint.py check --target docs/product/x-brief.md  # 한 건만
python3 .codex/bin/plan_lint.py check --only PLAN-MET --verbose         # 검사기 지정
python3 .codex/bin/plan_lint.py sections                                # 필수 절 (도출)
python3 .codex/bin/plan_lint.py checkers                                # 검사기 목록 (도출)
python3 .codex/bin/plan_lint.py targets                                 # 검사 대상 (없으면 exit 2)
python3 -m unittest discover -s tests                                   # 검사기의 관측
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

## 🤖 승인 경계 셋 — Codex 에서는 이렇게 걸린다

경계 자체는 Claude Code 판과 **같다**. 하네스 종류나 호스트와 무관한 사용자
지시이기 때문이다. 다른 것은 **무엇이 그것을 강제하는가** 다.

| 경계 | 대상 | Claude Code 판 | **이 포트** |
|---|---|---|---|
| **3-A 삭제** | `rm`/`rmdir`/`unlink`/`shred`/`git clean`/`trash`/`find … -delete` | `permissions.ask` (선언) | **샌드박스 + 행동 규칙** |
| **3-B PR** | `gh pr create` / `gh pr merge` | `permissions.ask` (선언) | **네트워크 부재 → 승인** |
| **3-C Atlassian** | 커넥터 **전체** | `permissions.deny` (커넥터 단위) | **커넥터 미등록** |

그 밖(파일 편집·커밋·테스트·검사기)은 **승인 없이 자율 진행**한다.

### 3-A — 샌드박스는 더 넓게, 대신 안쪽은 못 막는다

`sandbox_mode = "workspace-write"` 는 **워크스페이스 밖 쓰기를 통째로** 막는다.
`rm -rf ~` 류는 명령 이름을 보지 않고 막히므로, 패턴 매칭을 빠져나가는 복합
명령(`rm old.md ; mkdir new`)이나 스크립트 내부 삭제(`Path(...).unlink()`)까지
함께 걸린다 — 이 점에서는 선언 규칙보다 **넓다**.

대신 **워크스페이스 안의 삭제는 막지 못한다.** Codex 에 "이 명령 이름이면 묻는다"
를 적는 자리가 없기 때문이다. 그래서 그 절반은 **행동 규칙**이다:

> **삭제 전 확인한다.** 삭제가 필요하면 **새 디렉토리를 쓰는 쪽을 먼저 검토**한다.

규칙을 적어 두는 것은 강제가 아니다. 그래서 여기 적는 것이 전부라는 것도 적는다 —
이 포트에서 3-A 의 안쪽 절반은 **보장이 아니라 규율**이다.

### 3-B — 네트워크가 없다는 사실에 기댄다

`workspace-write` 는 기본적으로 네트워크가 없다. `gh pr create` 는 그래서 그냥은
나가지 못하고 `approval_policy = "on-request"` 가 승인을 묻는다. 경계가 **명령
이름이 아니라 외부 발신 여부**로 그어진다는 뜻이고, PR 생성이 막히는 이유가
"PR 이라서" 가 아니라 "밖으로 나가서" 다.

> 네트워크를 켜면 이 경계가 함께 사라진다. 켜야 한다면 그때 3-B 를 무엇이 대신
> 지킬지를 먼저 정한다.

### 3-C — 없는 도구는 부를 수 없다

여기는 **MCP 서버를 안 붙인다**. Codex 설정에 도구 단위 거부가 있는지 우리는
확인하지 못했고, 확인 못 한 기제로 막는 시늉을 하느니 붙이지 않는 쪽이 정직하다.

Claude Code 판도 **같은 폭**이다 — 변경 도구를 이름마다 적지 않고 커넥터 전체를
`permissions.deny` 한다. 전 판은 이름을 열거했는데, 그것은 메인 하네스의 훅
정규식·vela settings 에 이은 **셋째 사본**이었고 "새 도구가 생기면 어떻게 되는가"
의 답이 서로 달랐다 — 정규식은 자동으로 잡고 열거는 **조용히 빠진다**. 열거를
없애면 그 질문의 답이 양쪽에서 같아진다: **새 도구도 같은 날부터 막힌다.**
(두 포트가 같은 폭을 유지하는지는 메인 리포의 `tests/test_planning_openai_port.py`
가 지킨다.)

3-C 철칙은 "**허락한 대상에만 쓴다**" 이고, 그것을 지탱하는 것은 호출마다 묻는
승인이 아니라 **대상 허용 목록**과 그것을 강제하는 훅이다. 그 apparatus 는 v0.1 에
없다. 기획 산출물을 Confluence 에 발행할 일이 생기면 그 apparatus 를 갖춘
**vela 계열 하네스에서** 한다 — 여기에 사본을 만들지 않는다.

### 설정은 신뢰해야 걸린다

`.codex/config.toml` 은 **프로젝트를 신뢰(trust)해야** 적재된다. 신뢰 전에는 위
경계가 하나도 걸리지 않는다. 그래서 같은 경계를 이 문서에도 적었다 — 설정 한쪽만
믿으면 꺼져 있는 줄 모르는 구간이 생긴다.

---

## 🪢 게이트가 **자동으로** 불리지 않는다 — 이 포트의 가장 큰 구멍

Claude Code 판에서는 메인 하네스의 세션 인계 절차가 기획 문서가 있을 때
`plan_lint --strict` 를 **조건부로 부른다**. 문서를 고치는 커밋이 기획 흐름을 타지
않을 때가 있고, 인계가 그 구간을 지나는 유일한 공통 경로이기 때문이다.

**이 포트에는 그 배선이 없다.** 대응하는 Codex 개발 하네스가 없고, 있던 것이 서
있던 기제(`.codex/prompts/`)는 폐기됐다. 그래서 여기서 게이트는 **사람이 부르거나**
`plan-check` 스킬이 설명과 맞아 **암묵 호출될 때** 돈다. 둘 다 배선이 아니다.

> ### 복합 구성이면 절반은 닫힌다 (ADR-026 결정 24)
>
> 이 포트를 **Claude Code 개발 하네스와 한 리포에** 두면(`composite/setup.sh`),
> 개발 세션의 인계가 이 검사기를 부른다. 그 블록은 디렉토리 이름도 호스트도 적지
> 않고 **최상위 디렉토리 아래 점-디렉토리의 `bin/plan_lint.py`** 를 찾으므로,
> Claude Code 판이든 이 Codex 판이든 똑같이 걸린다.
>
> **절반인 이유**: 그것은 *개발* 세션을 닫을 때 도는 것이다. 기획만 하고 개발
> 세션을 한 번도 열지 않으면 여전히 안 돈다. 그 구간은 아래 수동 호출과 CI 가 맡는다.

> 문서에 "부르세요" 라고 적는 것은 배선이 아니다 — 이 리포에는 네 문서에 인용돼
> 있고 호출은 0건이라 산출물이 6개월 낡은 전례가 있다 (ADR-026 결정 12). 그래서
> 이 구멍을 **숨기지 않고 적는다.** 커밋 전에 아래를 직접 돌린다:

```bash
python3 .codex/bin/plan_lint.py check --strict
python3 -m unittest discover -s tests
```

다운스트림이 CI 를 붙일 수 있으면 거기가 이 포트의 진짜 배선 자리다.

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

> 다만 이 포트에서 검사기를 고칠 일은 **없어야 한다** — 아래 "사본 계약" 참조.

### 집행 지점은 전수로
요구사항·지표를 바꿨으면 그것을 인용하는 **모든 자리**를 함께 고친다 —
`grep -n "\[R1\]" docs/product/*.md`. 기획 문서에서 가장 흔한 결함이 "요구사항 표만
고치고 범위 절·로드맵·가치 가설은 안 고침" 이다.

---

## 🔗 사본 계약 — 검사기는 고치지 않는다

`plan_lint.py` · `tests/test_plan_lint.py` · `tests/fixtures/clean-brief.md` 는
Claude Code 판과 **바이트 동일**이다. 우연이 아니라 계약이고, 상위 리포의 테스트가
그것을 강제한다.

| 파일 | 이 포트에서 |
|---|---|
| `.codex/bin/plan_lint.py` | **고치지 않는다** — 고쳐야 하면 `planning-harness/` 쪽을 고치고 양쪽을 같은 커밋에서 맞춘다 |
| `tests/test_plan_lint.py` | 위와 같다 |
| `tests/fixtures/clean-brief.md` | 위와 같다 |
| 그 밖(이 문서 · 스킬 · rubric · 템플릿) | 포트마다 다르다 — Codex 의 기제에 맞춰 **다시 쓴 것**이다 |

검사기가 호스트 중립일 수 있는 이유는 루트를 `parents[2]` 로 잡고, 설정 디렉토리
이름을 **도출**하기 때문이다 (`.claude/` 든 `.codex/` 든 `bin/plan_lint.py` 를 품은
점-디렉토리를 찾는다). 그래서 포트가 늘어도 검사기는 한 벌로 남는다.

사본을 갈라 놓으면 **한쪽의 관측이 사라진다** — 변이 관측이 한쪽에서만 돌고,
돌지 않는 쪽은 BLOCK 판정이 꺼져 있어도 아무도 모른다.

---

## 🧩 v0.1 이 하지 않는 것

정직하게 적는다 — 선언만 하고 짓지 않으면 rubric 이 없는 게이트를 믿는다.

| 안 하는 것 | 왜 |
|---|---|
| **Codex 세션**에서의 게이트 자동 호출 | 대응하는 Codex 개발 하네스가 없다. Claude Code 개발 하네스와 복합 구성이면 **개발 세션 인계가** 부른다 — 위 "가장 큰 구멍" 참조 |
| 3-A 안쪽 삭제 차단 | Codex 에 명령 이름 기반 승인 규칙 자리가 없다. 행동 규칙으로만 막는다 |
| 기획→개발 원장 변환 | 개발 하네스가 이미 하는 일. 둘째 변환기는 두 SSOT 를 만든다 (ADR-026 결정 14) |
| 외부 발행 (Confluence) | 대상 허용 목록 apparatus 가 없다. vela 계열에서 한다 |
| 사업·제안 기획 / 화면 기획 | 범위 밖 — 역할·산출물·rubric 이 통째로 다르다 |
| 전용 훅·스크립트 | Codex 에 훅이 없고, 사본이 둘이면 갈린다 |

---

## 🔗 참고

- `ADR-026` — 기획용 하네스 (Claude Code 판 리포의 `docs/adr/`)
- `.codex/rubrics/plan-review.md` — 판정자 rubric
- `docs/product/README.md` — 템플릿 + 표식 규약
- [Codex — AGENTS.md 와 설정](https://developers.openai.com/codex/config-reference)
- [Codex — 스킬 만들기](https://developers.openai.com/codex/build-skills)
