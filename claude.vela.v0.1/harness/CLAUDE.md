# 🧰 프로젝트 하네스 가이드 (Autonomous Mode)

> 이 파일은 Claude Code가 이 프로젝트를 이해하고 올바르게 작동하기 위한 핵심 가이드입니다.
> **팀원 모두 이 파일을 읽고 프로젝트 시작 전 반드시 설정을 완료하세요.**
>
> 🤖 **이 작업 환경은 Autonomous Mode 입니다** (2026-06-02 적용).
> 메인 `.claude/` 는 **`claude.loope` 변형과 정합** 상태입니다 (F021 승격, ADR-015 — 2026-08-02).
> auto+design+wiki+orch+hermes+pm+loop 전 스택을 우리 자체 개발에 dogfood 합니다.
> 작업 디렉토리 내부 액션은 prompt 없이 자율 진행, 인증·계정·외부 디렉토리는 사용자 명시 승인 필수.
> 자세한 정책은 아래 **🤖 Autonomous Mode** 섹션 참조.

---

## 🤖 Autonomous Mode (현재 활성)

이 작업 환경은 자율 진행 정책을 채택합니다. 3 규칙이 핵심:

### 규칙 #1 — 작업 디렉토리 내부는 자율 진행 (단, 파일 삭제는 승인)
`$CLAUDE_PROJECT_DIR` 하위의 모든 액션은 **사용자 승인 요청 없이 진행**됩니다.
`.claude/settings.json` 의 `permissions.allow` 가 `Bash(*)`, `Edit(**)`, `Write(**)` 광범위 패턴(중첩 경로 포함)이어서 prompt 발생 X. 안전망은 후술 훅과 Gatekeeper.

> **예외 — 파일 삭제는 승인 필요**: `permissions.ask` 에 `rm`/`rmdir`/`unlink`/`shred`/
> `git clean`/`trash`/`find … -delete` 를 등재해, 자동 허용을 오버라이드하고 **삭제 명령은
> 프롬프트**가 뜬다 (precedence: deny > ask > allow). `rm -rf /`·`~`·`$HOME` 류는 deny 로 완전 차단.
> 선언 규칙이 못 잡는 삭제 경로(예: `python3` 스크립트 내 삭제)는 에이전트가 **행동 규칙으로
> 삭제 전 확인**한다.

### 규칙 #2 — 모호한 경우 에이전트 간 검토
판단이 불확실한 액션은 사용자에게 묻지 말고 **Gatekeeper 에이전트** 호출 →
PROCEED / CONSULT / ESCALATE 5초 내 결정. CONSULT 면 Reviewer/Architect 추가 검토.

[Gatekeeper](.claude/agents/gatekeeper.md) 가 모든 모호 케이스를 처리.

### 규칙 #3 — 사용자 승인 필수 경계 (2026-09-17 갱신)

승인이 필요한 것은 **셋뿐**이다 — 나머지는 전부 자율 진행한다:

| 경계 | 대상 | 이유 |
|---|---|---|
| **3-A 삭제** | `rm` / `rmdir` / `unlink` / `shred` / `git clean` / `trash` / `find … -delete` | 비가역이고, 잘못 지우면 복구가 불가능하다 |
| **3-B PR 생성·병합** | `gh pr create` / `gh pr merge` | 외부에 공개되고 팀에 알림이 간다 |
| **3-C Confluence·Jira 쓰기·삭제** | Atlassian 커넥터의 **변경** 도구 전부 — `createConfluencePage` / `updateConfluencePage` / 코멘트 생성 2종 / `createJiraIssue` / `editJiraIssue` / `addCommentToJiraIssue` / `addWorklogToJiraIssue` / `transitionJiraIssue` / `createIssueLink` / Compass 생성 3종 / `addTeamworkGraphContext` | 팀이 보는 기록을 바꾼다. 되돌려도 알림·이력은 남는다 (ADR-023 "발행은 PR 과 같은 승인 층위") |

> **조회는 자동**이다 — `getConfluencePage` / `getPagesInConfluenceSpace` / `searchConfluenceUsingCql` /
> `getJiraIssue` / `searchJiraIssuesUsingJql` / `getVisibleJiraProjects` / `fetch` / `search` 등
> read-only 도구는 승인 없이 쓴다. 읽기까지 막으면 조사가 매번 끊긴다.

`permissions.ask` 에 위 패턴을 등재해 자동 허용을 오버라이드한다 (precedence: deny > ask > allow).
`rm -rf /`·`~`·`$HOME` 류는 `deny` 로 **완전 차단**한다.

> **변형별 적용**: 3-A·3-B 는 자율 변형 전부. 3-C 는 Atlassian 커넥터를 쓰는
> **vela 계열에만** 등재한다 — LINT-MR-15 의 오버레이 격리를 설정에서도 지킨다
> (커넥터가 없는 변형에 규칙만 넣으면 영영 매칭되지 않는 죽은 설정이 된다).

> ### 3-C 철칙 — **허락한 대상에만 쓴다** (2026-09-28, 사용자 지시)
>
> `permissions.ask` 는 **호출마다 사람에게 묻지만 대상을 제한하지 않는다.** 긴 자율
> 작업 끝의 승인 피로 한 번이면 엉뚱한 스페이스에 발행되고, 되돌려도 알림·이력은 남는다.
> 그래서 층을 하나 더 둔다:
>
> | 층 | 무엇을 막는가 | 어디서 |
> |---|---|---|
> | `permissions.ask` | **이 호출을 해도 되는가** (사람 승인) | settings.json |
> | **허용 목록** | **이 대상에 써도 되는가** (기계 차단) | `.claude/atlassian-targets.json` |
> | PreToolUse 훅 | 위 목록을 **실제로 강제** | `pre-atlassian-write-check.sh` |
>
> - 허용 목록이 **없거나·비었거나·손상이면 전면 거부**한다 (fail-closed). 배포 기본값은 빈 목록이다.
> - 호출에서 **대상을 판별하지 못해도 거부**한다 — 숫자 `pageId` 만 주는 호출은 막힌다.
>   스페이스 키 / 이슈 키(`PROJ-123`)로 부르거나, 먼저 조회해서 키를 확인한다.
> - 허용과 비허용이 **섞이면 거부**한다. 부분 통과는 없다.
> - **허용 목록에 넣는 것은 사람의 결정이다.** 에이전트가 스스로 추가하지 않는다.
>
> **왜 훅이어야 하는가**: MCP 도구 호출은 모델 → 커넥터로 **곧장** 간다. `atlassian_map.py` 는
> 그 경로에 없으므로 파이썬 코드로는 아무것도 막지 못한다 — 규칙 #1 이 경고하는 바로 그 간극이다.
> PreToolUse 훅만이 실제 차단 지점이고, 그래서 `tests/test_atlassian_guard.py` 는 훅을 직접 태운다.

> **이전 정책과의 차이**: 계정·인증(`sudo`, `gh auth login`), 외부 디렉토리 접근, 시스템 패키지
> 설치, `git push` 는 **더 이상 승인을 요구하지 않는다**. 장시간 자율 작업이 프롬프트로 끊기는
> 비용이 그 보호막의 값어치보다 크다는 판단이다 (사용자 지시).

선언 규칙이 못 잡는 삭제 경로(예: `python3` 스크립트 내 삭제, 복합 명령)는 에이전트가
**행동 규칙으로 삭제 전 확인**한다. 실제로 복합 명령(`rm … ; mkdir …`)은 패턴 매칭을
빠져나가므로, 삭제가 필요하면 **새 디렉토리를 쓰는 쪽을 먼저 검토**한다.

강제 메커니즘:
- `permissions.ask` — 선언적 차단 (1차)
- `pre-bash-auto-boundary-check.sh` 훅 — 패턴 매칭 (2차)
- Gatekeeper 에이전트 — 컨텍스트 기반 판정 (모호 케이스)

### Autonomous Mode 비활성화 시
`.claude/settings.json` 의 `permissions.allow` 에서 wildcard 제거 + autonomous 훅 wiring 제거.

---

## 🪞 메인 ↔ 변형 미러 정책 (F021 loope 승격 후 — ADR-015)

메인 `.claude/` 는 **`claude.loope` 와 정합** 상태입니다 (구 SSOT main≡gstack.auto 는 폐기).
신규 개발은 **main 에서 → loope 로 1:1 미러 → 하위 변형은 오버레이 규칙대로 제외 미러**:

> ### 2026-12-21 — **활성 변형은 셋뿐이고, 나머지는 지웠다** (사용자 지시 · F048 / ADR-029)
>
> `claude.loope` · `claude.vela.v0.1` · `localllm` 만 유지한다. 2026-10-23 에 나머지 13종을
> `src/harness_template/deprecated/` 로 **옮겨** 두었는데, 2026-12-21 에 그 트리를 **삭제**했다.
> **git 이력이 보관소다** — 다만 **리포가 둘이라 명령도 둘**이다. `src/harness_template` 는
> 자체 remote 를 가진 **중첩 리포**이고 메인 `.gitignore` 가 `src/` 를 무시한다. 그래서
> 삭제된 변형 트리를 **메인 리포에서 찾으면 빈 출력 + exit 0** 이고, 그 빈 출력은
> "이력이 없다" 로 읽힌다 — 보관소가 없는 지금 그것이 유일한 안전망이므로 나눠 적는다.
>
> ```bash
> # ① 삭제된 변형 트리 → **중첩 리포** (`git -C src/harness_template`)
> git -C src/harness_template log --reverse --diff-filter=D --format='%h %s' -- 'deprecated/<이름>/*'
> git -C src/harness_template checkout <맨 위(= 가장 오래된) 커밋>^ -- deprecated/<이름>
>
> # ② 은퇴한 동결 가드(매니페스트·검사기) → **메인 리포**
> git log --diff-filter=D --format='%h %s' -- '.claude/freeze-manifest.json'
> git checkout <그 커밋>^ -- .claude/freeze-manifest.json
> git show <그 커밋> -- .claude/bin/lint.py   # 지워진 심볼·등록을 보여 준다
>                                             # (검사기는 그 뒤로 더 바뀌었다 — 통째 checkout 금지)
> ```
>
> ①의 `--reverse` 는 **트리를 지운 커밋을 맨 위로** 올린다 — 뒤따르는 후속 정리 커밋의
> 부모에서 꺼내면 트리가 이미 없어서 또 빈손이 된다.
>
> **동결 가드(`LINT-FREEZE`)는 대상과 같은 커밋에서 은퇴했다.** 매니페스트의 53/53 경로가
> 전부 그 트리를 가리켰으므로, 지우고 가드만 남기면 **상시 55 BLOCK** 이 된다 — 늘 막는
> 게이트는 꺼지고, 꺼진 게이트는 없는 게이트보다 나쁘다(목록에 남아 "지키고 있다" 고 말한다).
> 전 판이 "공짜로 유지되는 가드" 라고 적은 것은 **대상이 있을 때만 참이었다**.
> 이제 동결을 지키는 것은 **없다. 지킬 대상이 없기 때문이다** (근거·되돌리는 법: ADR-029).
>
> 아래 표와 **"메인 ↔ 변형 미러 정책" 매트릭스 절**의 비활성 행은 **계보 설명**으로 남긴다 — ADR·측정 문서가
> 그 이름으로 참조하므로 개명·삭제하면 참조가 전부 깨진다 (ADR-023 의 "개명하지 않는다"와
> 같은 이유). **디렉토리는 없어도 이름은 산다.**

