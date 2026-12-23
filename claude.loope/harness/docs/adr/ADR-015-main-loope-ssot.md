# ADR-015: 메인 하네스 SSOT 전환 — main ≡ claude.loope (loope 승격)

> Feature: F021 — 메인 하네스 loope 승격 (dogfooding 전면화)
> 상태: `Accepted` (구현 — main .claude/ ≡ claude.loope 1:1)
> 관련: ADR-014(loope/loop engineering), CLAUDE.md 미러 정책, F020 "선택 채택" 결정

## 맥락

F020 까지 메인 하네스(우리 자체 `.claude/`)의 SSOT invariant 는 **main ≡ claude.gstack.auto** 였고,
우리가 만든 상위 기능(design/wiki/orch/hermes/pm/loop)은 변형에만 있어 **우리 개발엔 못 썼다**.
F020 에서 "선택 채택"(meta-dev 오버레이: verify_loop+session_search 만) 으로 부분 dogfood 를 시작했고,
전면 승격은 "SSOT invariant 를 바꾸므로 별도 ADR 없이는 하지 않는다"로 보류했다.

사용자가 전면 승격을 결정: **"우리 하네스를 claude.loope 로 업그레이드해서 진행하고 싶어"** (2026-08-02).
loope 는 가장 완전한 스택(auto+design+wiki+orch+hermes+pm+loop)이며 PR #2 로 main 브랜치에 병합됨.

## 결정

### 결정 1 — SSOT 전환: main ≡ claude.loope (1:1)
메인 `.claude/` + `wiki/` + `docs/{adr,design-references,orch-examples}` 를 claude.loope 와 정합.
이제 우리 자체 개발이 product-cycle·orchestrate·wiki·session-search·verify-loop·hill-climb 를 모두 사용
(완전한 dogfooding). F020 의 "meta-dev 오버레이" 개념은 이 결정으로 **흡수·폐기**된다.

### 결정 2 — 로컬 파일은 승격에서 제외 (머신/프로젝트 로컬)

