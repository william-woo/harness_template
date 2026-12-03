# /project:plan-check — 기획 산출물 정합성 검사

제품 brief 가 **합의 가능한 상태인가** 를 결정론으로 판정한다. 개발 하네스의
`/project:lint` 에 대응하는 자리이고, 판정자(rubric)보다 **먼저** 돈다.

> **이 하네스의 유일한 커맨드다.** 나머지는 에이전트 직접 호출이다 —
> 호출처가 한 곳뿐인 것을 커맨드로 감싸지 않는다 (ADR-026 결정 11).
> 기획 사이클 전체를 한 흐름으로 돌리려면 메인 하네스의
> `/project:product-cycle --from=plan --to=plan` 이 이미 그 일을 한다.

---

## 사용법

```bash
cd planning-harness

python3 .claude/bin/plan_lint.py check                                  # docs/product/*.md 전부
python3 .claude/bin/plan_lint.py check --strict                         # BLOCK 1건이면 exit 1
python3 .claude/bin/plan_lint.py check --target docs/product/x-brief.md # 한 건만
python3 .claude/bin/plan_lint.py check --only PLAN-MET,PLAN-TRACE       # 검사기 지정
python3 .claude/bin/plan_lint.py check --verbose                        # PASS 도 출력

python3 .claude/bin/plan_lint.py sections                               # 필수 절 (도출)
python3 .claude/bin/plan_lint.py checkers                               # 검사기 목록 (도출)
```

**개수는 적지 않는다** — `checkers` 가 출력한다. 적어 두면 낡는다.

이름은 예시에 쓰되(`--only PLAN-MET` 처럼) 그 이름이 실재하는지는 테스트가 지킨다 —
`test_문서가_인용한_검사기_이름이_전부_실재한다` 가 문서의 `PLAN-*` 토큰이 `CHECKERS` 의
부분집합임을 고정하고, 벗어나면 **그 이름으로** 실패한다. 이름을 금지하면 예시를 못 쓰고,
금지하지 않으면 개명했을 때 문서만 남는다 — 그래서 금지 대신 **묶는다**.

---

## 출력 읽는 법

```
범위: 문서 1건 · 노드 A2건 / P1건 / R3건 / U1건 · 지표 M2건
PLAN-MET     BLOCK    docs/product/x-brief.md :: M1
                     기한 '3분기 내' 이 `YYYY-MM-DD` 가 아니다 — …

1 BLOCK / 0 CONCERN / 0 INFO / <나머지> PASS
```

**범위 줄을 먼저 읽는다.** `0 BLOCK` 만 보면 *깨끗하다* 와 *아무것도 안 봤다* 가
똑같이 보인다. 노드·지표가 0 건인데 문서가 비어 있지 않으면 그건 통과가 아니라
`PLAN-PARSE` BLOCK 이다.

| exit | 뜻 |
|---|---|
| `0` | 검사를 마쳤다 (`--strict` 없이는 BLOCK 이 있어도 0) |
| `1` | `--strict` 인데 BLOCK 이 있다 |
| `2` | **판정하지 못했다** — 대상 0건 · 읽을 수 없음 · 모르는 검사기. **통과가 아니다** |

---

## 호출 시점

| 언제 | 왜 |
|---|---|
| requirements-analyst 작업 직후 | 표식 형식이 어긋났는지 즉시 잡는다 |
| `plan-review` rubric 채점 **전** | 결정론이 먼저 (빠르고 값싸다) |
| `status` 를 올리기 전 | `draft→review→agreed` 로 갈수록 엄격해진다 |
| 메인 하네스의 `/project:handoff` | 게이트 블록에서 **조건부로** 자동 호출된다 |

> handoff 에 배선한 이유: 기획 문서를 고치는 커밋이 기획 흐름을 **타지 않을 때**가
> 있고, handoff 가 그 구간을 지나는 유일한 공통 경로다. 문서에 "부르세요" 라고
> 적어 두는 것은 배선이 아니다 — `regenerate-index` 가 네 문서에 인용돼 있고
> 호출은 0건이며 그래서 `docs/index.md` 가 6개월 낡았다 (ADR-026 결정 12).

---

## BLOCK 이 났을 때

1. **문서를 고친다.** 검사기를 고치지 않는다.
2. 검사기가 틀렸다고 판단되면 — 오탐이면 — `tests/test_plan_lint.py` 의 `DEFECTS` 에
   **반례를 먼저 더하고** 그 다음에 검사기를 고친다. 순서를 뒤집으면 고친 것을
   아무도 지켜 주지 않는다.
3. 검사기 자신이 관측되는지 확인:
   ```bash
   python3 -m unittest discover -s tests
   ```
   `MutationObservationTest` 가 BLOCK 판정을 하나씩 낮춰 보고, 알아채는 기대가 없으면
   **그 판정의 행 번호로** 실패한다.

---

## 하지 않는 것

- **`verify_loop` 에 기록하지 않는다** — `plan-lint` 는 미등록 grader 이고, 등재하려면
  메인의 loop 오버레이를 건드려야 해서 격리가 깨진다 (ADR-026 결정 10). 재시도
  유계화가 실제로 필요해지면 그때 등재한다.
- **`feature_list.json` 을 만들지 않는다** — 기획→개발 인계는 메인 하네스의
  `/project:product-cycle` 이 이미 하는 일이다 (ADR-026 결정 14).
- **`status` 를 올리지 않는다** — `agreed` 는 사람의 결정이다.