| 변형 | 메인 → 변형 미러 정책 |
|---|---|
| **`claude.loope/`** ★ 활성 | **전체 1:1 미러** (새 invariant). 단 로컬 파일 제외 — 미러할 목록은 `python3 .claude/bin/lint.py mirror-files` 가 출력한다 (검사기가 비교하는 그 집합) |
| **`claude.vela.v0.1/`** 활성 | loope 1:1 + Atlassian 오버레이 (MR-15) |
| **`localllm/`** 활성 | loope 1:1 + d-2 오버레이 (MR-9) |
| ~~`claude.productmgr/`~~ | deprecated — main − loop 오버레이였다 |
| ~~`claude.hermes/`~~ | deprecated — main − loop − pm 오버레이였다 |
| ~~orch/wiki/design/auto 계열~~ | deprecated — 오버레이 순차 제외였다. 살아 있는 축의 SSOT 는 여전히 `lint.py` 의 **`_*_OVERLAY_FILES` / `_VARIANTS_WITH_*`** 이고, 공유 파일 **안의** 오버레이는 `_CONTENT_OVERLAY_AXES` (ADR-015 결정 5) |
| ~~`claude.gstack/` (표준)~~ | deprecated — gstack.auto 기준 + autonomous 오버레이 4 파일 제외였다 |
| ~~`claude.productnw/`~~ | deprecated — nw(consortium) 오버레이는 main 에 없었다 |
| ~~`claude/` (baseline) · `openai/.codex/`~~ | **삭제됨** (F048) — 동결 가드도 함께 은퇴했다. 되살리려면 위 ①(중첩 리포에서 트리)과 ②(메인 리포에서 `check_freeze`·매니페스트)를 둘 다 돌린다. **해시는 안 바뀌므로 매니페스트는 그대로 맞는다** (ADR-029) |

**중요**: F010 회귀 교훈 — 미러링 시 변형별 settings.json 을 덮어쓰지 말 것. 미러 작업 전 이 표 + LINT-MR 확인.

---

## 📋 프로젝트 개요

<!-- TODO: 프로젝트 시작 시 아래 항목을 채워주세요 -->
- **프로젝트명**: [프로젝트명]
- **목적**: [한 줄 설명]
- **기술 스택**: [언어, 프레임워크, DB 등]
- **팀 규모**: [N명]
- **목표 완료일**: [YYYY-MM-DD]

---

## 🗂️ 디렉토리 구조

```
project-root/
├── CLAUDE.md                 # ← 지금 읽는 파일 (하네스 루트)
├── claude-progress.txt       # 에이전트 세션 간 인계 파일 (자동 관리)
├── feature_list.json         # 기능 목록 및 진행 상태 (자동 관리)
├── .claude/
│   ├── settings.json         # 훅 설정 (Claude Code 공식 위치)
│   ├── agents/               # 전문 에이전트 정의
│   │   ├── planner.md        # 기획 에이전트
│   │   ├── architect.md      # 아키텍처 에이전트
│   │   ├── developer.md      # 개발 에이전트
│   │   ├── reviewer.md       # 코드 리뷰 에이전트
│   │   └── qa.md             # QA/검증 에이전트
│   ├── skills/               # 재사용 스킬
│   │   ├── planning/SKILL.md
│   │   ├── coding/SKILL.md
│   │   ├── testing/SKILL.md
│   │   ├── design-review/SKILL.md  # 디자인 감사 스킬 (F007)
│   │   └── qa-browser/SKILL.md     # QA 브라우저 자동화 스킬 (F008)
│   ├── host.json             # 멀티 호스트 SSOT — agent_type 저장 (F006)
│   ├── commands/             # 커스텀 슬래시 커맨드
│   │   ├── init-project.md
│   │   ├── start-session.md
│   │   ├── handoff.md
│   │   ├── host.md           # /project:host — 호스트 전환/조회 (F006)
│   │   ├── design-review.md  # /project:design-review — 디자인 감사 (F007)
│   │   ├── qa-browser.md     # /project:qa-browser — QA 브라우저 자동화 (F008)
│   │   └── status.md
│   ├── hooks/                # 훅 스크립트 (settings.json에서 참조)
│   │   ├── pre-bash-check.sh
│   │   ├── pre-write-check.sh
│   │   ├── post-write-check.sh
│   │   └── session-end.sh
│   ├── bin/                  # Python 헬퍼 스크립트
│   │   ├── brain.py          # cross-project 지식 베이스 (F005)
│   │   ├── host.py           # 멀티 호스트 CLI: current/info/set/render-skills/check (F006)
│   │   └── host_adapters/    # 호스트별 어댑터 모듈 (F006)
│   │       ├── __init__.py   # 패키지 마커
│   │       ├── base.py       # HostAdapter 추상 베이스 + 토큰 카탈로그
│   │       ├── claude_code.py  # 기본 어댑터 (실동작)
│   │       ├── openclaw.py   # stub 어댑터
│   │       └── codex.py      # stub 어댑터
│   └── rules/                # 팀 규칙
│       ├── coding-standards.md
│       └── git-conventions.md
├── src/                      # 소스 코드
│   └── harness_template/     # 배포용 하네스 템플릿 (별도 git repo)
│       ├── claude/           #   ⓐ baseline — Phase 0 스냅샷 (수정 X)
│       ├── claude.gstack/    #   ⓑ ★ 메인 — 모든 phase 산출물의 정합 사본 (표준)
│       ├── claude.gstack.auto/              #   ⓑ′ 자율 모드 변형 (메인 1:1)
│       ├── claude.gstack.auto.design/       #   ⓑ″ 자율+디자인 변형 (F011 신설)
│       ├── claude.gstack.auto.design.wiki/  #   ⓑ‴ 자율+디자인+wiki 변형 (F012 신설 — 외부 의존성 허용)
│       ├── claude.gstack.auto.design.wiki.orch/  #   ⓑ⁗ 자율+디자인+wiki+orch 변형 (F013 신설 — 이종 에이전트 오케스트레이션 d-1)
│       └── openai/           #   ⓒ Codex 호스트 변형 (.codex/ 구조)
├── planning-harness/         # ★ 기획용 하네스 — **별개 하네스** (F044 / ADR-026)
│   ├── CLAUDE.md             #   그 하네스의 루트 가이드 (`cd planning-harness` 로 쓴다)
│   ├── .claude/              #   agents · commands · rubrics · bin/plan_lint.py
│   ├── docs/product/         #   산출물 — <slug>-brief.md + 템플릿 README
│   └── tests/                #   plan_lint 의 관측 (기준선·결함 도출·변이)
├── tests/                    # 테스트
│   └── e2e/                  # E2E 테스트 스크립트 (Playwright — F008)
│       └── _template.spec.ts # qa-browser 스크립트 템플릿 예시
└── docs/                     # 문서
    ├── adr/                  # 아키텍처 결정 기록 (ADR-NNN-*.md)
    └── design/               # 상세 설계 문서 (FNNN-*.md)
```