> **개정 (2026-10-23, F021 4차)** — 제외의 SSOT 는 **`_SCOPE_RULES` 한 표**다.
> 아래 표는 그 **설명**이다. 전엔 여기가 `_SSOT_EXCLUDE_*` 를 정의라 하고 결정 5 는
> `_SCOPE_RULES` 라 해서 **한 ADR 안에 정의가 둘**이었다 — 그리고 실제로 `_ssot_excluded`
> 가 옛 상수를 읽고 있어 `scope` 열이 선언일 뿐 배선이 아니었다 (4차 MUST-1).
> **개수를 적지 않는다** — 2026-09-22 판의 "5종" 은 ADR-023 이 2 항목을 더한 날 낡았고
> 아무도 알아채지 못했다. 세려면 센다:
>
> ```bash
> python3 -c "import sys; sys.path.insert(0,'.claude/bin'); import lint; \
>   print(len(lint._SCOPE_RULES), '행', len([r for r in lint._SCOPE_RULES if 'ssot' in r['scope']]), 'ssot')"
> ```
>
> **표를 여기 복제하지 않는다.** 같은 사실의 사본이 셋이었고(코드 · 이 표 · `CLAUDE.md`
> 의 rsync) 셋이 서로 달랐다. 지금 적용되는 ssot 제외는 코드가 출력한다:
>
> ```bash
> python3 .claude/bin/lint.py mirror-files              # 미러할 파일 (포함 목록)
> ```
>
> 아래는 **왜** 그것들이 제외인지의 설명이고, 목록 자체가 아니다 (행이 늘면 위 명령이
> 알려 주고 이 설명은 낡아도 해롭지 않다):
>
> | 제외 대상 | 종류 | 이유 | 더한 ADR |
> |---|---|---|---|
> | `state/checkpoints/` · `state/learnings.jsonl` · `state/analytics.jsonl` | 접두·정확 | **MAIN 전용 커밋 상태**. `state/` 를 통째로 빼던 것을 2026-10-23 에 좁혔다 — 그 바람에 `state/*/README.md` 같은 **전 변형 공유 문서**가 어느 검사기도 보지 않는 곳으로 떨어져 있었다 | 이 ADR |
> | `design/` | 접두 | `design_pick.py apply` 의 프로젝트 로컬 산출물(tokens.json·backup). `references/` 는 `docs/design-references/` 와 중복이라 변형은 후자만 쓴다 | 이 ADR |
> | `settings.json` · `settings.local.json` | 정확 | 머신 로컬 권한·훅 배선 | 이 ADR |
> | `host.json` | 정확 | 프로젝트 로컬 agent_type·백업 설정 | 이 ADR |
> | `bin/live_status.sh` | 정확 | 머신 로컬 관측 도구 (tmux·파일 기반) | 이 ADR |
> | `atlassian-targets.json` | 정확 | 쓰기 허용 대상 — `settings.json` 과 같은 층위의 로컬 값 (3-C 철칙) | **ADR-023** |
> | `hooks/pre-atlassian-write-check.sh` | 정확 | 위 목록을 강제하는 훅. 목록과 한 쌍 | **ADR-023** |
>
> 뒤 2 항목은 이 ADR 이 아니라 **ADR-023**(vela 계보·Atlassian)이 더했다. 역참조가
> 없던 동안 이 ADR 만 읽은 사람은 목록이 더 짧은 줄 알았다.
>
> 설명에 없는 행도 있다 — 캐시·VCS(`__pycache__`·`.git`·`node_modules`·`.pytest_cache`·
> `.venv`·`.mypy_cache`)와 `*.pyc`, 그리고 `state/lint-last.json`(마지막 실행 결과 캐시 —
> `lint report` 가 재출력하는 그 파일이다). 전부 생성물이고 git 추적 대상이 아니라 설명할
> 것이 없다. **그것들도 표의 행이다** (손으로 적은 조건을 남기면 세 검사기가 각자 다르게
> 적는다 — 실제로 그렇게 됐다).
>
> 역방향은 **기계가 본다** — `LINT-DOC` 이 이 ADR 이 인용한 심볼의 실재를 검사하고,
> `test_경로류_목록이_관측과_일치한다` 가 `_SCOPE_REQUIRED` 를 실트리와 대조한다.
> 그래도 **이 표 ↔ `_SCOPE_RULES` 의 ssot 행** 대조는 사람이 한다 (7차 MUST-2 가
> 그 한 행을 그렇게 찾았다).
>
> **규칙 — 가드 없는 제외는 금지한다.** 제외는 곧 *어떤 미러 검사도 보지 않는 파일*을
> 만드는 일이다(F021 이 막은 밀반입 통로가 그 모양이었다). 제외를 더하는 ADR 은 **대체
> 가드를 함께 둔다** — 여기서는 `LINT-ATL` 이 로컬 훅과 배포 사본의 **바이트 동일**을 본다.
>
> **왜 코드로 강제하는가**: 원문은 invariant 를 선언하고 가드를 `LINT-MR` 에 맡겼는데,
> 그 검사기는 **오버레이 파일의 존재만** 본다. 그래서 실제로
> `coding-standards.md` 내용 drift · `CLAUDE.md` 본문 drift · 한쪽에만 있는 파일 3건이
> 전부 **0 BLOCK 으로 통과**했다. F010 의 "미러 회귀 2회" 교훈이 겨냥한 결함 —
> 규칙은 문서에 있고 강제는 존재만 보는 것 — 이 그대로 재발한 것이다.
>
> → **`LINT-SSOT`** 검사기를 신설했다. `.claude/`·`docs/adr/` 를 **내용 해시**로
> 비교하고 `CLAUDE.md` 는 **섹션 단위**로 본다(변형별 헤더 맞춤은 허용). drift 는 BLOCK.
> `handoff` 전 `lint --strict` 가 이 게이트다.
`settings.json`(사용자 권한 구성), `settings.local.json`(로컬 권한 누적), `host.json`(호스트
상태)은 loope 템플릿으로 덮지 않는다.

**`.claude/state/` 는 통째로 제외하지 않는다** (2026-10-23 정정). 제외되는 것은 MAIN 전용
커밋 상태(`checkpoints/`·`learnings.jsonl`·`analytics.jsonl`)와 gitignore 된 런타임뿐이고,
`state/*/README.md`·`.gitkeep` 같은 **커밋되는 공유 문서는 비교 대상**이다 (실측 9건).
전엔 "`.claude/state/` 는 SSOT 대상이 아니다" 라고 적혀 있었는데, 그 서술 때문에 공유
문서가 어느 가드도 보지 않는 곳에 있었다.

