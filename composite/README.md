# 🧬 복합 하네스 — 기획은 Codex, 개발은 Claude Code

한 리포에서 **기획을 OpenAI Codex 로, 개발을 Claude Code 로** 하는 구성이다.
두 하네스는 이미 각각 존재하고, 여기 있는 것은 **둘을 한 리포에 앉히는 계약과
조립기**뿐이다.

```bash
bash composite/setup.sh ~/work/my-product
```

---

## 🚫 이 디렉토리는 하네스를 들고 있지 않다

```
composite/
├── README.md        ← 지금 읽는 파일 (계약)
├── setup.sh         ← 조립기
└── AGENTS.md.tpl    ← 대상 루트에 놓일 Codex 진입 포인터
```

`.claude/` 도 `.codex/` 도 없다. **복합 구성은 합성이지 복사가 아니다** — 사본을
두면 변형을 고칠 때마다 여기도 맞춰야 하고, 맞추지 않은 날부터 갈린다. 이 리포가
반복해서 겪은 실패라 되풀이하지 않는다.

조립기가 가져오는 것:

| 가져오는 것 | 출처 | 대상 |
|---|---|---|
| 개발 하네스 | `<변형>/harness/` | 대상 **루트** |
| 기획 하네스 | `planning-harness-openai/` | 대상의 **같은 이름 하위 디렉토리** |
| 루트 진입 포인터 | `composite/AGENTS.md.tpl` | 대상의 `AGENTS.md` (있으면 안 건드린다) |

개발 변형은 **기본값도 목록도 여기 적지 않는다** — `setup.sh -h` 가 둘 다 도출해서
출력한다 (`--dev <없는이름>` 도 목록을 낸다). 적어 두면 기본을 바꾸는 날 이 문서만
옛 이름으로 남고, 그 거짓말은 아무도 안 잡는다.

```bash
bash composite/setup.sh -h                         # 기본값 + 고를 수 있는 목록
bash composite/setup.sh ~/work/my-product --dev <변형>
```

### 지우지 않는다

조립기에는 `rm`·`rmdir`·`find -delete` 가 한 번도 나오지 않고, 그것이 의도다.
기본은 **기존 파일을 덮지도 않는다**(`cp -n`). 다시 돌리면 빠진 것만 채워진다.
덮으려면 `--update` 를 명시한다.

---

## 🧭 두 호스트 경계 — **서로의 지침을 못 본다**

복합 구성이 성립하는 이유는 두 호스트의 **발견 경로가 겹치지 않기** 때문이다.
이것이 이 구성의 전부이므로, 기제를 그대로 적는다.

| | Claude Code (개발) | Codex (기획) |
|---|---|---|
| 루트 지침 | `$CLAUDE_PROJECT_DIR/CLAUDE.md` | `AGENTS.md` — git 루트부터 현재 디렉토리까지 **이어 붙임** |
| 역할·기능 | `.claude/agents/` · `.claude/commands/` | `.agents/skills/<name>/SKILL.md` — 현재 디렉토리에서 **위로만** 훑음 |
| 권한 설정 | `.claude/settings.json` | `.codex/config.toml` (**프로젝트를 신뢰해야 적재**) |

그래서:

- 루트에서 `claude` 를 띄우면 **개발 하네스**가 잡힌다. 기획 하네스의 `.codex/`·
  `.agents/` 는 Claude Code 의 발견 경로가 아니라 그냥 파일이다.
- `planning-harness-openai/` 에서 `codex` 를 띄우면 **기획 하네스**가 잡힌다.
  루트의 `CLAUDE.md` 는 Codex 의 발견 경로가 아니므로 섞이지 않는다.
- 루트의 `AGENTS.md` 는 Codex 쪽에만 이어 붙는다. 그래서 **가리키기만** 하고
  지침을 복사하지 않는다 — 복사하면 기획 하네스 안에서 일할 때마다 따라붙는 데다,
  사본이 둘이 되어 갈린다.

```bash
cd ~/work/my-product                        && claude   # 개발
cd ~/work/my-product/planning-harness-openai && codex    # 기획
```

---

## 🪢 게이트는 **개발 하네스의 인계가** 부른다

기획 문서를 고치는 커밋이 기획 흐름을 타지 않을 때가 있다. 그 구간을 지나는 공통
경로가 개발 하네스의 세션 인계라서, 인계 블록이 기획 검사기를 조건부로 부른다.

그 블록은 **디렉토리 이름도 호스트도 적지 않는다.** 최상위 디렉토리 아래
점-디렉토리의 `bin/plan_lint.py` 를 찾는 것이 기준이고, Claude Code 판
(`planning-harness/.claude/`)이든 Codex 판(`planning-harness-openai/.codex/`)이든
**둘 다 있든** 같은 규칙으로 걸린다.

> 전 판은 `planning-harness` 와 `.claude/bin` 을 고정 문자열로 봤다. 그래서 바로
> 이 복합 구성에서 게이트가 **영영 안 걸렸다** — 조건이 거짓이라 아무 출력 없이
> 통과한다. '기획 문서가 없다' 와 '배선이 없다' 가 똑같아 보이는 모양이고,
> 복합 구성을 짓다가 실측으로 드러났다 (상류 ADR-026 결정 24).

무엇이 걸리는지 보려면 대상 루트에서:

```bash
ls -d */.*/bin/plan_lint.py
```

---

## 🖥️🖥️ 기획과 개발이 **다른 PC** 라면

같은 리포를 양쪽에서 클론한다. 전송은 git 이 하므로 하네스가 할 일은 둘뿐이다 —
**brief 가 어디 사는지**와 **내 사본이 최신인지** (ADR-028).