> **`planning-harness/` 는 변형이 아니라 별개 하네스다** — 개발용(`.claude/`)과 산출물·
> 원장·게이트·역할이 전부 다르다 (문서 / 문서 자신 / `plan_lint.py` / PM→분석가).
> **메인 리포에서는 여섯째 최상위 디렉토리**로 산다. 자세한 경계는 ADR-026 결정 13.
>
> **배포 사본은 템플릿 루트에 한 벌이다** — `src/harness_template/planning-harness/`
> (ADR-026 결정 19-bis — 2026-12-03). 전 판(결정 19)은 활성 3 변형의
> `harness/planning-harness/` 에 같은 내용을 두어 사본이 넷이었다. 기획 하네스를
> 고칠 때마다 넷을 맞춰야 했고, 그 비용이 '변형만 가져가도 함께 받는다' 의 값어치보다
> 크다는 판단이다 (사용자 지시). **대신 다운스트림의 가져오기가 두 단계가 된다** —
> 변형 디렉토리와 `planning-harness/` 를 각각 가져간다. 템플릿 README 가 그렇게 안내한다.
>
> **메인 ↔ 템플릿 2 사본은 `tests/test_planning_mirror.py` 가 강제한다.** `LINT-CO` 가
> 아니다 — `_co_collect` 는 사본을 **변형 루트 기준 상대경로**로 묶는데 템플릿 루트는
> 어느 변형 루트에도 속하지 않고, MAIN 쪽에서는 중첩 리포라 `git ls-files` 에 잡히지
> 않는다. 남은 MAIN 한 벌은 `shared`(≥2)에 못 들어 **비교가 일어나지 않는다**.
> 그래서 `_SCOPE_REQUIRED` 의 `planning-harness/*` 네 줄을 지우고 가드를 테스트로
> 옮겼다 — 남겨 두면 공유 0건 BLOCK 이 상시로 나고, 그것을 잠재우는 길이 제외를
> 넓히는 것뿐이라 **가드가 아니라 소음**이 된다.
>
> 그래서 **기획 하네스를 고치면 2 사본을 같은 커밋에서 맞춘다.** 새 파일도 포함된다 —
> 전 판에서는 사본이 1개인 새 파일을 `LINT-CO` 가 보지 못했는데, 이 테스트는 집합을
> 양방향으로 비교하므로 누락·잉여·불일치가 전부 잡힌다 (실측 2026-12-03).
>
> ### Codex 포트 — `planning-harness-openai/` (ADR-026 결정 23 — 2026-12-14)
>
> 같은 기획 하네스의 **OpenAI Codex 포트**가 템플릿 루트에 한 벌 더 있다.
> **메인 리포에는 두지 않는다** — 우리는 Claude Code 로 일하므로 그 사본은 아무도
> 안 돌리는 사본이 되고, 돌지 않는 사본은 낡는다.
>
> | 층 | 처분 | 강제 |
> |---|---|---|
> | `plan_lint.py` · `tests/test_plan_lint.py` · `clean-brief.md` | **바이트 동일** (3 트리 같은 해시) | `tests/test_planning_openai_port.py` |
> | 루트 지침 · 역할 · 커맨드 · 권한 설정 | 호스트 기제가 달라 **다시 썼다** | 같은 테스트의 **양방향 대응표** |
>
> 검사기를 공유할 수 있는 이유는 루트를 `parents[2]` 로 잡고 설정 디렉토리 이름을
> **도출**하기 때문이다 (`_config_dir` — 점으로 시작하고 `bin/plan_lint.py` 를 품은
> 디렉토리, 0 개나 2 개면 즉시 실패). **검사기를 고칠 때는 세 트리를 같은 커밋에서
> 맞춘다** — 갈린 쪽은 변이 관측이 돌지 않아 BLOCK 판정이 꺼져도 아무도 모른다.
>
> Codex 쪽 기제는 `.codex/prompts/` 가 **아니다** — 그것은 폐기됐고 전역 홈에만 살아
> 리포로 공유되지 않는다 (2026-12-14 실측). 리포 레벨 기제는 `.agents/skills/<name>/SKILL.md` 다.
> 같은 이유로 (삭제된) `openai/` 개발 변형은 **기제 수준에서 낡았다** — git 이력에서
> 되살린다면 `roles/`+`prompts/` 를 스킬로 옮기는 것이 먼저다. 돌지 않는 사본이 낡는다는
> 이 사실이 F048 이 보관 디렉토리 자체를 폐지한 근거다 (ADR-029 결정 1).
>
> 다만 메인 `lint.py` 는 이 디렉토리의 **문서 내용은 판정하지 않는다** — 사본 동일성과
> 거버넌스 연결(F044 · ADR-026)만 본다. 기획 문서의 정합은 `plan_lint.py` 몫이다.
>
> ### 복합 구성 — `composite/` (ADR-026 결정 24 — 2026-12-16)
>
> **기획=Codex · 개발=Claude Code** 를 한 리포에 앉히는 **계약과 조립기**다.
> `src/harness_template/composite/` 에는 `.claude/` 도 `.codex/` 도 **없다** — 내용은
> 전부 옆 디렉토리에서 온다. 사본 없음 자체를 `tests/test_composite_harness.py` 가 지킨다.
>
> ```bash
> bash src/harness_template/composite/setup.sh <대상> [--dev <변형>]
> ```
>
> 이것을 짓다가 **인계 게이트의 fail-open 이 드러났다.** 전 판은 `planning-harness`
> 와 `.claude/bin` 을 **고정 문자열로** 봐서, 기획이 Codex 판이면 조건이 거짓이고
> **아무 출력 없이 exit 0** 이었다. 지금은 이름이 아니라 **검사기의 존재**로 찾는다:
>
> ```bash
> for PLAN_LINT in */.*/bin/plan_lint.py; do   # Claude 판·Codex 판·둘 다 — 같은 규칙
> ```
>
> 같은 이유로 PM 에이전트의 brief **거처도 도출**한다 (기획 하네스가 있으면 그쪽).
> 루트 `docs/product/` 와 기획 하네스의 것이 **둘 다 선언돼 있으면** 검사기가 보는
> 쪽과 사람이 쓰는 쪽이 갈리고, 갈린 날부터 게이트는 빈 집합을 판정한다.
>
> ### 기획과 개발이 **다른 PC** 라면 — `shared-space.json` (ADR-028 — 2026-12-19)
>
> 같은 리포를 양쪽에서 클론한다. 전송은 git 이 하므로 하네스가 맡는 것은 둘뿐이다:
> **brief 가 어디 사는가**(거처)와 **내 사본이 최신인가**(신선도).
>
> ```bash
> bash composite/setup.sh <대상> --shared develop|planning   # 기본 develop
> python3 <기획>/bin/plan_lint.py shared   # 거처 — 적지 않고 **묻는다**
> python3 <기획>/bin/plan_lint.py writer   # 쓸 수 있는 쪽 (기본 planning)
> ```
>
> **쪼개면 게이트가 조용히 꺼진다.** 2-PC 실측에서 기획 PC 가 brief 를 push 한 뒤
> 개발 PC 가 pull 하기 전에 돌리자 `targets` 가 **exit 2('문서 없음 — 정상')** 를
> 냈다. 게이트는 규칙대로 건너뛴다 — 아무도 거짓말하지 않았는데 결과가 거짓이고,
> 틀린 것은 "내가 보는 것이 최신" 이라는 전제다. 그래서 인계 게이트가 `targets`
> **앞에서** `sync-state --fetch` 를 부르고, 뒤처졌으면 판정을 **건너뛴다**.
>
> | 코드 | `targets` | `sync-state` |
> |---|---|---|
> | 0 | 문서 있다 | 원격과 같다 |
> | 1 | **배치 결함** (선언 둘·깨짐·미끼) | **뒤처졌다 — 멈춘다** |
> | 2 | 문서 없다 (정상) | 확인 불가 (오프라인·upstream 없음) |
>
> 1 과 2 를 묶지 않는 이유는 양쪽 다 같다 — 함께 막으면 **늘 막혀서 꺼지고**,
> 함께 통과시키면 **게이트가 거짓말을 한다**.

> **아직 안 닫힌 것**: Codex 세션 자체는 게이트를 부르지 않는다 (개발 세션을 닫을
> 때만 돈다). 그래서 **기획 PC 가 push 를 빠뜨린 것은 아무도 못 막는다** — 개발 PC
> 쪽은 `sync-state` 가 막지만 반대 방향은 로컬에서 전부 초록이다 (CI 가 진짜 배선
> 자리다). 루트에서 `codex` 를 띄우면 스킬이 안 보인다 (`.agents/skills` 는 위로만
> 훑는다). 실제 Codex 세션으로 검증하지 않았다 — 이 머신에 `codex` CLI 가 없다.

---

## 🔁 harness_template 동기화 정책

이 프로젝트는 자기 자신이 곧 "배포할 하네스"입니다. 따라서 `.claude/`,
`docs/adr/`, `CLAUDE.md` 같은 산출물을 변경할 때마다 메인 템플릿
`src/harness_template/claude.gstack/harness/`에 **즉시 미러링** 해야 합니다.

**동기화 대상:**
- `.claude/{agents,commands,hooks,skills,bin,rules}/` — 전체 미러
- `CLAUDE.md`, `docs/adr/*.md` — 전체 미러

**동기화 제외:**
- `.claude/state/` (checkpoints, learnings.jsonl, analytics.jsonl, freeze-dir.txt)
  — 프로젝트 로컬 상태이므로 템플릿에 들어가면 안 됨
- `settings.json` / `settings.local.json` / `host.json` — 머신·프로젝트 로컬 (ADR-015 결정 2)
- `feature_list.json` — 프로젝트별로 다르므로 템플릿엔 데모 샘플 유지
- `claude-progress.txt` — 세션 인계용
- `__pycache__/`, `*.pyc` — Python 캐시 — 환경별로 다르므로 미러에 들어가면 안 됨

**권장 미러링 명령** (F021 — 1차 미러는 loope 로 1:1, ADR-015):

```bash
# main → claude.loope (1:1, 로컬 파일 제외)
# 목록은 **손으로 적지 않는다** — 검사기가 비교하는 그 집합을 코드가 출력한다.
rsync -a --files-from=<(python3 .claude/bin/lint.py mirror-files) \
  .claude/ src/harness_template/claude.loope/harness/.claude/
```

> **왜 제외가 아니라 포함인가**: `--exclude` 패턴으로는 "git 이 추적하는 것만" 이라는
> 경계를 **표현할 수 없다**. 그래서 전 판(제외 목록을 내던 서브커맨드)은 표만 읽고 검사기는
> `표 ∩ git추적` 을 봐서 두 경계가 갈렸다 — 실측 rsync **113** vs 검사기 **83**,
> 차집합 30건이 전부 gitignored(`sessions.db`·`verify-loop/*.json`·`.F0xx.lock` 등).
> 포함 목록으로 바꾸니 83 = 83 이다. 소비자가 둘이어도 경계는 하나다.
>
> 그 전엔 목록이 아예 손으로 적혀 있었고 **코드와 달랐다** — `atlassian-targets.json`
> 제외가 빠져 있어서, 그대로 돌리면 머신 로컬 **Atlassian 허용 목록이 loope 로 복사**된다
> (3-C 철칙 위반). 같은 사실의 사본이 셋이었고 셋이 서로 달랐다.
>
> `--delete` 는 쓰지 않는다. loope 에만 있는 파일은 `check_ssot` 이 BLOCK 으로 잡는다.

> ### ⚠️ 하위 변형에 **일괄 복사(rsync·cp)를 쓰지 않는다**
>
> 오버레이는 **파일로도, 내용으로도** 존재한다 (ADR-015 결정 5). 일괄 복사는 파일 단위
> 제외만 지키고 **공유 파일 안의 변형군별 문단**을 뭉갠다. 2026-10-19 에 `reviewer.md` 를
> 그렇게 복사해 ① loop 서술이 비-loop 변형 5곳에 누수 ② (당시의) 동결 baseline 덮어쓰기
> ③ aif 2 사본의 의도된 차이 소실이 한 번에 났고, 그때 `lint --strict` 는 **0 BLOCK** 이었다.
>
> | 미러할 것 | 방법 |
> |---|---|
> | 전 변형 동일 파일 (축 ∅) | 복사해도 된다 |
> | **내용 오버레이 보유 파일** (`lint.py` 의 `_CONTENT_OVERLAY_AXES` — `reviewer.md`·`qa.md`·`coding-standards.md`·`retro.md`·`verify-loop.md`·SKILL 류·`cycle_driver.py` 등) | **복사 금지.** 같은 **삽입/치환**을 변형군마다 적용한다 |
> | ~~동결 (`claude/`·`openai/`)~~ | **해당 없음** — 트리와 가드가 함께 은퇴했다 (F048 / ADR-029) |
>
> 미러 뒤 `python3 .claude/bin/lint.py check --only=LINT-CO,LINT-SSOT,LINT-MR --strict`
> 로 확인한다. 어느 파일이 내용 오버레이인지는 외우지 말고 `_CONTENT_OVERLAY_AXES` 를 본다.