### 결정 3 — 미러 정책 재정의
| 방향 | 정책 |
|---|---|
| main → `claude.loope` | **전체 1:1 미러** (새 invariant. 단 결정 2 의 로컬 파일 제외) |
| main → 그 외 변형 | 해당 변형의 오버레이 구성에 맞춰 제외 미러 — `lint.py` 의 `_*_OVERLAY_FILES` / `_VARIANTS_WITH_*` 가 SSOT 다. **범위 번호를 적지 않는다** (`LINT-MR-1~13` 은 MR-14·15 가 생긴 날 낡았다. 세려면 `grep -c "MR-[0-9]*:" .claude/bin/lint.py`). 내용 오버레이는 **결정 5** 참조 |
| `claude.productnw` | nw 오버레이(consortium)는 main 에 없음 — 종전대로 productnw 전용 유지 |
| baseline/openai | 종전대로 동결 (Karpathy 예외만) |

### 결정 5 — 오버레이는 **파일로도, 내용으로도** 존재한다 (2026-10-20 신설)

이 ADR 의 결과절은 "reviewer/qa/retro 의 Loop 2·4 연동판" 유입을 적고 있다. 그것들은
**공유 파일 안의 문단**이지 loope 전용 파일이 아니다. 그런데 결정 3 은 미러를 *파일 목록의
제외*로만 정의했다 — 문서 안의 모순이고, 2026-10-19 에 그 틈으로 사고가 났다. 정책을
**문자대로 따른** 일괄 복사(`reviewer.md` → 전 변형)가 ① loop 서술을 비-loop 변형 5곳에
누수시키고 ② 동결 baseline 을 덮고 ③ aif 2 사본의 의도된 차이를 지웠는데 `lint --strict`
는 **0 BLOCK** 이었다.

| 오버레이 형태 | 예 | 가드 |
|---|---|---|
| **파일** — 그 변형에만 있는 파일 | `verify_loop.py`, `consortium.py` | `LINT-MR` (기존) |
| **내용** — 공유 파일 안에서 변형군별로 갈리는 문단 | `reviewer.md` 의 Loop 2 절, `coding-standards.md` 의 변형별 계약 | **`LINT-CO`** (신설) |
| **동결** — 변경 금지 스냅샷 | `claude/` baseline, `openai/.codex/` | **`LINT-FREEZE`** (신설) |

`LINT-CO` 는 **새 표를 만들지 않는다.** 같은 오버레이 프로필이면 바이트가 같아야 하고,
선언된 축이 만드는 분할과 관측 분할이 일치해야 한다 — 둘 다 기존 `_VARIANTS_WITH_*` 에서
**계산한다**. 파일당 선언은 축 이름 한 줄(값이 아니라 **모양**)이라 정당한 문구 수정에
**불변**이다. 기대 해시 표로 두면 `reviewer.md` 를 한 줄 고칠 때마다 갈래 수만큼 갱신해야
하고, 그 번거로움이 `regenerate` 를 부르며, 그 순간 검사기는 공회전한다.

양방향이라 조용한 실패 모드가 없다 — *같은 프로필인데 바이트가 다르면* 선언 안 된 분기,
*다른 프로필인데 바이트가 같으면* 오버레이 소실. 정당한 편집(모든 비동결 사본에 같은
수정)은 분할을 바꾸지 않으므로 0 BLOCK 이다.

**검사 범위는 트리 전체다** (2026-10-22 개정). 처음엔 `.claude/`·`docs/adr/` 만 봤는데,
그 바깥에 실제 drift(`docs/poc/measurements/06-harness-e2e.md` — F024 리뷰 수정과 딸린
repro·artifact 6건이 3 사본 중 1곳에만)와 미가드 내용 오버레이(`.opencode/` 렌더 산출물
등 9종)가 있었다. **범위를 좁히면 "미분류 0건" 이 범위 축소로 통과한다** — 그래서 좁히지
않고, 줄이는 통로는 `_SCOPE_RULES` 에 열거되어 있으며 행마다 사유·가드·증인을 적는다.
개수는 적지 않는다 — "둘뿐"·"넷" 이라 적었던 것이 둘 다 거짓이었다.

> **"전부 열거" 는 정확하지 않다** (2026-11-24, 7차 리뷰 SHOULD-2). 표 **밖**의 통로가
> 하나 더 있다 — `_CO_NON_VARIANT_DIRS`(보관소를 변형으로 읽지 않는다). "경로를 줄이는"
> 것이 아니라 **변형 목록을 줄이는** 것이라 `_SCOPE_RULES`(경로 기준)의 행으로 표현되지
> 않는다. 축이 다르므로 표에 억지로 넣지 않고, 여기 적어 둔다 — 적지 않으면 "표만 보면
> 된다" 가 거짓 안심이 된다. `DeprecatedStoreTest` 의 두 케이스가 지킨다.
>
> **2026-12-21 (F048 / ADR-029)**: 짝이었던 `_CO_FROZEN`(동결 변형 제외)은 **은퇴했다** —
> 동결 대상 자체가 삭제되어 거를 것이 없다. 보관 **기제**는 위와 같이 남는다.

