# /project:verify-loop — Loop 2 검증 루프 (claude.loope 전용)

LangChain "loop engineering" 의 **Loop 2(Verification Loop)** 를 하네스에 이식한 정형화 도구.
"Agent runs → output scored against a rubric → retried with feedback" 를 상태로 추적한다.

**loop 오버레이 보유 변형 전용** — 메인 하네스 + `lint.py` 의 `_VARIANTS_WITH_LOOP` 에 등재된 변형. (ADR-014 / ADR-017 loope 계보 승격 / ADR-023 vela). 나머지 변형엔 `verify_loop.py` / rubrics 가 없어 미인식.
**수를 적지 않는다** — `python3 -c "import re,pathlib; print(re.search(r'_VARIANTS_WITH_LOOP = (\[[^]]*\])', pathlib.Path('.claude/bin/lint.py').read_text()).group(1))"` 로 센다. 전 판은 "7 변형" 이라 적었는데 F048/ADR-029 변형 축소 뒤 **낡은 수**였다.

> 하네스는 이미 Reviewer→NEEDS REVISION→재시도 + 3회 에스컬레이션 규칙을 갖고 있었으나,
> **rubric 이 암묵적이고 재시도 상태가 코드화되지 않았다.** 이 도구가 그 둘을 명시적·유계로 만든다.
> (프레임워크를 새로 짓지 않음 — 이미 도는 루프를 bounded 하게: Karpathy 단순성.)

## 사용법

```bash
python3 .claude/bin/verify_loop.py start <F> --rubric code-review    # 루프 개시
python3 .claude/bin/verify_loop.py record <F> --grader lint --verdict pass
python3 .claude/bin/verify_loop.py record <F> --grader reviewer --verdict revision --must 1 --should 2 --notes "docstring 누락"
python3 .claude/bin/verify_loop.py record <F> --grader reviewer --verdict revision \
    --must 1 --should 1 \
    --item "MUST-1: <어디가 왜 문제이고 무엇을 고쳐야 하는지>" \
    --item "SHOULD-1: <같은 형식으로 1건씩>"          # 항목 본문 보존 — 절단되지 않는다
python3 .claude/bin/verify_loop.py record <F> --grader reviewer --verdict pass
python3 .claude/bin/verify_loop.py record <F> --grader architect --verdict pass --notes "<결정>"  # 에스컬레이션 해제
python3 .claude/bin/verify_loop.py status <F>                        # 루프 상태·이력
python3 .claude/bin/verify_loop.py list                             # 진행중/완료 루프
python3 .claude/bin/verify_loop.py rubric [<name>]                  # rubric 표시/목록
python3 .claude/bin/verify_loop.py self                             # 점검
```

## grader 종류 (LangChain 차용)

| 종류 | grader | 특성 |
|---|---|---|
| **결정론(deterministic)** | lint · design-review · qa-browser · test | 프로그램이 pass/fail — 빠르고 값쌈 |
| **judge (LLM-as-judge)** | reviewer · qa | 에이전트가 rubric 으로 판단. **판정은 이쪽만** 낸다 |
| **에스컬레이션 처리자** | architect | 재검토를 수행하고 예산을 갱신한다. 루프를 닫지는 못한다 |

→ 권장 순서: **결정론 grader 먼저 → judge 나중** (값싼 실패를 앞에서 걸러 judge 비용 절감).
단, 먼저 돌리든 나중에 기록하든 **결론은 같다** — 게이트 결과는 순서가 아니라 grader 별
마지막 verdict 로 집계되기 때문이다 (아래).

## 상태는 전이하지 않고 **파생**한다 (ADR-024)

`status` 는 저장된 값이 아니라 `attempts` 이력의 **순수 함수**다. 독립인 세 차원을 각각
전체 이력에서 집계한다:

| 차원 | 파생식 |
|---|---|
| **판정** | 마지막 판정 이벤트 — judge(reviewer·qa) 전부 + architect 의 `fail`(설계 거부) |
| **게이트** | 결정론 grader **별 마지막** verdict. `pass` 가 아닌 것이 하나라도 있으면 broken |
| **예산** | **마지막 architect 이벤트 이후**의 judge `revision` 수 (임계 3회) |

```
failed     ← 판정 == fail
passed     ← 판정 == pass  그리고  broken 없음  그리고  예산 미소진
escalated  ← 예산 소진
in-loop    ← 그 외
```