> **F020 meta-dev 오버레이는 폐기** — F021 전면 승격(main≡loope, ADR-015)에 흡수됨.

~~**`claude/` (baseline)은 의도적으로 동결**~~ · ~~**`openai/` 변형**~~ —
**둘 다 삭제됐다** (2026-12-21, F048 / ADR-029). Phase 0 스냅샷과 Codex 정적 산출물은
git 이력에 있고, 그것을 지키던 `LINT-FREEZE`·`freeze-manifest.json` 은 **같은 커밋에서
은퇴**했다. 대상 없는 가드는 상시 BLOCK 이 되고, 상시 BLOCK 은 꺼진다.

> Karpathy 4원칙의 **baseline 동기화 계약**(`reason: "karpathy"`)도 대상과 함께 사라졌다.
> 활성 3변형의 4원칙 정합은 `LINT-SSOT`(main ≡ loope)와 `LINT-CO`(내용 오버레이)가
> 그대로 본다 — 공백은 없다. 동결을 다시 도입한다면 해시 매니페스트를 고른 근거와
> `regenerate` 를 만들지 않은 근거는 ADR-015 결정 6 에 그대로 남아 있다.

---

## ⚡ 빠른 시작

### 새 프로젝트 시작 (초기화)
```
/project:init
```
→ Planner 에이전트가 기능 목록 생성, 환경 셋업, 초기 커밋까지 자동 진행

### 작업 세션 시작
```
/project:start-session
```
→ 이전 진행 상황 파악 → 다음 작업 선택 → 개발 시작

### 세션 마무리 (인계)
```
/project:handoff
```
→ 진행 파일 업데이트 → git 커밋 → 다음 세션을 위한 컨텍스트 저장

### 현재 상태 확인
```
/project:status
```

### 구조화된 세션 저장/복원 (Phase 1 업그레이드)
```
/project:context-save "<제목>"   # 현재 상태를 checkpoint 파일로 저장
/project:context-restore         # 가장 최근 checkpoint 복원
```

### 프로젝트 학습 누적 (Phase 1 업그레이드)
```
/project:learn                   # 최근 학습 20개 표시
/project:learn search <키워드>    # 학습 검색
/project:learn add               # 수동 학습 추가
/project:learn prune             # stale/conflict 정리
/project:learn stats             # 통계
/project:learn export            # CLAUDE.md 형식으로 내보내기
```

### 학습 **인출** — 배선과 관측 (F050 / ADR-030)

```bash
python3 .claude/bin/learn_recall.py feature F0XX     # Feature 질의(title+scope+AC 2건)로 인출
python3 .claude/bin/learn_recall.py recall "<질의>"   # 자유 문구로 인출
python3 .claude/bin/learn_recall.py capture-report    # 이번 세션 학습 포획 건수 (보고만)
python3 .claude/bin/learn_recall.py resolve <keyA> <keyB> --reason "…"  # LINT-LEARN 모순 해소
python3 .claude/bin/learn_recall.py self              # 경로·쓰기 가능 점검
```

> **대개 직접 부르지 않는다.** Feature 가 `in-progress` 로 **열리는 순간**
> `post-write-check.sh` 훅이 자동으로 인출한다 — 커맨드 문서에 "부르세요" 라고
> 적는 것은 배선이 아니기 때문이다 (`regenerate-index` 전례). 직접 부를 때는
> 이미 `in-progress` 인 Feature 를 **재개**할 때다 (훅이 의도적으로 침묵한다).
>
> **종료 코드를 세 갈래로 읽는다** — 0 인출 / 2 판정할 것 없음(매칭 0건·말뭉치 없음,
> 문구가 다르다) / **1 말뭉치를 읽지 못함**. 줄 하나라도 깨지면 **순위를 내지 않는다**.
>
> 호출은 `analytics.jsonl` 에 `learn_recall` 이벤트로 남고 `/project:retro` 가 센다.
> 2026-12-22 실측에서 **인출 이벤트가 0건**이었다 — 기제가 있어도 불리지 않으면
> 없는 것과 같고, 불렸는지조차 모르면 고칠 수도 없다 (`docs/measurements/`).

### 안전 모드 (Phase 1 업그레이드)
```
/project:freeze                  # 편집을 특정 디렉토리로 제한
/project:unfreeze                # 편집 경계 해제
/project:guard                   # 파괴 명령 차단 + 편집 경계 (통합)
```

### 자동화 파이프라인 (Phase 2 업그레이드)
```
/project:plan-full <요구사항>    # Planner→Architect→Reviewer 설계 체인
/project:ship                    # diff 분석 → 필요한 리뷰만 제안
/project:retro [--week|--month|--since FXXX]  # 회고 + 통계 + 학습 요약
```

### Cross-project 영구 지식 (Phase 3 업그레이드 — F005 Brain)
```
/project:brain-sync              # 현재 프로젝트를 ~/.harness/brain.db 에 동기화
/project:brain-search <질의>      # 모든 프로젝트의 learnings/ADRs/features 검색
/project:brain-search <질의> --project <slug> --type pitfall
/project:brain-stats             # 전체/프로젝트별 통계
/project:brain-list              # 등록된 프로젝트 목록
```

> Brain DB 는 사용자 홈 (`~/.harness/brain.db`, SQLite, Python stdlib) 에 저장된다.
> 외부 의존성 0, 옵셔널 — 호출하지 않으면 하네스 동작에 영향 없음.

### 디자인 감사 (Phase 4 업그레이드 — F007)

```
/project:design-review                       # 다운스트림 UI·문서 감사 (기본)
/project:design-review --scope=downstream --target=<경로>  # 특정 경로만
/project:design-review --scope=self          # 하네스 자체 정합성 감사
/project:design-review --rerun=BLOCK-XX      # 특정 BLOCK 항목 재검사
```

> design-review는 **읽기 전용** 감사 도구다. 코드를 수정하지 않으며, BLOCK 이슈는
> Developer 에이전트에 1건씩 원자적으로 위임한다.
> Reviewer(코드·보안·성능) → design-review(IA·A11Y·일관성) 순서로 실행한다.

### QA 브라우저 자동화 (Phase 4 업그레이드 — F008)

```
/project:qa-browser                        # 현재 호스트 + Playwright 감지
/project:qa-browser --scope=downstream     # downstream 프로젝트 QA (기본)
/project:qa-browser --feature=F001         # 특정 feature acceptance_criteria → Playwright 변환
/project:qa-browser --scope=self           # 하네스 자체 커맨드 IA·일관성 점검
/project:qa-browser --rerun=BLOCK-01       # 특정 BLOCK 재실행
```

> **필요 조건**: `npx playwright install` (선택적 의존성)
> 미설치 시 `python3 .claude/bin/qa_browser.py detect` → 안내 메시지 출력, 하네스 정상 동작.
> 스크린샷: `.claude/state/qa-browser/screenshots/` (gitignore)
> 실행 로그: `.claude/state/qa-browser/runs/` (gitignore)

### 산출물 정합성 헬스체크 (Phase 5 — F009)

```
/project:lint                              # 모든 검사기 실행
/project:lint --only=LINT-FL               # 특정 검사기만
/project:lint --strict                     # BLOCK 1건이라도 있으면 exit 1
/project:lint regenerate-index             # docs/index.md 갱신
/project:lint report                       # 마지막 실행 결과 재출력
```

> **호출 시점**: handoff 직전, 또는 새 feature 추가 후, 또는 ADR 작성 후.
> lint는 **거버넌스 정합성** (메타데이터·연결성) 만 검사. design-review (IA/A11Y/CON) 와 qa-browser (E2E) 와 책임 분리됨.
> 호출 안 하면 하네스 동작에 영향 없음 (옵셔널, hook-failure-tolerance).

### 디자인 시스템 결정 (Phase 7 — F011)

```
python3 .claude/bin/design_pick.py compare              # 4 브랜드 비교표 (정적)
python3 .claude/bin/design_pick.py recommend            # designer 에이전트 안내
python3 .claude/bin/design_pick.py apply apple          # tokens.json 생성 (선택된 brand)
python3 .claude/bin/design_pick.py apply claude --force # 기존 tokens.json 덮어쓰기
python3 .claude/bin/design_pick.py show                 # 현재 tokens.json 표시
python3 .claude/bin/design_pick.py self                 # 의존성·정합 점검
```

> **호출 기준**: UI 작업 시작 / 브랜드 스타일 변경 / 디자인 시스템 통합 검토
> 4 브랜드: Apple / Claude / Spotify / Tesla — `.claude/design/references/*-design.md`
> 출력: `.claude/design/tokens.json` (color/typography/radius/spacing/shadows/anti_patterns)
> design-review 가 tokens.json 기반 D. TOKEN 카테고리로 일관성 점검
> **claude.gstack.auto.design 변형 전용** (다른 변형엔 design_pick.py 없음)

---

### 다운스트림 백업 동기화 (Phase 6 — F010)

```
python3 .claude/bin/backup.py init                                  # 백업 리포 초기 설정 (대화형)
python3 .claude/bin/backup.py init --repo git@github.com:USER/REPO.git --branch PROJECT  # 비대화 설정
python3 .claude/bin/backup.py sync                                  # 산출물 동기화 (현재 워크트리 → 백업 브랜치)
python3 .claude/bin/backup.py status                                # 마지막 sync 정보 + 설정 표시
python3 .claude/bin/backup.py status --preview                      # 다음 sync 시 변경될 파일 미리보기
python3 .claude/bin/backup.py config show                           # 전체 설정 표시
python3 .claude/bin/backup.py config set backup_branch <name>       # 단일 필드 갱신
python3 .claude/bin/backup.py self                                  # 의존성·SSH·환경 점검
```