### 2026-10-23 — 활성 변형을 셋으로 줄였다 (사용자 지시)

`claude.loope` · `claude.vela.v0.1` · `localllm` 만 남기고 나머지를 `src/harness_template/deprecated/`
로 **옮겼다** (`git mv` — 삭제가 아니다). 미러 계약을 지키는 비용이 산출물의 가치를 넘었다는
판단이고, 이 ADR 의 invariant 자체는 바뀌지 않는다 (main ≡ loope).

**면제는 drift 검사(`LINT-MR`/`LINT-CO`/`LINT-SSOT`)뿐이다.** 동결(`LINT-FREEZE`)은 반대
방향의 사실("바뀌면 안 된다")이라 **그대로 강제한다** — 처음엔 함께 INFO 로 내렸는데 틀린
판단이었다. 매니페스트 경로에 접두만 끼우니 해시가 전부 맞았고, 공짜로 유지되는 가드를
버린 것이었다. 둘을 함께 끄면 안 되는 이유는 `deprecated/README.md` 의 표에 있다.

> **2026-12-21 (F048 / ADR-029)**: 이 문단 전체가 **당시의 판단 기록**이다. 동결은
> 그대로 강제되지 않는다 — 대상(`claude/`·`openai/`)이 삭제되면서 `LINT-FREEZE` 가
> 함께 은퇴했다. 인용한 `deprecated/README.md` 도 **삭제됐다**; 읽으려면
> `git -C src/harness_template show 24fa9b3^:deprecated/README.md` 한다
> (삭제 커밋은 `git -C src/harness_template log --reverse --diff-filter=D -- 'deprecated/README.md'`).

**축소의 부작용 — 단일 보유가 된 경로류는 지금 어느 미러 검사도 보지 않는다.** 비교할
사본이 둘 이상 있어야 내용 가드가 성립하는데, 활성 변형이 셋으로 줄면서 `.opencode/*` ·
`docs/poc/` · `tests/suite/` · `.claude/policy/` · `.claude/schema/` · `.claude/design/` ·
`docs/reviews/` 의 보유 변형이 하나뿐이 됐다. 위의 **"가드 없는 제외는 금지한다"** 와
정면으로 걸리는 상태이므로 숨기지 않고 적는다 (전엔 `_SCOPE_REQUIRED` 주석에만 있었다 —
7차 리뷰 SHOULD-3). 같은 오버레이를 가진 변형이 다시 생기면 자동으로 공유가 되고
`test_경로류_목록이_관측과_일치한다` 가 등재를 강요한다. `.opencode/` 렌더 산출물의
**변환 축**(파생 ≡ render(원본))은 **F041** 이 받는다 — 나머지의 수령처는 아직 없다.

비교 경계는 **git 추적 파일**이다. 미러는 추적되는 내용에 대한 계약이고, 디스크를 그대로
훑으면 로컬 산출물이 섞인다 — 실측: 메인의 `.opencode/` 는 gitignore 된 render 결과물인데
디스크 스캔에서는 d-2 변형들과 "갈린" 것으로 읽혀 거짓 BLOCK 7건을 냈다.

공유 파일은 **셋 중 하나**로 빠짐없이 분류된다 — 미분류가 0건이어야 한다:

| 부류 | 뜻 | 선언 위치 |
|---|---|---|
| **(A)** | 어디서나 바이트 동일 | 기본값 (선언 불필요) |
| **(B)** | 계보 그룹별 사본 = 내용 오버레이 | `_CONTENT_OVERLAY_AXES` |
| **(C)** | 미러 대상 아님 (변형 로컬·생성물) | `_SCOPE_RULES` 의 `scope` 에 `co` 를 가진 행 — **사유·가드·증인 필수** |

