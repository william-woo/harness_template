# /project:autoresearch — 하네스 자가 실험 루프 (localllm 전용, F027)

무인 스위트를 **적합도 함수**로 써서 역할 지시(정책)를 실험적으로 개선한다.
karpathy/autoresearch 의 구조를 이식했다 — 자동 채택은 **실험 결과까지**, 하네스 본체 반영은
**사람 승인**으로만 (ADR-019).

## 사용

```bash
python3 .claude/bin/autoresearch.py self                     # 의존성·불변 집합·기준선 점검
python3 .claude/bin/autoresearch.py init                     # program.md + 실험 공간 + 기준선 고정
python3 .claude/bin/autoresearch.py run --experiments 3 --scenarios S06,S09 --repeats 2
python3 .claude/bin/autoresearch.py status                   # 원장(ledger) + 챔피언 정책
python3 .claude/bin/autoresearch.py manifest                 # 불변 집합 (수는 `| wc -l` 로 센다)
python3 .claude/bin/autoresearch.py repin --reason "<왜>"     # 기준 재고정 (사람 승인)
python3 .claude/bin/autoresearch.py promote exp-003          # 변경 내용만 표시 (미반영)
python3 .claude/bin/autoresearch.py promote exp-003 --yes     # 하네스 본체 반영 (사람 승인)
```

옵션: `--timeout <초>` (구간당 제한), `--budget-min <분>` (전체 예산),
`AUTORESEARCH_DIR=<경로>` (실험 공간을 리포 밖에 두기 — 결과·샌드박스가 수 GB 로 늘 수 있다).

## 한 실험이 하는 일

1. **베이스라인 측정** — 현재 챔피언 정책으로 지정 시나리오를 돌린다.
2. **후보 제안** — 로컬 LLM(researcher)이 `program.md` + 실패 증거를 읽고 정책 1건을 제안한다.
3. **후보 측정** — 같은 시나리오·같은 반복 수로 다시 돌린다 (paired).
4. **무결성 검사** — 불변 집합(도출: `manifest`)의 해시가 기준선과 다르면 실험 무효 + 루프 중단.
5. **비교 가능성 판정** — 한쪽 구간이라도 **못 쟀으면** KEEP/DISCARD 를 쓰지 않고 INVALID 다:
   판정 불능(INFRA·DRIVER) / 실행 수 불일치 / 측정기 결함(BUG) / **judge 기록 0건**.
   마지막 것이 중요하다 — 거짓 결과 oracle 은 judge 기록을 입력으로 받으므로, 기록이 없으면
   `accuracy: 0` 은 결백이 아니라 "볼 수 없었다" 다.
6. **판정** — 후보가 더 많이 통과하면 KEEP(챔피언 갱신), 아니면 DISCARD.
   후보 구간에 **거짓 결과(ACCURACY)가 1건이라도** 있으면 점수와 무관하게 실격.

## 호출 기준

- 스위트 재현율이 낮은 시나리오가 있고, 그 원인이 **모델의 작업 방식**으로 보일 때
- 역할 지시문을 손으로 튜닝하기 전에 근거를 얻고 싶을 때
- 유휴 시간(밤새)에 로컬 GPU 를 개선 실험에 쓰고 싶을 때

해당 없으면 호출하지 않는다. 실험 1건은 스위트를 2회(2구간) 돌리므로 **비싸다** — 시나리오 2개 ×
2반복이면 8 사이클이다.

## 하지 않는 것

- 게이트·oracle·시나리오 수정 (불변 — 실험이 건드리면 무효 처리)
- 하네스 본체(`.claude/policy/`) 자동 수정 — `promote --yes` 없이는 절대
- **기준선 자동 재고정** — 매니페스트가 없거나 깨졌으면 조용히 다시 잡지 않고 **멈춘다**.
  정당한 변경(예: 스위트 수정) 뒤에는 사람이 `repin --reason "<왜>"` 로 갱신한다.
- 통계적 유의성 판정 — 표본이 작으면 원장의 delta 는 **가설**이다. 재현 실험을 더 돌린 뒤 승격한다.

## 사람이 할 일

`program.md` 의 "관찰된 약점" 을 갱신하는 것이 실험 방향을 조종하는 주된 수단이다
(원본 autoresearch 에서 연구자가 `program.md` 를 손보는 것과 같다). 코드를 직접 고치는 대신
지침을 고친다.