> **호출 시점**: 기능 완료 / phase 종료 / 다른 머신 작업 시작 전. 수동 트리거 전용 (handoff 자동 호출 없음).
> 백업 리포 패턴: **공유 리포 + 프로젝트별 브랜치** (예: william-woo/harness_backup → harness_update_agent 브랜치)
> 제외 대상: src/ (코드) + node_modules + secrets (`.env*`, 단 `.example/.template/.sample` 화이트리스트) + build artifacts + state runtime
> 안전 보장: 절대 force push 안 함, 인증 실패 시 친절 안내 + exit 0
> 호출 안 하면 하네스 동작에 영향 없음 (옵셔널, hook-failure-tolerance).

---

### LLM Wiki 지식 그래프 (Phase 8 — F012)

> **사용 가능 변형**: `claude.gstack.auto.design.wiki/` 만 (ADR-007 결정 1 + 결정 8).
> **외부 의존성 허용**: Obsidian / qmd / Marp (다른 5 변형은 외부 의존성 0 유지).
> **graceful degrade**: 외부 도구 미설치 시 ingest/lint/graph + grep query 는 stdlib 만으로 동작.

```
/project:wiki ingest                         # 모든 산출물 일괄 ingest + index 갱신
/project:wiki ingest --source=adr            # ADR 만 ingest
/project:wiki ingest --source-file=<path>    # 외부 .md 를 source 노드로
/project:wiki query "<검색어>"               # vault 검색 (qmd 있으면 BM25, 없으면 grep)
/project:wiki lint                           # vault 정합성 점검
/project:wiki lint --strict                  # dead-link 있으면 exit 1
/project:wiki graph --format=mermaid         # mermaid 텍스트 그래프
/project:wiki graph --format=dot             # DOT 텍스트 그래프
/project:wiki self                           # 셀프 dry-run (외부 도구 감지)

# 외부 도구 설치 (선택 — 검색·시각화 향상)
# autonomous 모드: 각 설치마다 사용자 ESCALATE 승인 필요
bash .claude/bin/wiki-setup.sh
```

### wiki 호출 기준

다음 중 하나라도 해당되면 `/project:wiki ingest` 실행을 권장한다:

- 새 feature 추가 또는 완료 시 (feature_list.json 변경 후)
- 새 ADR 작성 시 (docs/adr/ 변경 후)
- 외부 자료(논문·가스트·회의록)를 프로젝트 지식 베이스에 정리할 때
- 기존 산출물의 cross-reference 가 누락된 것 같을 때

`/project:wiki lint` 호출 시점: handoff 직전 + 새 노드 추가 후.

해당 없으면 wiki 호출 스킵 가능. **wiki 는 옵셔널** — 호출하지 않아도 하네스 동작에 영향 없음.

---

### 이종 에이전트 오케스트레이션 (Phase 9 — F013, orch 변형 전용)

> **사용 가능 변형**: `claude.gstack.auto.design.wiki.orch/` 만 (ADR-008 결정 1 + 결정 5).
> **single-host**: 모든 sub-agent 는 Claude Code Agent 도구(구 Task)로 spawn — 같은 컨텍스트 풀 공유.
> **리서치=researcher / 디자인=designer / 코딩=developer** 삼각형 + reviewer/qa supervisor 패턴.
> **단일 역할이면 해당 에이전트 직접 호출** — orchestrate 는 복합 요청용.
> d-2(로컬LLM)/d-3(분산)은 후속 ADR-009/ADR-010 가칭.

```
/project:orchestrate "<복합 요청>"          # 리서치→디자인→코딩→리뷰→QA 조건부 라우팅
/project:orchestrate "<요청>" --feature=F0XX # 특정 feature acceptance_criteria 기반 오케스트레이션
```

---

### 하네스 자가 실험 루프 (Phase 16 — F027, localllm 전용)

> **사용 가능 변형**: `localllm/` 만 (ADR-019 결정 5). 무인 스위트(적합도 함수) + `cycle_driver`
> (무인 드라이버) + 로컬 GPU(실험당 추가 과금 0) 가 모두 갖춰진 유일한 변형이기 때문이다.
> karpathy/autoresearch 이식 — **자동 채택은 실험 결과까지, 하네스 반영은 사람 승인**.

```
python3 .claude/bin/autoresearch.py init                  # program.md + 실험 공간
python3 .claude/bin/autoresearch.py run --experiments 3 --scenarios S06,S09 --repeats 2
python3 .claude/bin/autoresearch.py status                # 원장 + 챔피언 정책
python3 .claude/bin/autoresearch.py promote exp-003        # 근거·변경 표시 (미반영)
python3 .claude/bin/autoresearch.py promote exp-003 --yes  # 하네스 본체 반영 (사람 승인)
```

한 실험 = 베이스라인 측정 → 후보 제안(로컬 LLM) → 후보 측정 → 무결성 검사 → KEEP/DISCARD.
게이트·oracle·시나리오는 **불변**(해시 검사)이고, 후보 구간에 거짓 결과가 1건이라도 있으면
점수와 무관하게 **실격**이다. 실험 방향은 코드가 아니라 `program.md` 를 고쳐서 조종한다.

**호출 기준**: 스위트 재현율이 낮은 시나리오의 원인이 모델의 *작업 방식*으로 보일 때 / 유휴
시간에 로컬 GPU 를 개선 실험에 쓰고 싶을 때. 실험 1건은 스위트를 2회 돌리므로 비싸다 —
해당 없으면 호출하지 않는다.

---

### 항목형 rubric 판정 (Phase 17 — F028, aif 변형 전용)

> **사용 가능 변형**: `claude.aif` / `localllm.aif` 만 (ADR-020 결정 1). 전체 적용은 부모와의
> 차이를 구별할 수 없게 만들므로 전용 변형에 격리한다. RLAIF/CAI 문헌의 판정 설계 규율 이식.

```
python3 .claude/bin/aif_judge.py plan code-review --target src/x.py --repeats 3  # 판정 프롬프트
python3 .claude/bin/aif_judge.py record code-review --run F001-r1 --file j1.txt  # 검증·저장
python3 .claude/bin/aif_judge.py aggregate F001-r1                              # 앙상블 집계
python3 .claude/bin/aif_judge.py compare code-review --a before.py --b after.py  # 순서 교대
python3 .claude/bin/aif_judge.py auto code-review --target src/x.py --run r1     # 로컬 LLM 전용
```

judge 에게 종합 판단이 아니라 **항목별 met/unmet/na + 증거**를 요구한다. `met` 인데 `파일:행`
이나 인용이 없으면 그 항목은 무효(UNCERTAIN)이고, N회 판정의 표가 갈리면 **억지로 정하지 않고
에스컬레이션**한다. 산문형 rubric 은 사람이 읽는 기준으로 그대로 남는다 (교체 아님).

**호출 기준**: judge 판정의 재현성이 낮을 때 / 판정자가 약한 모델일 때 / 통과 여부가 중요한
게이트일 때. 판정 호출이 N배로 늘어나므로 그 외에는 산문형 rubric + verify-loop 로 충분하다.

---

### 멀티 호스트 관리 (Phase 3 업그레이드 — F006)

```
/project:host                    # 현재 호스트 정보 표시
/project:host set claude-code    # claude-code 설정 (기본값)
/project:host set openclaw       # openclaw 설정 (stub 안내 표시)
/project:host set codex          # codex 설정 (stub 안내 표시)
/project:host check              # 무결성 점검 (무회귀 확인)
```

> 호스트 감지 우선순위: 환경변수 `HARNESS_AGENT_TYPE` > `.claude/host.json` > 기본값 `claude-code`
> `.claude/settings.json` 은 절대 수정하지 않음 — Claude Code 공식 스키마 격리.
> stub 어댑터(openclaw/codex)는 차단하지 않고 안내만 출력.
> **[주의]** 현재 codex/openclaw는 stub 어댑터. `/project:host set` 으로 전환해도 `.claude/skills/SKILL.md` 본문은 변경되지 않음 (의도된 무회귀). openai/ 변형 자동 재생성은 codex 어댑터 실구현 후속 phase에서 가능.

---

## 📂 상태 파일 (.claude/state/)

Phase 1·2 업그레이드로 추가된 프로젝트 로컬 상태:

| 파일/디렉토리 | 용도 | git 포함 여부 |
|---|---|---|
| `.claude/state/checkpoints/*.md` | 구조화된 세션 인계 (`/project:context-save` 생성) | ✅ 커밋 대상 |
| `.claude/state/learnings.jsonl` | 프로젝트 학습 누적 로그 (JSONL) | ✅ 커밋 대상 |
| `.claude/state/analytics.jsonl` | handoff·session_end·review·**learn_recall** 이벤트 로그 (`/project:retro` 분석용) | ✅ 커밋 대상 |
| `.claude/state/learn-resolutions.jsonl` | `LINT-LEARN` 모순의 **해소 기록** — 사람의 판단이므로 팀이 공유한다 (F050) | ✅ 커밋 대상 |
| `.claude/state/freeze-dir.txt` | `/project:freeze` 경계 (세션 로컬) | ❌ gitignore |
| `.claude/state/qa-browser/` | qa-browser 스크린샷·실행 로그 (`/project:qa-browser` 생성) | ❌ gitignore |
| `.claude/state/qa-browser/screenshots/` | qa-browser 스크린샷 (binary — F008) | ❌ gitignore |
| `.claude/state/qa-browser/runs/` | qa-browser 실행 로그 (F008) | ❌ gitignore |
| `.claude/state/qa-browser/screenshots/.gitkeep` | 스크린샷 디렉토리 보존 마커 | ✅ 커밋 대상 |
| `.claude/state/qa-browser/runs/.gitkeep` | 실행 로그 디렉토리 보존 마커 | ✅ 커밋 대상 |
| `.claude/state/lint-last.json` | `/project:lint check` 결과 캐시 (`/project:lint report` 재출력용) | ❌ gitignore |
| `.claude/state/backup-last.json` | `backup.py sync` 결과 캐시 (status/commit/ts) | ❌ gitignore |

---

## 📝 claude-progress.txt 로그 컨벤션 (F009)

**신규 항목부터** 다음 prefix 형식을 권장:

```
## [YYYY-MM-DD HH:MM] <agent> | <짧은 제목>
... 본문 ...
```

예: `## [2026-05-21 14:30] developer | F009 세션 2 — 검사기 3종 + index`

이렇게 하면:
- `grep "^## \[" claude-progress.txt | tail -10` 으로 최근 10건 추출
- `/project:retro` 통계 향상

기존 `============================================================` 블록 형식도 호환 (마이그레이션 불필요).

---

## 🤖 에이전트 역할 분담