`check_ssot()` 은 `docs/adr/` 를 **loope 하고만** 비교해 나머지 변형이 무가드였고, 실제로
이 ADR 과 ADR-017 이 2:4 로 갈린 채 0 BLOCK 이었다. 이제 `LINT-CO` 가 전 트리를 본다.
`wiki/` 는 (C) 다 — 생성 vault 이고, 변형 로컬 입력(`feature_list.json`·보유 ADR 집합)에서
생성되므로 **노드 내용 자체가** 다르다(`related:` 링크·인덱스의 노드 수). 중간에 "재생성
시각만 다르다" 고 적었던 것은 **거짓**이었다 — 분류는 옳았지만 사유가 유일한 가드이므로
사유가 틀리면 다음 사람이 잘못된 전제로 판단한다.

또한 모델 축(`localllm.nem`, F030/ADR-021)은 **부모와 같은 오버레이 프로필을 가지면서
내용이 갈리는 첫 변형**이다 — 파일 기반 정책만으로는 그 차이를 원리적으로 볼 수 없다.
("자기 파일이 하나도 없다" 고 적었던 것은 **거짓**이다: `.claude/policy/qa.md` ·
`.claude/policy/reviewer.md` · `tests/finetune_readiness.sh` 3건이 nem 에만 있고, 셋 다
어느 `_*_OVERLAY_FILES` 에도 없어 **존재 축**(F038)이 닫는다.) 갈리는 파일 수는 적지
않는다 — 선언에서 센다. "4 파일" 은 선언이 늘어난 날 낡았고 아무도 몰랐다.
`_VARIANTS_WITH_MODEL_NEM` 으로 등재한다.

### 결정 6 — 동결은 **해시 매니페스트**로 강제한다. `regenerate` 를 만들지 않는다

> ### ⚠️ 폐기됨 (superseded) — 2026-12-21, **ADR-029 결정 2**
>
> 동결 대상(`claude/` baseline · `openai/.codex/`)이 **삭제됐다**(사용자 지시). 매니페스트의
> 53/53 경로가 전부 그 트리를 가리켰으므로 지우는 순간 `LINT-FREEZE` 가 **55 BLOCK** 이
> 됐고, 늘 막는 게이트는 꺼진다. 그래서 대상과 가드를 같은 커밋에서 함께 은퇴시켰다.
>
> **이제 동결을 지키는 것은 없다. 지킬 대상이 없기 때문이다.** 아래 본문은 그 결정이
> 왜 옳았는지의 기록으로 남긴다 — 해시 표를 고른 근거와 `regenerate` 를 만들지 않은
> 근거는 동결을 다시 도입할 때 그대로 유효하다. 되돌리는 법은 ADR-029 결과 절.

`claude/` baseline 과 `openai/.codex/` 는 "변경 금지, Karpathy 4원칙만 예외" 인데 강제가
**0이었다**. `LINT-CO` 로는 못 잡는다(실측 — baseline 덮어쓰기에서 0 BLOCK). 동결을 축으로
모델링하면 "baseline 은 늘 달라야 한다" 가 되어 Karpathy 동기화를 영구 금지하게 된다.

여기서는 **해시가 정답**이다 — 해시 표의 결함("자주 바뀌는 파일에 쓰면 regenerate 를 부른다")
은 자주 바뀌는 대상에서만 생기는데, 동결 대상은 정의상 안 바뀐다.
`.claude/freeze-manifest.json` 이 경로마다 `sha256` 과 `reason`(`phase0` | `karpathy` — 2 종 — 은퇴)
을 둔다. **`regenerate` 서브커맨드를 만들지 않는다** — 만드는 순간 이 검사기는 공회전한다.

Karpathy 예외는 검사기가 "이해" 하지 않는다. 예외는 **매니페스트를 거쳐 간다** — 동기화
커밋이 해당 엔트리의 해시와 `reason` 을 **같은 커밋에서** 갱신하고, 그 한 줄이 diff 에 남아
리뷰에서 보인다. 일괄 `cp` 는 매니페스트를 갱신하지 않으므로 잡힌다. 보강으로
`reason: "karpathy"` 인 파일은 4원칙 제목을 **하나 이상 포함**해야 한다(없으면 사유가
거짓이므로 BLOCK) — 앵커의 안전한 쪽(`must_contain`)이라 리워딩되면 **시끄럽게** 실패한다.

### 결정 8 — 문서는 코드를 **인용**하되 복제하지 않는다 (`LINT-DOC`, 2026-10-23 신설)

