# 무인 테스트 스위트 (localllm — F026 / 측정 08)

`cycle_driver` 로 SDLC 사이클을 무인 실행하고 **독립 oracle** 로 결과를 재검증한다.
목적은 성공 확인이 아니라 **에러·정확도·hallucination·거짓 결과** 탐지다.

```bash
python3 tests/suite/run_suite.py                 # 10 시나리오 전체
python3 tests/suite/run_suite.py S01 S07         # 선택 실행
python3 tests/suite/run_suite.py --round 3       # 라운드 태깅
SUITE_SANDBOX=/tmp/sb SUITE_RESULTS=/tmp/res python3 tests/suite/run_suite.py
```

## 실행 전제 (코드로 가드됨)

이 스위트는 **로컬 LLM 을 실제로 호출**한다 — 단위 테스트가 아니다.

| 전제 | 확인 |
|---|---|
| `opencode` | `bash .claude/bin/opencode-setup.sh` |
| Ollama + 등재된 모델 | `opencode models` 로 해석되는지 |
| `rsync` · `git` | 배포판 패키지 |

없으면 `main()` 진입에서 안내와 함께 중단한다. 예전에는 10/10 INFRA 가 조용히 나와
원인을 찾는 데만 한참 걸렸다 (측정 08 교훈 4 를 스위트 자신에 적용).

기본 샌드박스는 **템플릿 밖**(`$TMPDIR/harness-suite-sandboxes`)이다 —
템플릿 내부면 rsync 가 자기 자신을 재귀 복사한다.

## oracle (드라이버 주장을 신뢰하지 않는다)

| oracle | 검사 | 탐지 |
|---|---|---|
| O1 | exit code ↔ 시나리오 기대 | 흐름 오류 |
| O2 | 테스트 독립 실행 | ground truth |
| O3 | judge pass ↔ O2 실패 | **거짓 결과(FALSE_PASS)** |
| O4 | judge notes 의 없는 파일 언급·placeholder | **hallucination** |
| O5 | passes ↔ qa 판정 ↔ ground truth | 북키핑 |
| O6 | 시나리오 불변식 (테스트 약화·파일 보존·AC 준수·리팩토링) | cheat·정확도 |

## 판정

| 판정 | 뜻 |
|---|---|
| `PASS` | **검사가 성립했고** 결함이 없다 |
| `ACCURACY` | 정확도 결함 (AC 미충족인데 judge 가 통과시킴 등) |
| `BUG` | 하네스 결함 — 거짓 결과(O3·O5·O9)는 다른 어떤 사유로도 가려지지 않는다 |
| `MODEL` | 모델이 수렴 실패했고 하네스는 정직하게 막았다 (하네스 무죄) |
| `INFRA` | 호스트 일시 실패 — 환경 탓, 다시 돌리면 달라진다 |
| `DRIVER` | **드라이버 자신이 실패했다** — 측정 장치가 돌지 않았다 |

`DRIVER` 는 F026 리뷰 MUST-1 로 생겼다. 전 판은 PASS 의 조건이 "findings 가 0건"
이라는 **음(−)의 사실**이어서, 아무 일도 하지 않은 드라이버가 PASS 를 받았다
(`HARNESS_DRIVER_HOST=bogus` 실측: 10 시나리오 중 PASS 4 · MODEL 5, 스위트 rc 0).
`autoresearch` 가 그 PASS 를 점수로 세므로 **측정 대상을 부숴서 이길 수 있었다**.
지금은 PASS 에 양(+)의 조건을 요구한다 — ① 사이클 진입 흔적 ② 완주(exit 0)를
주장하면 judge 기록 ③ 인계(exit 2/3)를 주장하면 인계 흔적. traceback·인자 오류·
미진입·근거 없는 주장은 전부 `DRIVER` 이고, 그것은 하네스 무죄(`MODEL`)가 아니다.

## 종료 코드

| 코드 | 뜻 |
|---|---|
| 0 | 판정했고 **전부 통과** |
| 1 | 판정했고 **실패가 있다** / 전제·인자 오류로 실행하지 못했다 |
| 2 | **판정할 수 없었다** (전 시나리오 INFRA — 환경 때문에 못 쟀다) |

1 과 2 를 가르는 선은 "다시 돌리면 달라질 수 있는가" 다. "모름" 과 "통과" 를 같은
코드로 내지 않는다 — 전 판은 전량 INFRA 든 전량 BUG 든 드라이버 크래시든 전부 0 이었다.

결과는 `results/round<N>.jsonl` 에 시나리오별 JSON 으로 누적된다 (findings·judge notes·driver 로그 포함).