| 에이전트 | 트리거 | 주요 책임 |
|---|---|---|
| **Planner** | 프로젝트 초기, 기능 추가 요청 | 요구사항 분석, feature_list.json 관리, 우선순위 결정 |
| **Architect** | 새 컴포넌트 설계, 구조 변경 | 시스템 설계, 기술 선택, ADR 작성 |
| **Developer** | 실제 구현 | 코드 작성, 단위 테스트, 버그 수정 |
| **Reviewer** | 구현 완료 후 | 코드 품질, 보안, 성능 리뷰 |
| **QA** | 리뷰 통과 후 | E2E 테스트, 인수 검증, 기능 완료 마킹 |
| **researcher** | orch 변형 전용 — orchestrate 커맨드가 spawn | 외부 자료·내부 brain·산출물에서 정보 수집 → 합성 → 리서치 노트 (ADR-008 결정 2) |

**에이전트 호출 방법:**
```
# 특정 에이전트에게 위임
Use the planner agent to break down this feature: [기능 설명]
Use the developer agent to implement: [구현 내용]
Use the qa agent to verify: [검증 대상]
```

> **Reviewer vs design-review 분리**:
> Reviewer는 코드 품질·보안·성능을, design-review는 정보 구조·접근성·일관성을 담당한다.
> 두 도구가 동시에 필요한 경우 **Reviewer를 먼저, design-review를 나중에** 실행한다
> (동작하는 코드의 디자인을 평가하는 것이 자연스럽기 때문).

---

## 📏 필수 코딩 규칙

> **이 규칙들은 모든 에이전트가 반드시 따라야 합니다.**

### 진행 관리
- `claude-progress.txt`를 세션 시작 시 반드시 읽을 것
- `feature_list.json`의 기능 상태는 `passes` 필드만 수정 (삭제/편집 금지)
- 작업 완료 시 반드시 git commit (설명적인 커밋 메시지 사용)
- 미완성 상태로 세션 종료 금지 — 항상 mergeable 상태 유지

### 코드 품질
- 함수/클래스에 반드시 docstring 작성
- 새 기능에는 반드시 단위 테스트 포함
- PR 전 `Reviewer` 에이전트 리뷰 필수
- 기능 완료 전 `QA` 에이전트 E2E 검증 필수

### 금지 사항
- ❌ feature_list.json에서 테스트 항목 삭제
- ❌ 테스트 없이 기능 완료 마킹
- ❌ 미완성 코드를 main 브랜치에 커밋
- ❌ **한 에이전트가** 여러 기능 동시 구현 (한 번에 하나씩)
  - 예외: `/project:parallel` 의 supervisor 는 **서로 겹치지 않는** feature 를
    여러 sub-agent 에 **동시에** 맡긴다. 그래도 developer 하나는 여전히 feature
    하나만 맡으므로 위 규칙은 깨지지 않는다 (F046 / ADR-027)
  - 겹치지 않음의 기준은 `scope` 선언이고, **선언이 없으면 병렬하지 않는다**

---

## 🔨 주요 명령어

<!-- TODO: 프로젝트에 맞게 수정 -->
```bash
# 개발 서버 시작
npm run dev

# 테스트 실행
npm test

# 빌드
npm run build

# 린트
npm run lint

# 타입 체크
npm run typecheck
```

---

## 📝 세션 시작 체크리스트

에이전트가 새 세션을 시작할 때 **반드시** 다음 순서로 진행:

1. `claude-progress.txt` 읽기 (이전 세션 내용 파악)
2. `git log --oneline -10` 실행 (최근 변경 확인)
3. `feature_list.json` 읽기 (완료/미완료 기능 확인)
4. 개발 서버 실행 및 기본 동작 확인 (`init.sh`)
5. 가장 높은 우선순위의 미완료 기능 선택
6. **한 번에 하나의 기능만** 구현 — 단, 여럿을 돌릴 수 있는지 먼저 물어본다:
   `python3 .claude/bin/parallel.py plan` (exit 2 면 병렬할 것이 없다는 뜻이고 정상)

---

## 📊 feature_list.json 필드 설명

| 필드 | 관리 주체 | 값 |
|---|---|---|
| `passes` | **QA 에이전트만** | `false` → `true` (절대 삭제 금지) |
| `status` | 각 에이전트 | `todo` → `in-progress` → `review` → `qa` → `done` |
| `dependencies` | Planner | 선행 Feature ID 목록 |

**status 전환 규칙:**
- `todo` → `in-progress`: Developer/Architect 세션 시작 시
- `in-progress` → `review`: Developer 구현 + 테스트 완료 시
- `review` → `qa`: Reviewer APPROVED 시
- `qa` → `done`: QA PASS 시 (passes: true와 동시)

---

## 🏗️ Architect 에이전트 호출 기준

다음 중 하나라도 해당되면 Developer 시작 전 Architect를 먼저 호출:

- 새로운 DB 테이블/스키마가 필요한 기능
- 새로운 외부 API 연동
- 기존 모듈 간 의존성 변경
- 3개 이상의 파일에 걸친 구조적 변경
- 보안/인증 관련 기능

해당 없으면 Developer가 바로 구현 시작 가능.

---

## 🎨 design-review 호출 기준

다음 중 하나라도 해당되면 `/project:design-review` 실행을 권장한다:

- UI 컴포넌트·페이지 추가 또는 수정
- 디자인 시스템 토큰·컴포넌트 변경
- 정보 구조(IA) 재배치 또는 내비게이션 변경
- 새로운 폼·인터랙션 패턴 도입
- 셀프 모드: ADR 작성·수정 후 하네스 자체 정합성 점검 시

해당 없으면 (예: 순수 로직·API·테스트만 변경) design-review 스킵 가능.
**Reviewer 리뷰가 선행**되어야 design-review가 의미 있다.

---

## 🌐 qa-browser 호출 기준

다음 중 하나라도 해당되면 `/project:qa-browser` 실행을 권장한다:

- UI 컴포넌트·페이지의 E2E 동작 검증 (로그인, 폼 제출, 라우팅 등)
- acceptance_criteria 가 "이메일/비밀번호로 로그인 가능" 같은 동작 기술 포함
- design-review (정적) 통과 후 동적 렌더링·인터랙션 추가 검증 시
- 셀프 모드: ADR-003 관련 파일 변경 후 정의 정합성 점검

해당 없으면 (예: 순수 로직·API·테스트만 변경) qa-browser 스킵 가능.
**design-review 가 먼저** 통과되어야 qa-browser 가 의미 있다.
**QA 에이전트가 qa-browser 를 호출**하는 패턴이 권장된다 (passes 권한은 QA 단독).

### QA 브라우저 호출 기준

feature의 `acceptance_criteria`에 다음 중 하나가 있으면 `/project:qa-browser` 호출:
- URL 방문 / 페이지 탐색
- 버튼 클릭 / 폼 입력 / 제출
- 화면에 텍스트 노출 여부 확인
- 스크린샷 비교
- 라우팅·네비게이션 확인

해당 없으면 단위 테스트 + Reviewer로 충분 — Playwright 불필요.

---

## 💾 backup-sync 호출 기준

다음 중 하나에 해당하면 `python3 .claude/bin/backup.py sync` 권장:

- 새 Feature(FXXX) 완료 (`status: done`, `passes: true`) 직후
- Phase 마일스톤 도달 (예: Phase 5 완료)
- 다른 머신에서 작업 이어갈 예정
- 팀원과 산출물 공유 필요
- 중요한 ADR / 설계 문서 작성·갱신 후
- handoff 직전 (수동 — 자동 호출 X)

해당 없으면 (예: 소규모 수정·실험) backup-sync 스킵 가능.
**전제 조건**: `init` 으로 `backup_repo` 설정 완료. SSH 키가 ssh-agent 에 등록.

---

## 🎨 design-pick 호출 기준

다음 중 하나에 해당하면 `/project:design-pick` 권장:

- 새 UI 컴포넌트 / 페이지 추가
- 브랜드 스타일 일관성 검토
- 디자인 시스템 통합 (기존 컴포넌트 + 신규 토큰)
- 다운스트림 프로젝트 UI 작업 시작 (initial setup)

해당 없으면 (예: 백엔드 API / CLI 도구) design-pick 스킵.
**design-review (F007) 와 책임 분리**: design-pick 은 토큰 *선택*, design-review 는 적용된 토큰 *감사*.

---

## 🔀 orchestrate 호출 기준

다음 중 하나에 해당하면 `/project:orchestrate` (orch 변형 전용):

- 복합 요청 — 리서치 + 디자인 + 코딩 등 여러 역할이 함께 필요한 요청
- 신규 기능 end-to-end — 조사부터 QA까지 한 흐름으로 실행하고 싶을 때
- 신규 외부 API / 모르는 서비스 도입 (researcher 가 먼저 조사 후 developer 에 전달)

해당 없으면 (단순 버그 수정, 단일 역할) 해당 에이전트 직접 호출.
`/project:plan-full` (설계 체인) 과 보완적 — plan-full 이 Feature+ADR 을 만들면, orchestrate 가 실행 라우팅.

**orch 변형 전용**: `claude.gstack.auto.design.wiki.orch` 변형에서만 동작.
다른 변형에서 호출 시 orchestrate.md / researcher.md 가 없어 명령 미인식.

---

## 🧭 product-cycle 호출 기준 (Phase 13 — F018, claude.productmgr 전용)

다음 중 하나에 해당하면 `/project:product-cycle` (PM 주도 통합 라이프사이클):

- **아이디어 → 출시**를 한 흐름으로 (제품 발견부터 배포 게이트까지)
- 제품 관점(사용자·가치·**성공지표**)이 중요한 신규 기능
- 기획·설계·개발·검증이 모두 필요한 복합 제품 작업

해당 없으면:
- 단일 역할(버그 수정 등) → 해당 에이전트 직접 호출
- 실행 라우팅만(제품 brief 불필요) → `/project:orchestrate`
- 설계 체인만 → `/project:plan-full`

**5단계**: 기획(product-manager→planner) → 설계(architect/designer) → 개발(developer) →
검증(reviewer→qa) → 배포(lint→ship→backup-sync). PM 이 성공지표 기준으로 각 단계 게이트.
**배포**=하네스 게이트, 실제 prod CI/CD 는 다운스트림 위임.
**중간 진입**: `--from=<plan|design|develop|verify|deploy>` 로 설계/개발/검증부터 시작 가능 (PM 이
상위 산출물 존재 점검 + brief 없으면 acceptance_criteria 를 성공지표로 채택하는 경량 intake). `--to=` 로 조기 종료.