요약 필드(`status`/`revision_count`/`budget_exhausted`/`gates_passed`/`gates_broken`)는
저장되지만 **신뢰되지 않는다** — `verify_loop.py` 를 거쳐 읽을 때마다 이력에서 다시
계산하므로 상태 파일을 손으로 고쳐도 다음 `record` 가 바로잡는다. (상태 파일을 직접
`json.load` 하는 소비자는 저장값을 그대로 믿는다 — ADR-024 결정 9.)

**`status` 는 표시용이다.** 동작을 바꾸는 코드는 `status` 를 비교하지 않고 차원 필드를
읽는다 — 예산은 `budget_exhausted`, 게이트는 `gates_broken` (ADR-024 결정 8). 라벨은
`failed` 를 `escalated` 보다 앞서 분류하므로, 라벨로 분기하면 예산이 소진돼도 마지막
판정이 `fail` 인 루프에서 발화하지 않는다.

### 이력 → 상태 (각 행을 테스트가 실제로 실행해 대조한다)

| 이력 | 상태 | 왜 |
|---|---|---|
| `test:pass` → `lint:pass` → `mutation:pass` → `reviewer:pass` | `passed` | 판정 pass · **필수 게이트 기록 있음** · 예산 여유 |
| `lint:pass` | `in-loop` | 게이트 하나 통과는 판정이 아니다 |
| `lint:fail` → `reviewer:pass` | `in-loop` | 게이트가 깨져 있다 |
| `reviewer:pass` → `lint:fail` | `in-loop` | 위와 **같은 결론** — 순서 의존 없음 |
| `lint:fail` → `lint:pass` → `test:pass` → `mutation:pass` → `reviewer:pass` | `passed` | 게이트는 그 grader 의 **마지막** verdict 만 본다 |
| `reviewer:fail` | `failed` | judge 의 설계 거부 |
| `reviewer:pass` → `qa:revision` | `in-loop` | 판정은 **마지막** judge 이벤트 — 뒤의 revision 이 앞의 pass 를 지운다 (Reviewer→QA 사슬의 기본 재오픈 경로) |
| `reviewer:fail` → `test:pass` → `lint:pass` → `mutation:pass` → `reviewer:pass` | `passed` | 같은 이유로 **반대 방향**도 성립 — 거부가 영구 낙인이 아니다 |
| `reviewer:revision` ×3 → `qa:fail` | `failed` | 설계 거부가 에스컬레이션보다 **먼저** — 예산이 소진돼도 판정이 `fail` 이면 REJECTED 다 |
| `reviewer:fail` → `lint:pass` | `failed` | 게이트 통과가 판정을 지우지 않는다 |
| `reviewer:revision` ×3 | `escalated` | 예산 소진 |
| `test:revision` ×3 | `in-loop` | 결정론 재작업은 judge 예산을 쓰지 않는다 |
| `reviewer:revision` ×3 → `architect:pass` | `in-loop` | architect 재검토가 예산을 갱신 |
| `reviewer:revision` ×3 → `architect:pass` → `reviewer:revision` ×2 → `test:pass` → `lint:pass` → `mutation:pass` → `reviewer:pass` | `passed` | 갱신 뒤 예산은 다시 3회 |
| `architect:fail` | `failed` | 설계자의 설계 거부 (architect 의 고유 권한) |

> **표의 모든 행이 judge `pass` 앞에 `test`·`lint`·`mutation` 을 깔고 있는 이유** (F042 AC7):
> judge 의 `pass` 는 루프를 **닫는다**. 그런데 `_derive` 는 기록되지 않은 게이트를
> `gates` 에 담지 않으므로, 안 돌린 게이트가 `gates_broken` 이 비는 것으로 나타나
> **'통과' 로 읽혔다** — 실측(2026-11-24) 루프 15 중 `passed` 10, 그 중 결정론 기록이
> **0건인 것이 8**. 그래서 `record` 가 필수 게이트 기록 없는 judge `pass` 를 **exit 1
> 로 거부**한다. 표에 그 행이 없는 것은 그 이력이 더 이상 **만들어지지 않기** 때문이다.
>
> 필수는 **항상 돌릴 수 있는 셋**뿐이다. `design-review`·`qa-browser` 는 CLAUDE.md 의
> 호출 기준대로 조건부로 남는다 — UI·IA 변경이 없으면 안 부르는 것이 맞다.
>
> 묻는 것은 **기록의 유무**이지 판정이 아니다. 게이트가 `revision` 으로 기록돼 있어도
> `record` 는 받고, 그 다음은 `gates_broken` 이 본다. 그리고 정직하게: 이 도구는 아무것도
> **실행하지 않는다**. 기록은 측정이 아니라 **주장**이고, 거짓 기록은 막지 못한다 —
> 바뀐 것은 조용한 누락이 **보이는 주장**이 된 것뿐이다.