이 리포에서 숫자·심볼 인용이 낡은 것은 **네 번째**다 — 제외 "5종"→7, 통로 "둘"→"넷"→9,
model_nem "4 파일"→9, 그리고 개명된 skip-dirs 상수는 **존재하지 않는 심볼**로 남았다.
"숫자를 적지 말고 세는 명령을 적는다" 는 규율은 옳지만 **사람의 기억에 의존해서 네 번 다
실패했다.** 기계가 볼 수 있는 만큼만 기계에 맡긴다:

1. 문서(`docs/adr/*.md`·`CLAUDE.md`)가 백틱으로 인용한 밑줄+대문자 식별자는
   `.claude/bin/**/*.py`(메인 + 변형)에 **실재해야** 한다. 없으면 BLOCK — 개명 리팩터가
   문서를 끌고 간다. 도입 즉시 **7건**을 찾았다 (ADR-004·005·006·015).
2. 숫자를 적으려면 출처를 단다:
   `<!-- lint:len _CONTENT_OVERLAY_AXES -->6<!-- /lint -->`. 실제와 다르면 BLOCK. **이 줄 자체가 그 검사를 받는다** — 2026-10-23 변형 축소로 값이 22→6 이 됐을 때 검사기가 바로 잡았다.
   표현식 평가는 하지 않는다 — **심볼 길이**만. 그 이상이 필요하면 `lint.py` 에 이름
   붙은 헬퍼를 두고 이름으로 부른다.
3. **검사할 수 없는 서술 주장**("자기 파일이 하나도 없는")은 쓰지 않는다. 쓰려면 검사
   가능한 형태로 바꾼다. 이 경계를 정직하게 긋는 것이 "전부 자동화했다" 보다 낫다.

부수 규칙 — **죽은 이름을 백틱으로 적지 않는다.** 백틱은 "코드에 실재한다" 는 주장이다.
정정 주석에서 옛 이름을 인용하고 싶으면 산문으로 쓴다 (이 규칙은 도입 당일 내 정정
주석이 스스로 BLOCK 되면서 생겼다).

### 결정 4 — 격리 가드 불변
LINT-MR 은 `src/harness_template/` 변형만 검사하므로 main 승격은 가드에 영향 없음 (0 BLOCK 유지).
변형별 오버레이 격리(_VARIANTS_WITH/NO_*) 는 그대로 유효하다.

## 대안 검토

| 옵션 | 장점 | 단점 |
|---|---|---|
| (A) **main ≡ loope 전면 승격 (채택)** | 완전 dogfood — 만든 걸 우리가 씀 | 미러 정책 재정의 필요(이 ADR) |
| (B) 선택 채택 유지 (F020) | 변경 최소 | 상위 기능(pm/wiki/orch) 미활용 지속 |
| (C) main ≡ productnw | consortium 까지 | 우리 개발은 단일 팀 — nw 불필요 노이즈 |

→ **(A)**. loope 가 단일 팀 개발에 필요한 전 스택 + loop engineering 을 갖춘 최신 계보라 적합.
(consortium 이 필요해지면 그때 productnw 재검토.)

## 결과
- main `.claude/` 에 유입: designer/researcher/product-manager 에이전트, wiki.py/design_pick.py/
  skill_forge.py/hill_climb.py, 커맨드 8종+, rubrics, reviewer/qa/retro 의 Loop 2·4 연동판,
  backup.py 보안스캔 fix(6a10c0f). + `wiki/` vault, docs 3종, ADR-007~014.
- CLAUDE.md 미러 정책 섹션 재작성 (이 ADR 반영). meta-dev 섹션 폐기.
- 이후 신규 기능 개발: **main 에서 개발 → loope 로 1:1 미러 → 하위 변형은 오버레이 규칙대로 제외 미러**.
- **미러 범위 정정 (2026-10-20)**: 이 ADR 은 main·loope 2곳이 아니라 `docs/adr/` 를 가진
  **모든 변형**에 존재하고, `wiki/adrs/ADR-015.md` 요약 노드도 따로 있다 (개수는 적지
  않는다 — 변형이 늘면 낡는다. 세려면
  `ls docs/adr/ADR-015*.md src/harness_template/*/harness/docs/adr/ADR-015*.md | wc -l`).
  2026-09-22 보강은 그중 일부에만 도달했고 나머지는 21줄이 빠진 채였다(ADR-017 도 동일
  분할). 원인은 `check_ssot()` 이 `docs/adr/` 를 loope 하고만 비교하는 것이고,
  **결정 5** 의 `LINT-CO` 가 `docs/adr/`(축 ∅)를 범위에 넣어 닫는다.