**claude.productmgr 변형 전용**: 다른 변형엔 product-manager.md / product-cycle.md 가 없어 미인식.

---

## 🤝 consortium 호출 기준 (Phase 14 — F019, claude.productnw 전용, d-3)

다음 중 하나에 해당하면 `/project:consortium` (분산 멀티팀 컨소시엄):

- 여러 팀/조직이 **한 제품을 분담**해 만들 때 (팀별 전문성 분리)
- 단계별로 다른 팀이 담당 (예: A팀 기획·PM, B팀 디자인, C팀 개발) — 멀티팀 product-cycle
- 팀 간 메시지로 작업을 핸드오프·통합해야 할 때

해당 없으면:
- 한 팀 내 통합 흐름 → `/project:product-cycle`
- 한 팀 내 실행 라우팅 → `/project:orchestrate`

**정직한 범위**: 메시지 계약(JSON 스키마) + 로스터 + 로컬 큐(inbox/outbox)는 **stdlib 로 실재 동작**.
**Slack 게이트웨이는 발신·수신 모두 실구현**(stdlib 폴링)이다. Teams·Telegram 은
2026-09-23 에 제거했다 (ADR-013 결정 5-bis). 자격증명(#3-A) 발급만 사용자·다운스트림 몫이다.
자격증명 없이도 로컬 큐로 컨소시엄 흐름을 검증할 수 있다 (graceful degrade).
팀 내부는 single-host(d-1), 팀 **사이**만 계약 연결 — d-3 의 정직한 경계 (ADR-012).

**claude.productnw 변형 전용**: 다른 변형엔 consortium.py / consortium.md 가 없어 미인식.

---

## 🪞 메인 ↔ 변형 미러 정책 (16 변형 계보 — **활성 3**)

> **상태** 열이 2026-10-23 축소의 결과다. `deprecated` 행은 2026-12-21 에 **삭제됐다** (F048 / ADR-029) — 트리는 없고 **git 이력이 보관소다**. 행을 남기는 이유는 ADR·측정 문서가 이 이름들로 참조하기 때문이다.
> 행을 지우지 않는 이유는 ADR·측정 문서가 이 이름들로 참조하기 때문이다.

| 변형 | 상태 | 미러 정책 | 자율 | 디자인 | wiki | orch | 외부 의존성 |
|---|:-:|---|:-:|:-:|:-:|:-:|:-:|
| ⓐ `claude/` (baseline) | deprecated | Karpathy 만 | ❌ | ❌ | ❌ | ❌ | 0 |
| ⓑ `claude.gstack/` (표준) | deprecated | autonomous 오버레이 4 파일 제외 | ❌ | ❌ | ❌ | ❌ | 0 |
| ⓑ′ `claude.gstack.auto/` (자율) | deprecated | main − design~loop 오버레이 (F021 후) | ✅ | ❌ | ❌ | ❌ | 0 |
| ⓑ″ `claude.gstack.auto.design/` (자율+디자인) | deprecated | main − wiki~loop 오버레이 | ✅ | ✅ | ❌ | ❌ | 0 |
| ⓑ‴ `claude.gstack.auto.design.wiki/` (자율+디자인+wiki) | deprecated | main − orch~loop 오버레이 + 외부 의존성 예외 | ✅ | ✅ | ✅ | ❌ | **허용** (Obsidian/qmd/Marp) |
| **ⓑ⁗ `claude.gstack.auto.design.wiki.orch/`** (자율+디자인+wiki+orch) | deprecated | wiki 변형 1:1 + orch 오버레이 | ✅ | ✅ | ✅ | ✅ | **허용** (wiki 상속) |
| **ⓑ⁵ `localllm/`** (d-2 — 로컬 LLM) | **활성** | **loope 계보 + d-2 오버레이** (F023 승격). **OpenCode + 로컬 LLM 구동** | ✅ | ✅ | ✅ | ✅ | **허용** (OpenCode/Ollama) |
| **ⓑ⁶ `claude.hermes/`** (영속기억·자가진화) | deprecated | orch 변형 1:1 + hermes 오버레이 (FTS5 세션검색 + 스킬 자동생성/self-improve) | ✅ | ✅ | ✅ | ✅ | **허용** (wiki 상속, hermes 기능은 stdlib) |
| **ⓑ⁷ `claude.productmgr/`** (PM 주도 통합 SDLC) | deprecated | hermes 변형 1:1 + pm 오버레이 (product-manager + product-cycle) | ✅ | ✅ | ✅ | ✅ | **허용** (hermes 상속, pm 오버레이는 stdlib/문서) |
| **ⓑ⁸ `claude.productnw/`** (분산 멀티팀 컨소시엄, d-3) | deprecated | productmgr 변형 1:1 + nw 오버레이 (consortium 계약/로스터/큐 + Slack 게이트웨이 실구현) | ✅ | ✅ | ✅ | ✅ | **허용** (productmgr 상속, nw 오버레이는 stdlib/문서) |
| **ⓑ⁹ `claude.loope/`** ★ (loop engineering — Loop 2+4) | **활성** | **메인과 1:1 (SSOT, F021/ADR-015)** — loop 오버레이(verify_loop+hill_climb+rubrics) 보유 | ✅ | ✅ | ✅ | ✅ | **허용** (productmgr 상속, loop 오버레이는 stdlib/문서) |
| **ⓑ¹⁰ `claude.aif/`** (판정 설계 — RLAIF/CAI 규율) | deprecated | loope 1:1 + aif 오버레이 (항목형 rubric + 증거강제 + 앙상블 + UNCERTAIN) | ✅ | ✅ | ✅ | ✅ | **허용** (loope 상속, aif 오버레이는 stdlib/문서) |
| **ⓑ¹¹ `localllm.aif/`** (d-2 + 판정 설계) | deprecated | localllm 1:1 + aif 오버레이 — **A/B 수치 비교가 가능한 유일한 aif 변형** | ✅ | ✅ | ✅ | ✅ | **허용** (localllm 상속) |
| **ⓑ¹² `localllm.nem/`** (d-2 + nemotron) | deprecated | localllm 1:1 + 모델 축만 교체 — `nemotron-3-nano:30b` 단일, 추론 예산 자동 등재 | ✅ | ✅ | ✅ | ✅ | **허용** (localllm 상속) |
| **ⓑ¹³ `claude.vela.v0.1/`** ★ (배포 단위 — vela 계보) | **활성** | loope 1:1 + **Atlassian 오버레이** (Jira·Confluence 연동, 공식 MCP + 멱등성 코드) | ✅ | ✅ | ✅ | ✅ | **허용** (loope 상속 + Atlassian MCP) |
| ⓒ `openai/.codex/` (codex stub) | deprecated | 정적, Karpathy 만 | ❌ | ❌ | ❌ | ❌ | 0 |

> **claude.loope 변형 (F020)**: productmgr 변형 복사 + loop 오버레이 (ADR-014). LangChain
> "loop engineering"(Swyx, the art of stacking loops)의 **Loop 2(검증 루프)** 를 하네스에 이식.
> Reviewer→NEEDS REVISION→재시도 + QA 게이트의 **암묵 rubric·비코드화 재시도 상태**를 `verify_loop.py`
> + `.claude/rubrics/` 로 명시·유계화. 라이브러리(LangChain/LangGraph)는 미채택(zero-dep·실행모델·SaaS
> 이유), **규율만 이식**. grader 결정론(lint/design-review/qa-browser) vs judge(reviewer/qa) 구분 +
> revision 3회 자동 에스컬레이션 (산문 규칙의 코드화).

> **claude.productnw 변형 (F019 / d-3)**: productmgr 변형 복사 + nw(컨소시엄) 오버레이 (ADR-012).
> 여러 팀이 각자 멀티 에이전트 하네스를 두고 **팀 간 메시지 계약**으로 통신하며 통합 제품을 만드는
> 분산 컨소시엄. `consortium.py` 가 ① 메시지 계약(JSON: from/to-team·role·cycle-id) ② 로스터(팀·에이전트
> 등록) ③ 로컬 큐(inbox/outbox) 를 **stdlib 로 실재 구현**하고, **Slack 게이트웨이는
> 발신·수신 모두 실구현**(polling — ADR-013 결정 5·5-bis). 팀 내부는
> single-host(d-1), 팀 사이만 계약 연결. d-3 의 정직한 경계 (ADR-008 가 보류했던 단계의 PoC).

> **claude.productmgr 변형 (F018)**: hermes 변형 복사 + pm 오버레이 (ADR-011). **Product Manager
> 에이전트**가 사용자와 협력해 제품 발견·요구·성공지표를 정의하고, `/project:product-cycle` 로
> **기획→설계→개발→검증→배포** 전 과정을 supervisor 로 조율. PM=why·what(제품 brief) /
> planner=feature 분해. 배포=하네스 게이트(lint→ship→backup), 실제 prod CI/CD 는 다운스트림.

> **claude.hermes 변형 (F016)**: NousResearch/hermes-agent 패턴 이식 (ADR-010). orch 변형 복사 +
> ① FTS5 세션 검색(`session_search.py`) ② 스킬 자동생성/self-improve(`skill_forge.py`)
> ③ agentskills.io 표준 적합성. hermes 3종 기능은 **stdlib only** (Hermes 의 메시징 게이트웨이 등
> 무거운 부분은 미이식 — 개인비서 영역이라 SDLC 하네스 목적과 불일치). 기존 스킬은 이미 표준 호환(6/6 PASS).

> **localllm 변형 (F015 / d-2, F023 loope 계보 승격)**: Claude Code 가 아니라 **OpenCode(오픈소스
> agent framework) + 로컬 LLM(Ollama)** 으로 하네스를 구동하는 변형 (loope 계보 + d-2 오버레이 — ADR-017).
> 호스트 어댑터 `opencode.py` 가 `.claude/agents/*.md` 를 OpenCode 포맷 `.opencode/agent/*.md`
> (`mode: all` + permission deny-list) 로 변환한다. 단일역할(developer/reviewer/qa)은 로컬 14B 로
> 즉시 가능, 멀티스텝 오케스트레이션은 32B+ 필요 (측정 04 / docs/poc/MODEL-GRADES.md).

**자율 오버레이 4 파일** (claude.gstack 에서 제외):
- `.claude/agents/gatekeeper.md`
- `.claude/hooks/pre-bash-auto-boundary-check.sh`
- `.claude/settings.json` 의 `Bash(*)` 권한
- `CLAUDE.md` 의 "Autonomous Mode" 섹션

**디자인 오버레이** (claude.gstack.auto.design + wiki + orch 변형에 존재):
- `.claude/agents/designer.md`
- `docs/design-references/` 4 파일
- `.claude/bin/design_pick.py`
- `.claude/commands/design-pick.md`

**wiki 오버레이** (claude.gstack.auto.design.wiki + orch 변형에 존재 — F012 신설):
- `.claude/bin/wiki.py`
- `.claude/bin/wiki-setup.sh`
- `.claude/commands/wiki.md`
- `wiki/` vault 디렉토리

**orch 오버레이** (claude.gstack.auto.design.wiki.orch + localllm 에 존재 — F013 신설):
- `.claude/agents/researcher.md`
- `.claude/commands/orchestrate.md`
- `.claude/state/orch/` (핸드오프 디렉토리)
- `docs/orch-examples/` (흐름 예시 시나리오)

**d-2 오버레이** (localllm 에만 — F015 신설):
- `.opencode/AGENTS.md` (OpenCode 프로젝트 컨텍스트 — CLAUDE.md 상당, 4대 차이 명시)
- `.opencode/agent/*.md` (render-agents 산출물 — `.claude/agents/` 변환본)
- `.opencode/commands/*.md` (render-commands 산출물 — `.claude/commands/` 변환본, F023)
- `.claude/bin/opencode-setup.sh` (OpenCode 설치 + Ollama provider 설정)
- `.claude/bin/cycle_driver.py` (결정론 supervisor — SDLC 사이클 무인 드라이버, F025/ADR-018)
- `.claude/bin/autoresearch.py` (자가 실험 루프 — 스위트를 적합도 함수로, F027/ADR-019)
- `.claude/policy/` (역할 지시 오버레이 — **사람이 승인한 것만**, autoresearch 승격 대상)
- `docs/poc/` (측정 01~09 + SUMMARY + MODEL-GRADES)
- coding 스킬 "상대경로 우선" 보강

**hermes 오버레이** (claude.hermes + claude.productmgr + claude.productnw + claude.loope + localllm 에 존재 — F016 신설·F023 확장):
- `.claude/bin/session_search.py` (FTS5 세션 검색 — cross-session recall)
- `.claude/bin/skill_forge.py` (스킬 자동생성/self-improve + agentskills.io 검증)
- `.claude/commands/session-search.md`, `.claude/commands/skill-forge.md`

**pm 오버레이** (claude.productmgr + claude.productnw + claude.loope + localllm 에 존재 — F018 신설·F023 확장):
- `.claude/agents/product-manager.md` (제품 발견·요구·성공지표·로드맵 + 라이프사이클 supervisor)
- `.claude/commands/product-cycle.md` (기획→설계→개발→검증→배포 PM 주도 통합 흐름)
- `.claude/state/product-cycle/` (사이클 핸드오프 디렉토리)

**nw(컨소시엄) 오버레이** (claude.productnw 에만 — F019 신설):
- `.claude/bin/consortium.py` (메시지 계약 + 로스터 + 로컬 큐 + Slack 게이트웨이 발신·수신 실구현 — stdlib 폴링)
- `.claude/commands/consortium.md` (팀 등록→메시지→핸드오프, d-3 정직한 범위)
- `.claude/state/consortium/` (roster.json + inbox/outbox 핸드오프 디렉토리)

**loop(검증 루프) 오버레이** (claude.loope + localllm 에 존재 — F020 신설·F023 확장):
- `.claude/bin/verify_loop.py` (rubric + 재시도/판정 상태 + 에스컬레이션 — stdlib)
- `.claude/rubrics/{code-review,qa-acceptance}.md` (명시 rubric)
- `.claude/commands/verify-loop.md`, `.claude/state/verify-loop/` (루프 상태)

**aif(판정 설계) 오버레이** (claude.aif + localllm.aif 에만 — F028 신설):
- `.claude/bin/aif_judge.py` (항목형 rubric 판정 — 증거 검증 + 앙상블 + UNCERTAIN, stdlib)
- `.claude/rubrics/{_items-schema,code-review.items,qa-acceptance.items}.md` (RaR 형식 채점표)
- `.claude/commands/aif-judge.md`, `.claude/state/aif/` (판정 기록)
- (localllm.aif 만) `cycle_driver` 의 `_aif_findings` — 항목형 앙상블 결과를 judge 입력에 주입
- (localllm.aif 만) `tests/judge_variance.py` + `docs/poc/measurements/10-aif-judgment.md` (실측)

**모델 축 분기 변형** (F030 신설 — 오버레이가 아니라 **모델만 다른 형제**):
> ⚠️ **2026-10-23 정정**: "모델만 다르다" 는 **현재 사실이 아니다.** 실측상
> `localllm.nem` 에만 있는 파일이 3건이다 — `.claude/policy/qa.md` ·
> `.claude/policy/reviewer.md` · `tests/finetune_readiness.sh`. 셋 다 어느
> `_*_OVERLAY_FILES` 에도 없어 LINT-MR 이 지키지 못한다. 이 셋이 nem 오버레이면
> 등재하고 아니면 정리한다 — **존재 축 가드(F038)** 가 처분한다.
- `localllm.nem/` — `nemotron-3-nano:30b` 단일 (전 9 역할). 후속 `localllm.gem/` = gemma 기반
- 부모 `localllm/` 은 qwen2.5 2 티어로 **그대로 유지** — 대조군이 사라지면 측정 01~09 가 해석 불가가 된다
- **추론 모델 관문** (ADR-021): nemotron·gemma 는 도구 호출 **전에** 추론 토큰을 쓴다. 전역 설정에
  `limit: {context, output}` 이 없으면 추론 중간에 잘려 도구 호출이 **0건**이 된다 (`finish=length`).
  `opencode-setup.sh` 가 등재·보정을 자동 처리. `limit` 은 두 필드를 **모두** 요구 — 하나만 넣으면
  OpenCode 가 `Configuration is invalid` 로 전 실행을 거부한다
- 오버레이 프로필은 부모와 동일하므로 **`_VARIANTS_WITH_*` 중 `localllm` 을 포함하는 것 전부**에
  함께 등재한다. **수를 적지 않고 집합을 이름으로 가리킨다** — 세는 명령조차 세는 대상이
  어긋나면 또 틀린다 (경위는 7차 리뷰 커밋 메시지)

**vela 버전 계보** (F032 신설 — ADR-023):
- **배포 단위 변형은 `claude.vela.v<major>.<minor>`** 로 명명한다. 첫 릴리스는 `claude.vela.v0.1`
  (`claude.loope` 1:1 복사에서 출발)
- 기능 서술 이름(`claude.gstack.auto.design.wiki.orch`)은 **계보를 드러내는 축**으로,
  축 접미사(`.aif` 판정 / `.nem` 모델 / `localllm` 호스트)는 **실험 격리 축**으로 그대로 유지한다.
  **기존 이름을 개명하지 않는다** — ADR·측정 문서의 참조가 전부 깨진다
- **v0.1 에서 SSOT 는 여전히 `claude.loope`** 다. vela 는 그 위의 배포 스냅샷이다.
  둘의 장기 관계(매 릴리스 복사 vs SSOT 이관)는 v0.2 착수 시 재검토한다
- **Atlassian 오버레이** (vela 전용 — LINT-MR-15): 공식 MCP 커넥터를 쓰므로 **API 래퍼를
  만들지 않고**, `atlassian_map.py` 가 멱등성(중복 발행 방지)만 결정론으로 담당한다.
  **우리 리포가 SSOT**, Atlassian 은 발행 대상 — 역반영 금지. 발행은 **PR 과 같은 승인 층위**

회귀 방지: `lint.py check --only=LINT-SSOT` (main ≡ loope 내용 정합, ADR-015)
+ `--only=LINT-CO` (**내용** 오버레이 — 공유 파일 안의 변형군별 사본, ADR-015 결정 5)
+ `--only=LINT-MR` (변형 오버레이 격리 — **파일** 단위) 로 자동 가드.
규칙 번호·개수는 적지 않는다 (세려면 `grep -c "MR-[0-9]*:" .claude/bin/lint.py`) — 적어 둔 번호가 세 번 낡았다.

---

## 🖥️ 로컬 LLM 어댑터 — render-agents (Phase 11 — F015, localllm/opencode 전용)

> **사용 가능 변형**: `localllm/` (d-2 PoC) — OpenCode + 로컬 LLM(Ollama) 구동.
> 호스트 어댑터 `opencode.py` 가 Claude Code agent 정의를 OpenCode 포맷으로 변환한다.

```
# .claude/agents/*.md → .opencode/agent/*.md 변환 (OpenCode 포맷)
HARNESS_AGENT_TYPE=opencode python3 .claude/bin/host.py render-agents
HARNESS_AGENT_TYPE=opencode python3 .claude/bin/host.py render-agents --agents-out <경로>

# .claude/commands/*.md → .opencode/commands/*.md 변환 (F023 — ADR-017)
HARNESS_AGENT_TYPE=opencode python3 .claude/bin/host.py render-commands

# OpenCode + Ollama 환경 설정 (전역 설치 — autonomous #3-B 승인 필요)
bash .claude/bin/opencode-setup.sh
opencode agent list                                       # 변환된 agent 인식 확인
opencode run --agent developer --model ollama/<model> "<요청>"   # 단일역할 직접 호출
```

> **변환 규칙** (ADR-009): `name:` 드롭(파일명=agent명), `model:` 드롭(`--model`/opencode.jsonc),
> `description:` 유지, `tools:` allow-list → `permission:` **deny-list 역변환**, `mode: all` (측정 04 보정),
> 도구명 매핑 `write/multiedit → edit`. claude-code/codex/openclaw 어댑터는 render-agents 미지원 안내만 출력.
> **모델 등급**: 단일역할 14B / 멀티스텝 오케스트레이션 32B+ (docs/poc/MODEL-GRADES.md).

---

## 🔗 참고 문서

- [아키텍처 결정 기록](./docs/adr/)
- [코딩 컨벤션](.claude/rules/coding-standards.md)
- [Git 컨벤션](.claude/rules/git-conventions.md)
