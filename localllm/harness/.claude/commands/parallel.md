# /project:parallel — 독립 feature 병렬 실행 (supervisor)

서로 의존하지 않고 **서로 다른 파일을 건드리는** feature 를 한 번에 여러 개 돌린다.
supervisor 가 wave 를 도출 → feature 하나당 developer 하나를 동시에 spawn →
선언 이탈을 검증 → 리뷰·QA 로 넘긴다.

> F046 / ADR-027. `/project:orchestrate` 가 **한 feature 안에서** 역할을 병렬화한다면
> (architect ↔ designer), 이 커맨드는 **feature 사이**를 병렬화한다. 층이 다르므로
> 겹치지 않는다 — orchestrate 를 wave 안의 한 칸으로 쓸 수도 있다.

---

## 사용법

```bash
python3 .claude/bin/parallel.py plan             # 돌릴 수 있는 wave 를 도출
python3 .claude/bin/parallel.py plan --max 3     # 한 번에 3 건까지
python3 .claude/bin/parallel.py plan --json      # 기계가 읽을 형태
python3 .claude/bin/parallel.py verify F046 F047 # 선언 이탈 검사 (wave 끝난 뒤)
python3 .claude/bin/parallel.py self             # 자기 점검
```

```
/project:parallel              # wave 도출 → 승인 → 동시 실행 → 검증
/project:parallel --max=3
```

---

## 병렬의 조건 — 넷을 **전부** 만족해야 한다

| # | 조건 | 어디서 오는가 |
|---|---|---|
| 1 | `status` 가 `todo`·`in-progress` 이고 `passes` 가 false | feature_list.json |
| 2 | `dependencies` 가 전부 `passes: true` | feature_list.json (이미 있던 데이터) |
| 3 | **`scope` 가 선언돼 있다** | 새 필드 — 없으면 **병렬에서 뺀다** |
| 4 | wave 안의 다른 feature 와 `scope` 가 겹치지 않는다 | 도출 |

### `scope` 는 경로 **접두사** 목록이다

```json
{
  "id": "F046",
  "scope": [".claude/bin/parallel.py", "tests/test_parallel.py"]
}
```

glob 이 아니다. glob 끼리 겹치는지 판정하는 것은 일반적으로 어렵고, **어려운 판정은
틀린 답을 조용히 낸다.** 접두사는 결정 가능하다 — 같거나 한쪽이 다른 쪽의 디렉토리
조상이면 겹친다. 경계는 `/` 로 끊으므로 `src/auth` 와 `src/authz` 는 **다른 구역**이다.

### 문법은 **닫혀 있다** — 정규형이 아니면 받지 않는다