## 건수와 **항목 본문**은 다른 것이다 (F034)

`--must 3 --should 6` 은 **몇 건인지**만 남긴다. 무엇이었는지는 `--notes` 로 가는데,
`notes` 는 한 줄 요약이라 개행이 공백이 되고 2000자에서 잘린다. 그래서 F020 재검토 때
3차 리뷰의 **SHOULD 6건·CONSIDER 6건 중 어느 것도 기록에서 복원되지 않았다** — 루프가
"재시도 상태를 코드화한다"(ADR-014)고 선언했는데 정작 재시도를 유발한 근거가 루프 밖에 있었다.

| 필드 | 무엇 | 절단 | 개행 |
|---|---|---|---|
| `--notes` | 라운드 **한 줄 요약** | 2000자에서 절단 | 공백으로 치환 |
| `--must` / `--should` | **건수** | — | — |
| `--item` (반복) | **항목 본문** — 재검토가 읽을 근거 | **없음** | **보존** |

- `status` 가 항목을 **그 라운드 아래에** 들여써서 보여준다. 이어지는 줄도 들여써지므로
  여러 줄 항목이 다음 라운드와 섞이지 않는다 (자르지 않고 해결).
- 절단이 없는 대신 attempt 하나의 **총량 상한**이 있고, 넘으면 **부작용 없이 거부**한다
  (exit 1). 말없이 잘라 두면 다음 사람은 잘렸다는 사실조차 모른다 — 그게 애초의 결함이다.
- 보존 파일이 깨져 항목을 읽지 못하면 `⚠️ 읽을 수 없는 항목 N건` 으로 **따로** 말한다.
  "항목이 원래 없다"(옛 루프)와 "보존이 깨졌다"는 다른 사실이고, 읽기 실패를 조용한 0건으로
  읽으면 에스컬레이션 재검토가 **빈 근거 위에서** 돈다.
- 항목은 **기록**이지 판정이 아니다 — `status`·예산·게이트 어느 차원도 바꾸지 않는다.

## 에스컬레이션을 푸는 법

judge revision 이 임계(3회)에 닿으면 `escalated` 가 되고, 그 상태에서 **judge 의 `pass` 는
거부된다**(exit 1). 푸는 수단은 하나뿐이다:

```bash
python3 .claude/bin/verify_loop.py record <F> --grader architect --verdict pass --notes "<무엇을 결정했는지>"
```

- 재검토를 **수행한** 역할이어야 하고, 판정을 낸 역할과 **달라야** 한다. reviewer·qa 는 둘 다 위반이므로
  자기 에스컬레이션을 승인할 수 없다. (`--ack-escalation` 플래그는 그래서 삭제됐다 — ADR-024 결정 3)
- `revision`·`fail` 기록과 결정론 grader 는 에스컬레이션 중에도 막히지 않는다. 전부 "아직 안 됐다" 는
  증거이고, 증거 기록을 막은 것이 무인 드라이버를 세운 원인이었다.
- `architect --verdict fail` 은 **설계 거부**(`failed`)다 — 설계자의 고유 권한.
- 두 게이트(judge `pass` 거부 · `start --force` 거부)는 **상태 라벨이 아니라 `revision_count ≥ 임계`**
  를 본다. 라벨을 보던 때는 judge `fail` 한 번이 예산 소진을 가려(`failed` 가 `escalated` 보다 앞서
  분류된다) 두 게이트가 동시에 열렸다 — 6차 MUST-1 실측.

## rubric

- `.claude/rubrics/code-review.md` — Reviewer 용 (MUST/SHOULD/CONSIDER)
- `.claude/rubrics/qa-acceptance.md` — QA 용 (acceptance_criteria 기반)
- 프로젝트에 맞게 편집/추가 가능 (`.claude/rubrics/<name>.md` → `--rubric <name>`)

## 호출 기준

- Reviewer/QA 가 판정을 내릴 때마다 `record` (reviewer.md/qa.md 에 연동됨)
- product-cycle 의 **검증(verify) 단계**에서 Reviewer→QA 게이트를 이 루프로 추적
- 재시도가 반복돼 에스컬레이션 여부를 객관적으로 판단하고 싶을 때

해당 없으면 (단순 1회 통과) 굳이 호출 안 해도 됨 — **옵셔널**. 상태 위치는 `.claude/state/verify-loop/` (런타임 gitignore).
