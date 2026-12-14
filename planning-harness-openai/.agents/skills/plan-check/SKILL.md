---
name: plan-check
description: 제품 brief 가 합의 가능한 상태인지 결정론으로 판정한다 — docs/product/ 의 문서에 plan_lint.py 를 돌려 BLOCK/CONCERN/INFO 를 내고 범위 줄과 종료 코드를 해석한다. brief 를 쓰거나 고친 직후, rubric 채점 전, status 를 올리기 전, 그리고 기획 문서가 든 변경을 커밋하기 전에 쓴다. 문서를 작성하거나 BLOCK 을 고치는 일에는 쓰지 않는다 (product-manager / requirements-analyst). 코드 린트와는 무관하다.
---

# plan-check — 기획 산출물 정합성 검사

제품 brief 가 **합의 가능한 상태인가** 를 결정론으로 판정한다. 판정자(rubric)보다
**먼저** 돈다 — 빠르고 값싸기 때문이다.

---

## 사용법

```bash
cd planning-harness-openai

python3 .codex/bin/plan_lint.py check                                  # docs/product/*.md 전부
python3 .codex/bin/plan_lint.py check --strict                         # BLOCK 1건이면 exit 1
python3 .codex/bin/plan_lint.py check --target docs/product/x-brief.md # 한 건만
python3 .codex/bin/plan_lint.py check --only PLAN-MET,PLAN-TRACE       # 검사기 지정
python3 .codex/bin/plan_lint.py check --verbose                        # PASS 도 출력

python3 .codex/bin/plan_lint.py sections                               # 필수 절 (도출)
python3 .codex/bin/plan_lint.py checkers                               # 검사기 목록 (도출)
python3 .codex/bin/plan_lint.py targets                                # 검사 대상 (없으면 exit 2)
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

### 종료 코드를 두 갈래로 읽지 않는다

`if plan_lint …; then` 으로 쓰면 0 이 아닌 **모든** 종료가 '문서 없음' 이 된다.
그러면 **검사기를 망가뜨린 변경이 곧 게이트를 끈다** — 아무 출력 없이 통과한다.
세 갈래로 읽는다:

```bash
python3 .codex/bin/plan_lint.py targets > /dev/null 2>&1
case $? in
  0) python3 .codex/bin/plan_lint.py check --strict ;;
  2) : ;;   # 기획 문서가 아직 없다 — 정상
  *) echo "⚠️ targets 가 예상 밖 종료 — 검사기 자체가 고장 났을 수 있다. '문서 없음' 이 아니다" ;;
esac
```

대상 유무를 **검사기에게 묻는** 이유: 여기서 `*-brief.md` 같은 glob 을 따로 들면
검사기가 보는 대상과 **갈린다** — 검사기가 대상으로 삼는 문서가 있는데 게이트는
안 불리는 창이 열린다.

---

## 호출 시점

| 언제 | 왜 |
|---|---|
| requirements-analyst 작업 직후 | 표식 형식이 어긋났는지 즉시 잡는다 |
| `plan-review` rubric 채점 **전** | 결정론이 먼저 (빠르고 값싸다) |
| `status` 를 올리기 전 | `draft→review→agreed` 로 갈수록 엄격해진다 |
| **기획 문서가 든 변경을 커밋하기 전** | 이 포트에는 자동 배선이 없다 (아래) |

> ⚠️ **이 포트에서는 게이트가 자동으로 불리지 않는다.** Claude Code 판에서는 메인
> 하네스의 세션 인계 절차가 조건부로 이것을 부르지만, 여기엔 대응하는 Codex 개발
> 하네스가 없다. 그래서 커밋 전에 **직접** 돌린다. 문서에 "부르세요" 라고 적는 것은
> 배선이 아니다 — 다운스트림이 CI 를 붙일 수 있으면 거기가 진짜 배선 자리다.

검사기 **자신이 관측되는지**는 따로 본다:

```bash
python3 -m unittest discover -s tests
```

---

## BLOCK 이 났을 때

1. **문서를 고친다.** 검사기를 고치지 않는다.
2. 검사기가 틀렸다고 판단되면 — 오탐이면 — `tests/test_plan_lint.py` 의 `DEFECTS` 에
   **반례를 먼저 더하고** 그 다음에 검사기를 고친다. 순서를 뒤집으면 고친 것을
   아무도 지켜 주지 않는다.
3. 단 이 포트의 `plan_lint.py` 는 Claude Code 판과 **바이트 동일인 사본**이다.
   고쳐야 하면 `planning-harness/` 쪽을 고치고 **양쪽을 같은 커밋에서** 맞춘다
   (AGENTS.md "사본 계약"). 한쪽만 고치면 갈린 쪽은 변이 관측이 돌지 않아,
   BLOCK 판정이 꺼져 있어도 아무도 모른다.
4. 변이 관측 확인:
   ```bash
   python3 -m unittest discover -s tests
   ```
   `MutationObservationTest` 가 BLOCK 판정을 하나씩 낮춰 보고, 알아채는 기대가 없으면
   **그 판정의 행 번호로** 실패한다.

---

## 하지 않는 것

- **`status` 를 올리지 않는다** — `agreed` 는 사람의 결정이다.
- **원장(JSON)을 만들지 않는다** — 기획→개발 인계는 개발 하네스가 하는 일이다
  (ADR-026 결정 14). 둘째 변환기는 두 SSOT 를 만든다.
- **검사기 결과를 루프 상태로 기록하지 않는다** — `plan-lint` 는 미등록 grader 다
  (ADR-026 결정 10). 재시도 유계화가 실제로 필요해지면 그때 등재한다.