| 못 쓰는 것 | 예 |
|---|---|
| 빈 경로, 리포 전체 | `""`, `"."`, `"./"` |
| 빈·`.`·`..` 세그먼트 | `a//b.py`, `a/./b.py`, `a/../a/b.py` |
| 리포 루트 밖 | `/home/x/a.py`, `~/a.py` |
| `\` 구분자 | `a\b.py` |
| glob 메타문자 `* ? [ ]` | `src/*.py`, `src/**` |
| 문자열이 아닌 항목 | `["a", 5, null]` |

**왜 받지 않는가**: 정규형이 아닌 접두사는 **어떤 파일과도 매칭되지 않는다**. 그래서
"아무와도 겹치지 않는다" 로 읽히고, 그 방향이 **과대 병렬**이다. `scope: ["."]` 는
리포 전체인데도 `src/a.py` 와 겹치지 않는다고 답했다 (2026-12-23 실측). 위에서
"넓게 적는다" 고 읽은 사람이 자연스럽게 쓰는 선언이라 더 위험하다.

틀린 선언은 `scope 미선언` 과 **같은 방향**(병렬에서 빼고 직렬로 돌린다)으로
떨어지되 **사유는 구별**해 출력한다 — "안 적었다" 와 "적었는데 못 읽는다" 는
사람이 할 일이 다르다. 틀린 항목만 골라 버리지 않는 이유는, 버리면 선언이
**좁아지고** 좁아진 선언이 곧 과대 병렬이기 때문이다.

### 선언이 없으면 병렬하지 않는다 (fail-closed)

선언이 없는 것을 '충돌 없음' 으로 읽으면 **선언을 안 하는 쪽이 늘 빠르다.** 그러면
아무도 안 적고, 전부 병렬로 돌다가 서로의 편집을 덮는다. 덮인 쪽은 아무 신호도
남기지 않는다. 그래서 "없으면 못 돈다" 가 유일하게 안전한 기본값이다.

`scope` 를 적는 것은 **planner 의 일**이다 (`planner.md` 참조). 이미 있는 feature 에
없는 것이 정상이고, 그것들은 지금까지처럼 **직렬로** 돈다.

---

### 공유 원장은 scope 의 대상이 **아니다**

`feature_list.json` · `claude-progress.txt` · `.claude/state/` 는 모든 feature 가
건드리지만 **supervisor 와 QA 가 직렬로** 쓴다. 쓰기가 직렬이면 충돌 판정의 대상이
아니다 — 오히려 scope 에 적으면 **모든 feature 가 서로 충돌해 병렬이 영영 0 건**이 된다.

그래서 `plan` 은 원장을 선언한 feature 를 **이유와 함께 멈추고**, `verify` 는 원장의
변경을 이탈로 세지 않는다. 조용히 빼 주지 않는 이유는 선언과 집행이 갈리기 때문이다.

---

## 전제 — wave 는 **깨끗한 트리**에서 시작한다

`verify` 는 "지금 트리에서 바뀐 것" 을 본다. wave 와 무관한 변경이 남아 있으면 그것도
선언 밖으로 보고된다. 틀린 보고가 아니라 **전제가 안 지켜진 것**이다 — wave 전에
커밋하거나 치운다.

---

## 흐름

```
[0] git status — 깨끗한가? (아니면 wave 전에 정리한다)
   │
[1] python3 .claude/bin/parallel.py plan
        wave 와 **제외 사유**를 출력한다. 제외 사유를 읽지 않고 넘어가지 않는다 —
        "왜 2건밖에 안 잡히지" 의 답이 거기 있다.
   │
[2] 사용자에게 wave 를 보여주고 진행 여부를 확인한다
        동시에 여러 feature 가 바뀌므로, 되돌릴 단위를 사람이 알고 있어야 한다
   │
[3] wave 의 feature 마다 developer 를 **한 메시지에서 동시에** spawn
        (같은 응답 안에 Agent 호출을 나란히 두어야 실제로 동시에 돈다)
   │
[4] python3 .claude/bin/parallel.py verify <wave 의 ID 전부>
        선언 밖을 건드렸으면 **여기서 멈춘다**
   │
[5] supervisor 가 feature 별로 커밋 (직렬)
   │
[6] reviewer 는 feature 별로 **병렬 가능** (읽기 전용 에이전트)
   │
[7] qa 는 **직렬** — feature_list.json 한 파일에 쓴다
```

### 왜 리뷰는 병렬이고 QA 는 직렬인가

에이전트의 **도구**가 정한다. `reviewer` 는 Read·Glob·Grep·Bash 만 가져서 쓰기가
없으므로 동시에 돌아도 서로를 덮지 못한다. `qa` 는 Write·Edit 을 갖고 **`passes` 를
`feature_list.json` 에 쓴다** — 한 파일이므로 동시에 쓰면 한쪽이 사라진다.

---

## sub-agent 규칙 — 둘만 지키면 된다

1. **sub-agent 는 커밋하지 않는다.** 여러 에이전트가 동시에 `git add`/`commit` 하면
   인덱스를 두고 경합해서, 한쪽의 스테이징이 다른 쪽 커밋에 딸려 들어간다. 그러면
   feature 별 커밋이라는 전제가 깨지고 되돌리기가 불가능해진다. 커밋은 wave 가 끝난
   뒤 supervisor 가 **feature 별로 직렬**로 한다.
2. **sub-agent 는 자기 `scope` 밖을 건드리지 않는다.** 건드려야 한다면 멈추고
   보고한다 — 그 파일은 다른 feature 가 잡고 있을 수 있다.

spawn 할 때 둘을 그대로 주입한다:

```
Use the developer agent to implement:

FEATURE: F046 — <제목>
SCOPE (이 밖을 건드리지 않는다): .claude/bin/parallel.py, tests/test_parallel.py
ACCEPTANCE_CRITERIA: <feature_list.json 에서 발췌>

제약:
- **커밋하지 않는다.** 구현과 테스트까지만 하고 끝낸다 (supervisor 가 커밋한다)
- SCOPE 밖의 파일을 고쳐야 하면 **멈추고 보고한다** — 다른 feature 가 잡고 있을 수 있다
```

---

## 종료 코드 — 세 갈래로 읽는다

| 명령 | 0 | 2 | 1 |
|---|---|---|---|
| `plan` | 병렬 이득이 있는 wave (2건 이상) | 병렬할 것이 없다 (정상) | 오류 — 읽지 못했다 |
| `verify` | 선언 안에 머물렀다 | **판정 불가** — 선언이 없거나·형식이 틀렸거나·git 조회가 실패했다 | 선언 밖을 건드렸다 |

0 이 아닌 것을 전부 '없음' 으로 읽으면 **도구를 망가뜨린 커밋이 곧 병렬을 끈다.**
이 리포가 `plan_lint targets` 에서 실측한 모양이라 같은 실수를 되풀이하지 않는다.

**`verify` 는 git 조회 실패를 '변경 0 건' 으로 읽지 않는다.** 범위를 **구하지 못한
것**을 **없는 것**으로 읽으면 게이트는 어디서 돌려도 초록이다 — git 리포가 아닌
곳에서도, 커밋이 없는 리포에서도 `✓ 선언 안에 머물렀다` 가 나왔다 (2026-12-23 실측).

### 인자가 틀린 것은 **1** 이다

`plan --bogus`·오타 서브커맨드는 **1**(오류)로 끝난다. argparse 기본값은 2 인데,
이 도구에서 2 는 "병렬할 것이 없다(정상)" 이고 `CLAUDE.md` 의 세션 체크리스트가
그렇게 읽으라 **지시**한다 — 기본값을 두면 **호출이 틀려도 '정상' 으로 읽힌다**.

> **닫지 못한 구멍**: `parallel.py` **파일 자체가 없으면** 인터프리터가 2 로 끝난다.
> 도구 안에서는 고칠 수 없다. `plan` 의 2 를 '정상' 으로 읽는 호출부는 **파일 실재를
> 먼저** 봐야 한다 (`test -f .claude/bin/parallel.py`).

---

## 호출 기준

**쓸 만한 경우**:
- `todo` feature 가 여럿이고 서로 다른 모듈에 산다
- 백로그를 비우는 세션 (기능 간 의존이 얕을 때)

**쓰지 않는 경우**:
- feature 가 하나 (wave 1건은 직렬과 같다 — `plan` 이 exit 2 로 그렇게 말한다)
- 백로그가 **한 파일에 몰려 있다** — 이 리포의 현재 상태가 그렇다. 억지로 병렬화하면
  충돌만 만든다. `plan` 의 제외 사유가 그것을 그대로 보여준다
- 설계가 안 끝났다 — 병렬은 **구현** 단계의 도구다. 앞단은 `plan-full`·`product-cycle`

**병렬은 옵셔널** — 호출하지 않아도 하네스는 지금까지처럼 동작한다.

---

## 정직한 구멍

| 구멍 | 무슨 일이 벌어지나 |
|---|---|
| **`verify` 는 합집합으로만 본다** | wave 가 끝난 트리에는 여러 feature 의 변경이 섞인다. 어느 파일이 누구 것인지는 선언 없이 가를 수 없고, 선언으로 가르면 검증이 선언을 검증하는 순환이 된다. 그래서 "**아무도 선언 안 한 곳**을 건드렸다" 는 잡고 "A 가 B 의 구역을 건드렸다" 는 못 잡는다 |
| **`scope` 는 사람이 적는다** | 좁게 적으면 과대 병렬로 넘어간다. **넓게 적는 쪽이 안전하다** — 넓으면 느려질 뿐이지만, 좁으면 작업이 사라진다. 단 "넓게" 는 **상위 디렉토리**(`src/`)지 리포 전체(`.`)가 아니다. `.` 은 문법이 거부한다 — 그건 넓은 선언이 아니라 **판정을 끄는 선언**이다 |
| **같은 워크트리에서 돈다** | worktree 격리를 쓰지 않는다 (호스트 기능에 의존하고, 머지 충돌을 사람이 풀어야 한다). 안전은 scope 서로소 + 커밋 직렬화 두 규칙이 진다 |

---

## 관련 참조

- `docs/adr/ADR-027-parallel-features.md` — 왜 이 형태인지, 버린 선택지
- `.claude/bin/parallel.py` — 도출·검증
- `.claude/commands/orchestrate.md` — **한 feature 안의** 역할 병렬 (층이 다르다)
- `.claude/agents/planner.md` — `scope` 를 적는 주체