### 거처는 조립할 때 고른다

```bash
bash composite/setup.sh ~/work/my-product                      # 기본: 개발 쪽
bash composite/setup.sh ~/work/my-product --shared planning    # 기획 쪽
```

조립기가 `shared-space.json` 한 장을 쓰고, **나머지는 전부 그것을 묻는다**:

```bash
cd planning-harness-openai
python3 .codex/bin/plan_lint.py shared     # brief 가 사는 디렉토리
python3 .codex/bin/plan_lint.py writer     # 쓸 수 있는 쪽 (기본 planning)
```

거처를 양쪽 산문에 적지 않는 이유는 이 리포가 되풀이해 겪은 것이다 — 이 기능을
짓기 전까지 `AGENTS.md.tpl` 은 *"리포 루트에 `docs/product/` 를 만들지 않는다"* 로
**정확히 반대**를 지시하고 있었다.

### 흐름

| 누가 | 무엇을 |
|---|---|
| 기획 PC | `git pull` → brief 작성 → commit → **`git push`** |
| 개발 PC | `git pull` → 개발 → `/project:handoff` 가 신선도를 먼저 본다 |

### 왜 신선도 검사가 필요한가 — **쪼개면 게이트가 꺼진다**

bare 원격 + 클론 둘로 실측했다. 기획 PC 가 brief 를 push 하고, 개발 PC 가 **pull
하기 전에** 게이트를 돌렸다:

```
--- targets ---
targets exit=2            ← '기획 문서가 아직 없다 (정상)'
```

인계 게이트는 2 를 "문서 없음 — 정상" 으로 읽고 아무 출력 없이 지나간다. 원격에는
brief 가 있는데도 그렇다. **아무도 거짓말을 하지 않았는데 결과가 거짓이다** —
`targets` 는 자기가 본 것을 정직하게 보고했고, 게이트는 규칙대로 읽었다. 틀린 것은
"내가 보는 것이 최신" 이라는 전제다.

그래서 게이트가 `targets` **앞에서** 신선도를 본다:

```
⛔ 공유 공간이 뒤처졌다 — pull 하고 다시 인계한다. 지금 판정하면 거짓 초록이다
```

| `sync-state` | 뜻 |
|---|---|
| `0` | 원격과 같다 — 판정해도 된다 |
| `1` | **뒤처졌다** — 판정을 건너뛴다 |
| `2` | **확인 불가** (오프라인 · upstream 없음) — 판정은 하되 "내 사본에 대한 것" 이라고 찍는다 |

1 과 2 를 묶지 않는 이유: 함께 막으면 비행기에서 게이트가 늘 막혀 **꺼지고**,
함께 통과시키면 게이트가 거짓말을 한다.

### git 을 대신하지 않는다

`sync-state` 는 보고만 하고 `git pull` 을 **부르지 않는다**. 충돌·인증·브랜치 전략은
git 이 이미 하는 일이고, 두 번째 구현은 두 SSOT 를 만든다.

---

## 🕳️ 정직한 구멍

선언만 하고 짓지 않으면 rubric 없는 게이트를 믿게 된다. 그래서 적는다.

| 구멍 | 무슨 일이 벌어지나 | 지금의 대응 |
|---|---|---|
| **Codex 세션은 게이트를 안 부른다** | 기획만 하고 개발 세션을 한 번도 안 열면 `plan_lint` 가 안 돈다. Codex 쪽엔 인계에 해당하는 기제가 없다 | 기획 하네스의 `AGENTS.md` 가 커밋 전 수동 호출을 적어 둔다. **CI 가 진짜 배선 자리다** |
| **루트에서 `codex` 를 띄우면 스킬이 안 보인다** | `.agents/skills` 가 위로만 훑리므로 루트에선 0건. 아무 안내 없이 평범한 Codex 세션이 된다 | 루트 `AGENTS.md` 가 "내려가라" 고 말한다. **막지는 못한다** |
| **개발 하네스에도 PM 에이전트가 있다** | 복합 구성에서 제품 brief 를 쓸 수 있는 자리가 둘이 된다 | 거처와 **쓰는 쪽**을 `shared-space.json` 에 선언하고, 개발 PM 이 `plan_lint.py writer` 에게 **묻는다**. 검사기는 '누가 돌리는가' 를 알 수 없으므로(개발 세션도 기획 검사기를 부른다) 안 묻는 에이전트는 못 막는다 |
| **push 를 빠뜨린 기획 PC 는 아무도 못 막는다** | 개발 PC 는 `sync-state` 가 막지만, 쓰고 안 민 쪽은 로컬에서 전부 초록이다 | 기획 `AGENTS.md` 가 push 규율을 적는다. 막으려면 기획 세션에도 인계 게이트가 필요한데 Codex 쪽엔 그 기제가 없다 — **CI 가 진짜 배선 자리**다 |
| **실제 Codex 세션으로 검증하지 않았다** | 규약 적합(레이아웃·frontmatter·설정 스키마)까지만 확인했다 | 상류에 `codex` CLI 가 없다. 처음 쓰는 사람이 `/skills` 로 스킬 3종이 보이는지 확인해 주면 좋겠다 |

---

## 🔗 더 읽을 것

- `planning-harness-openai/AGENTS.md` — 기획 하네스의 루트 지침 (경계·게이트·작성 규율)
- 대상 루트의 `CLAUDE.md` — 개발 하네스의 루트 지침
- 상류 `docs/adr/ADR-026-planning-harness.md` — 왜 기획이 별개 하네스인지, 결정 23(Codex 포트)·결정 24(복합 구성)
