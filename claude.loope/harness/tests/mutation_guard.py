#!/usr/bin/env python3
"""게이트 검사기의 **판정 지점**을 도출해 하나씩 무력화하고, 테스트가 죽는지 본다.

## 왜 이것이 있나

F021 에서 **세 라운드 연속**, 같은 결함이 그 지적을 고친 바로 그 커밋에서 재발했다:

| 라운드 | 지적 | 그때 통과한 것 |
|---|---|---|
| 3차 MUST-1 | 두 수정에 회귀 테스트 0건 | 37 테스트 + `lint --strict` |
| 5차 MUST-2 | 새 동작 2건 테스트 0건 | 그리고 "집합을 순회하므로 자동으로 따라온다" 는 **거짓 주장** |
| 6차 MUST-3 | 새 동작 4건 테스트 0건 | — |

세 번 다 처방은 "다음부터 테스트를 쓰자" 였고 세 번 다 샜다. 사람의 자기 평가에
의존했기 때문이다. **테스트의 존재와 통과**는 묻기 쉽지만, 물어야 하는 것은
**그 동작이 관측되는가** 다. 둘은 다른 질문이고, 전자만 물으면 세 라운드 내내
"충족" 으로 읽힌다 (리뷰어 판정: "재검토가 다룰 것은 코드가 아니라 그 작업 규율이다").

## 무엇을 **도출**하는가 (손 목록 0)

아홉 번째 공회전 형태가 "표는 데이터가 됐는데 표를 지키는 쪽은 다시 손 목록" 이었다.
그래서 대상을 적지 않고 **코드에서 뽑는다**:

    _GATE_CHECKERS → _CHECKERS 등록부의 함수 → 모듈 내 호출 폐포
                   → 그 안의 `_issue(…, BLOCK|CONCERN, …)` 호출

검사기·규칙 행·커맨드가 하나 늘면 지점이 **자동으로** 는다.
`_GATE_CHECKERS` 를 몰래 줄여 회피하는 길은 `GateFailureTest` 가 이미 막는다
(5차 M7b 로 신설) — 두 가드가 맞물린다.

## 연산자는 **크래시를 내지 않는다**

라벨 식별자 `BLOCK|CONCERN` → `INFO` **만** 치환한다. 같은 네임스페이스의 상수라
문법·런타임 모두 안전하고, BLOCK 을 *없애기만* 하므로 실패할 수 있는 테스트는
"BLOCK 이 있어야 한다" 고 주장하는 테스트뿐이다 — **거짓 kill 이 구조적으로 0** 이다.

메시지까지 치환하는 판을 재 봤더니 67 중 20 이 문법 파괴, 그 중 11건이 거짓 kill
이었다. 크래시는 예외 → BLOCK 강등으로 "죽었다" 처럼 보이기 때문에, 연산자가
안전하지 않으면 하네스 전체가 거짓이 된다.

## 모든 사본에 **동시에** 건다

메인만 바꾸면 `LINT-CO` 의 실트리 테스트가 "lint.py 가 갈렸다" 로 실패해
**전 변이가 거짓 kill** 이 된다 (실측 67 중 54). 2026-10-22 에 같은 함정을 밟았다.

## 이 하네스 자신이 공회전이 되지 않도록

**의미-중립 대조**를 먼저 돌린다 — 바이트는 바꾸되 의미는 같은 변이(`BLOCK`→`(BLOCK)`).
그것이 죽으면 기준선이 빨간 것이므로 **보고를 거부**하고 exit 2 한다. 사본 하나만
변이하는 사고(mH1)가 정확히 이 대조에 걸린다.

생존 명단을 리포 안에 **저장하지 않는다**. 저장하는 순간 "감시 대상의 자기 신고"
(열 번째 공회전 형태)가 되살아난다 — 범위는 매번 git 에서 다시 계산한다.

## 쓰는 법

    python3 tests/mutation_guard.py                 # 변경-귀속 (기본, HEAD~1)
    python3 tests/mutation_guard.py --base <ref>    # 리뷰 base 와 같은 ref 를 쓴다
    python3 tests/mutation_guard.py --all           # 전수 **측정** (느리다, 게이트 아님)

게이트는 `--base` 뿐이고, 대상은 둘이다 — ① **바뀐 줄 위의** 판정 ② 이번 변경으로
게이트 폐포에 **새로 들어온** 함수의 판정(`_GATE_CHECKERS` 승격·새 호출). 거기서
생존이 1건이라도 있으면 exit 1 이고, 그것이 "이번 변경이 만든 동작 중 아무 테스트도
요구하지 않는 것" 이다. 함수 단위로 넓히면 그 함수에 원래 있던 생존이 딸려 들어와,
주석 한 줄만 고쳐도 빨개진다 — 레거시 부채를 게이트에 넣지 않는다(AC9)는 것과
정면으로 어긋난다.

②를 따로 두는 이유: ①만 보면 `_GATE_CHECKERS` 에 검사기 한 줄을 더해 판정 지점이
69 → 75 로 늘어도 라벨 줄은 그대로라 `대상 0 — 이 변경은 게이트 검사기의 판정에
닿지 않는다` 가 찍힌다. 거짓이다 (QA 2026-11-20).

`--all` 은 그 레거시 부채의 **현재 수치**를 재는 용도이고 항상 exit 0 이다.
수치를 이 문서에 적지 않는 이유는 적는 순간 낡기 때문이다 — 실제로 커밋 메시지에
적힌 43 은 한 달 만에 실측 41 과 어긋났다. 알고 싶으면 명령을 돌린다.

## 덮지 못하는 것 (검사기를 더 똑똑하게 만들어 덮지 않는다)

- 판정도 커맨드도 아닌 동작 (예: 캐시 파일에 필드 하나 추가)
- 메시지 **문구**의 정확성 — 라벨만 보므로 문구가 틀려도 통과한다
- `CONCERN` 지점은 `--strict` 가 세지 않아 변이가 약하다 (메시지만 단언하는
  테스트는 안 죽는다)
- 권한 기반 테스트가 skip 되는 환경(root)에서는 그 지점이 생존으로 보고된다
- 라벨이 **이름으로 보이지 않는** 판정 — 변수에 담아 넘기거나(`lab = BLOCK`)
  함수가 만들어 주는 경우. 둘째 인자 식 안의 `BLOCK`·`CONCERN` **이름**까지는
  보지만(삼항 포함), 이름이 사라지면 못 본다
- **이 파일 자신** — 변이 대상은 `lint.py` 이므로 이 도구의 코드는 변이로
  관측되지 않는다. 그래서 `tests/test_mutation_guard.py` 를 따로 둔다
- **라벨 줄을 건드리지 않고 판정의 조건만 바꾼 변경** — 예컨대 BLOCK 을 감싼
  `if a.exists():` 에 `or b` 를 덧붙이면 판정 결과는 달라지지만 라벨 줄은
  그대로라 게이트 대상이 아니다. 숨지는 않는다 (`참고 N건` 으로 나온다).
- **판정의 도달 가능성** (F042) — 이 도구가 증명하는 것은 **요구**(어떤 테스트가 이
  판정을 요구하는가)이지 **도달**(이 판정이 실배치에서 도달하는가)이 아니다. 변이가
  죽어도 그 변이를 죽인 테스트의 fixture 가 **실트리에 없는 배치**를 지으면, 관측
  주장은 참인데 참인 곳이 production 이 아니다. 실측(2026-11-24): 동결 트리가
  `deprecated/` 로 옮겨간 뒤 `check_freeze` 의 스캔 루트 리터럴이 죽었는데도
  `--all` 이 그 판정들을 **kill 로 보고**했다 — fixture 가 옛 위치를 짓고 있었다.
  도달은 모듈 수준 데이터·경로 구성이 정하고 변이 대상은 `lint.py` 라서, 이 축은
  원리적으로 여기서 보이지 않는다. `tests/test_fixture_grounding.py` 가 본다.
  여기를 넓히면 그 함수의 레거시 생존이 전부 딸려 들어와 AC9 와 충돌하므로,
  경계로 **남겨 두고** 참고 줄을 읽는 것을 리뷰의 몫으로 한다 (QA 반례 2)
- `--all` 이 재는 **전수 생존**에는 테스트가 없는 레거시가 섞여 있다. 수치일 뿐
  목록은 저장하지 않으므로(AC5), 줄이려면 그때그때 돌려 보고 테스트를 쓴다
- `VerdictTest` 는 `verdict()` 함수만 보고, `main()` 이 `args.all` 을 거기에
  넘기는 **배선**은 보지 않는다. 그 배선은 실행으로만 확인된다
- **게이트 함수의 개명**은 "새로 들어온 함수" 로 읽혀, 그 함수의 레거시 판정이
  통째로 게이트에 든다 (실측: `check_mirror_regression` 개명 → `대상 26 ·
  생존 26`). 막는 쪽으로 틀리므로 그대로 둔다 — 개명 커밋에서 한 번 빨개지는
  비용이, 승격을 놓치는 쪽보다 싸다

경계를 적어 두는 것이 경계를 넓히는 것보다 낫다. 다만 **출력 문구가 거짓이 되는**
종류의 구멍은 적고 넘어가지 않는다 — 삼항 라벨이 그런 경우여서 도출 규칙을 넓혔다
(QA 2026-11-20: 3-C Atlassian 가드의 판정 2건이 통째로 빠져 있었고, 그 자리에
테스트 없는 BLOCK 을 넣어도 "모든 판정이 관측된다" 로 통과했다).
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_LINT_REL = ".claude/bin/lint.py"

#: 변이를 죽일 수 있는 스위트. 여기 없는 모듈은 kill set 에 없으므로 생존이 과대 보고된다.
_TESTS = ["tests.test_lint_overlay", "tests.test_lint_ssot", "tests.test_backup_excludes",
          "tests.test_host_render", "tests.test_pre_bash_repo_scope", "tests.test_verify_loop"]


def _load(path: Path):
    spec = importlib.util.spec_from_file_location("_lint_under_mutation", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _functions(tree) -> dict:
    return {n.name: n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _callees(fn) -> set:
    out = set()
    for c in ast.walk(fn):
        if isinstance(c, ast.Call):
            f = c.func
            nm = f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)
            if nm:
                out.add(nm)
    return out


def _forward_closure(funcs: dict, entries: set) -> set:
    """`entries` 에서 (간접) 호출되는 함수 전부 — 게이트 검사기가 닿는 범위."""
    seen, stack = set(), list(entries)
    while stack:
        name = stack.pop()
        if name in seen or name not in funcs:
            continue
        seen.add(name)
        stack.extend(_callees(funcs[name]) & set(funcs) - seen)
    return seen


def _reverse_closure(funcs: dict, touched: set) -> set:
    """`touched` 를 (간접) 호출하는 함수 전부 — 이번 변경의 영향 범위."""
    calls = {n: _callees(f) & set(funcs) for n, f in funcs.items()}
    affected, stack = set(touched), list(touched)
    while stack:
        cur = stack.pop()
        for name, callees in calls.items():
            if cur in callees and name not in affected:
                affected.add(name)
                stack.append(name)
    return affected


def _owner_of_line(tree) -> dict:
    """줄 번호 → 그 줄을 품은 **가장 안쪽** 함수 이름."""
    owner: dict = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for ln in range(n.lineno, (n.end_lineno or n.lineno) + 1):
                prev = owner.get(ln)
                if prev is None or prev[0] < n.lineno:
                    owner[ln] = (n.lineno, n.name)
    return {ln: v[1] for ln, v in owner.items()}


def judgement_sites(src: str, allowed: set) -> list:
    """`allowed` 안의 함수가 내는 BLOCK·CONCERN 판정 지점.

    라벨은 `_issue(checker, BLOCK, …)` 처럼 인자로 **그대로** 올 수도 있고,
    `_issue(checker, PASS if ok else BLOCK, …)` 처럼 **식 안에** 있을 수도 있다.
    둘째 인자가 `ast.Name` 일 때만 보던 판은 후자를 통째로 놓쳤다 — 그리고 그
    형태가 하필 **3-C Atlassian 가드**의 판정 2건이었다 (`lint.py` 의 PreToolUse
    배선 확인 · 훅 바이트 동일 확인). 실측(QA, 2026-11-20): 그 자리에 테스트 없는
    BLOCK 을 넣고 돌려도 `생존 0 — 범위 안의 모든 판정이 테스트에 관측된다` 로
    exit 0 이었다. 출력 문구가 거짓이 되는 종류의 구멍이라, 도출 규칙을 넓힌다.

    둘째 인자 **식 전체**에서 라벨 이름을 찾는다. 한 식에 라벨이 둘이면
    (`BLOCK if x else CONCERN`) 각각이 독립 변이 지점이다.
    """
    tree = ast.parse(src)
    owner = _owner_of_line(tree)
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        nm = f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)
        if nm != "_issue" or len(n.args) < 2:
            continue
        fn = owner.get(n.lineno, "?")
        if fn not in allowed:
            continue
        for lab in ast.walk(n.args[1]):
            if isinstance(lab, ast.Name) and lab.id in ("BLOCK", "CONCERN"):
                out.append({"fn": fn, "label": lab.id, "line": lab.lineno,
                            "col": lab.col_offset, "end_col": lab.end_col_offset})
    return sorted(out, key=lambda s: (s["line"], s["col"]))


def apply_mutation(src: str, site: dict) -> str:
    lines = src.splitlines(keepends=True)
    i = site["line"] - 1
    ln = lines[i]
    found = ln[site["col"]:site["end_col"]]
    if found != site["label"]:
        raise AssertionError(f"오프셋이 어긋났다: {found!r} != {site['label']!r}")
    mutated = "".join(lines[:i] + [ln[:site["col"]] + site.get("to", "INFO")
                                   + ln[site["end_col"]:]] + lines[i + 1:])
    ast.parse(mutated)      # 치환이 문법을 깨면 거짓 kill 이 된다 — 미리 거른다
    return mutated


def _run_one(task) -> dict:
    idx, site, src, repo, work_root, only_main = task
    work = Path(work_root) / f"m{idx:03d}"
    if not work.exists():
        subprocess.run(["cp", "-al", str(repo), str(work)], check=True, capture_output=True)
    mutated = apply_mutation(src, site)
    targets = [work / _LINT_REL]
    if not only_main:
        targets += sorted(work.glob("src/harness_template/*/harness/" + _LINT_REL))
    for t in targets:
        t.unlink()          # 하드링크를 끊는다 — 원본을 건드리지 않기 위해
        t.write_text(mutated, encoding="utf-8")
    t0 = time.time()
    res = subprocess.run([sys.executable, "-m", "unittest", "-f", *_TESTS],
                         cwd=str(work), capture_output=True, text=True, timeout=900)
    killer = next((l.strip() for l in res.stderr.splitlines()
                   if l.startswith(("FAIL: ", "ERROR: "))), "")
    return {**site, "killed": res.returncode != 0, "killer": killer,
            "sec": round(time.time() - t0, 1)}


def changed_lines(repo: Path, base: str):
    """`base` 와 **현재 작업 트리** 사이에서 바뀐 `lint.py` 의 줄 번호.

    `base..HEAD` 가 아니라 작업 트리와 비교한다 — 판정 지점은 작업 트리의 소스에서
    뽑기 때문이다. HEAD 와 비교하면 커밋하지 않은 수정이 있을 때 줄 번호의 기준이
    둘로 갈려 엉뚱한 지점이 범위에 든다. 트리가 깨끗하면 둘은 같다.

    **`base` 를 해석하지 못하면 `None`** 이다. 빈 집합을 돌려주면 "바뀐 줄 0" 으로
    읽혀 게이트가 `대상 0` · exit 0 으로 **조용히 통과**한다 — ref 오타 · shallow
    clone · 첫 커밋(기본값 `HEAD~1` 부재)에서 게이트가 늘 초록이 된다는 뜻이다
    (QA 2026-11-20 3차). 범위가 0 인 것과 범위를 못 구한 것은 다르다.

    명령이 **성공해도** 헝크를 못 읽을 수 있다 (QA 4차). `diff.external` ·
    `GIT_EXTERNAL_DIFF` 로 difftastic 류를 쓰면 `@@` 가 아예 안 나오고,
    `color.ui=always` 면 `@@` 앞에 색 코드가 붙는다. 둘 다 사용자 전역 설정에
    흔하다. `--no-ext-diff --no-color` 로 막고, 그래도 **파일은 다른데 헝크가
    0** 이면 출력을 못 읽은 것이므로 `None` 으로 거부한다.
    """
    cmd = ["git", "diff", "--no-ext-diff", "--no-color", "-U0"]
    proc = subprocess.run(cmd + [base, "--", _LINT_REL],
                          cwd=str(repo), capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    diff = proc.stdout
    changed: set = set()
    for line in diff.splitlines():
        if not line.startswith("@@"):
            continue
        part = line.split("+")[1].split("@@")[0].strip()
        start, _, cnt = part.partition(",")
        start, cnt = int(start), int(cnt or 1)
        changed |= set(range(start, start + max(cnt, 1)))
    if not changed:
        # 교차 확인 — 파일이 다른데 헝크가 0 이면 **출력을 못 읽은 것**이지
        # 바뀐 줄이 없는 것이 아니다. `--quiet` 는 차이가 있으면 1 을 낸다.
        probe = subprocess.run(cmd + ["--quiet", base, "--", _LINT_REL],
                               cwd=str(repo), capture_output=True, text=True)
        if probe.returncode != 0:
            return None
    return changed


def owning_functions(funcs: dict, lines: set) -> set:
    """`lines` 를 품은 함수. 변경이 **닿은** 범위이고, 게이트 범위가 아니다."""
    return {n for n, f in funcs.items()
            if any(f.lineno <= l <= (f.end_lineno or f.lineno) for l in lines)}


def verdict(n_survivors: int, measure_only: bool) -> int:
    """생존 수 → exit code.

    `--all`(측정)은 **게이트가 아니다**. 레거시 부채를 exit code 에 실으면 그 수치가
    장부가 되고, 그 순간 이 도구 자신이 열 번째 공회전 형태가 된다 (AC9).
    """
    if measure_only:
        return 0
    return 1 if n_survivors else 0


def base_gate_closure(repo: Path, base: str, scratch: Path):
    """`base` 시점의 게이트 호출 폐포. 읽지 못하면 None.

    왜 필요한가: 게이트 범위를 **줄 단위**로 줄이면 "판정을 새로 게이트에 넣는"
    변경이 통째로 빠진다. `_GATE_CHECKERS` 에 검사기 한 줄을 더하면 판정 지점이
    69 → 75 로 늘지만 라벨 줄은 하나도 안 바뀌어서, 대상 0 에 `이 변경은 게이트
    검사기의 판정에 닿지 않는다` 가 찍힌다 — **거짓이다** (QA 2026-11-20 반례 1).
    게이트 검사기가 기존 헬퍼를 새로 호출하기 시작하는 경우도 같은 꼴이다.

    그래서 "무엇이 게이트인가" 를 base 와 현재로 두 번 계산해 **새로 들어온 함수**
    를 가린다. 그 함수의 판정은 줄이 그대로여도 이번 변경이 게이트로 만든 것이다.

    반환은 둘로 갈린다 —
    * `None`: base 에 `lint.py` 가 **없다**. 그러면 모든 판정이 새것이고, diff 가
      파일 전체를 추가로 보고하므로 줄 범위가 이미 전부를 덮는다. 안전하다.
    * `RuntimeError`: 파일은 있는데 **분석하지 못했다**. 승격을 판별할 수 없으므로
      호출자가 보고를 거부해야 한다. 경고만 내고 진행하면 "모르는 것을 0 으로
      읽는" 같은 부류가 하나 열린 채로 남는다 (QA 4차 점검표).
    """
    out = subprocess.run(["git", "show", f"{base}:{_LINT_REL}"], cwd=str(repo),
                         capture_output=True, text=True)
    if out.returncode != 0 or not out.stdout:
        return None
    path = scratch / "lint_at_base.py"
    path.write_text(out.stdout, encoding="utf-8")
    # 임의 시점의 소스를 읽어 들이는 **경계**다 — 옛 판이 지금 인터프리터에서
    # import 되지 않을 수 있다. 넓게 잡되 삼키지 않는다.
    try:
        mod = _load(path)
        entries = {mod._CHECKERS[c][1].__name__
                   for c in mod._GATE_CHECKERS if c in mod._CHECKERS}
        return _forward_closure(_functions(ast.parse(out.stdout)), entries)
    except Exception as exc:
        raise RuntimeError(f"base({base}) 의 lint.py 를 분석하지 못했다: {exc}") from exc


def split_scope(all_sites: list, lines: set, affected: set,
                entered: set = frozenset()) -> tuple:
    """판정 지점을 (게이트 대상, 참고) 로 가른다.

    `main()` 안의 한 줄로 두지 않고 꺼낸 이유는 **이 가름이 AC9 자체**이기 때문이다.
    함수 단위로 게이트하면 레거시 생존이 딸려 들어와 주석 한 줄에도 exit 1 이 난다.
    변이 가드는 자기 코드를 변이하지 않으므로, 이 경계는 테스트로만 관측된다.

    대상은 둘이다 — ① 바뀐 줄 위의 판정 ② `entered`(이번 변경으로 게이트 폐포에
    **새로 들어온** 함수)의 판정. ②가 없으면 게이트 승격이 대상 0 으로 빠진다.
    """
    targets = [s for s in all_sites
               if s["line"] in lines or s["fn"] in entered]
    picked = {(s["line"], s["label"], s["fn"]) for s in targets}
    nearby = [s for s in all_sites
              if s["fn"] in affected
              and (s["line"], s["label"], s["fn"]) not in picked]
    return targets, nearby


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default="HEAD~1",
                    help="변경 귀속의 기준 ref — **리뷰 base 와 같은 것**을 쓴다")
    ap.add_argument("--all", action="store_true", help="전수 (변경 귀속 없이)")
    ap.add_argument("--workers", type=int, default=int(os.environ.get("W", "8")))
    ap.add_argument("--work", default=None, help="작업 디렉토리 (기본: 임시)")
    args = ap.parse_args()

    repo = _ROOT
    src = (repo / _LINT_REL).read_text(encoding="utf-8")
    tree = ast.parse(src)
    funcs = _functions(tree)
    mod = _load(repo / _LINT_REL)
    entries = {mod._CHECKERS[c][1].__name__ for c in mod._GATE_CHECKERS if c in mod._CHECKERS}
    allowed = _forward_closure(funcs, entries)
    all_sites = judgement_sites(src, allowed)

    nearby: list = []
    if args.all:
        targets = all_sites
        scope_note = "전수 (측정 — 게이트 아님)"
    else:
        lines = changed_lines(repo, args.base)
        if lines is None:
            # 기준선이 빨갈 때와 같은 처리 — 모르면 통과시키지 않고 보고를 거부한다.
            print(f"!! base({args.base}) 를 해석하지 못했다 — 변경 범위를 구하지 "
                  f"못했으므로 결과를 보고하지 않는다")
            return 2
        touched = owning_functions(funcs, lines)
        affected = _reverse_closure(funcs, touched)
        # 게이트는 **바뀐 줄 위의 판정**만 본다. 함수 단위로 잡으면 그 함수에
        # 원래 있던 생존이 전부 딸려 들어와 exit 1 이 된다 — 이번 변경이 만들지
        # 않은 빚으로 게이트가 빨개지는 것이고, AC9 가 금지하는 바로 그것이다
        # (실측: 주석 한 줄만 넣어도 `대상 26 · 생존 26`, QA 2026-11-20).
        # 줄만 보면 **게이트 승격**이 빠지므로 base 폐포와의 차집합을 함께 넣는다.
        import tempfile as _tf
        try:
            with _tf.TemporaryDirectory() as _d:
                base_allowed = base_gate_closure(repo, args.base, Path(_d))
        except RuntimeError as exc:
            print(f"!! {exc} — 게이트 승격을 판별할 수 없으므로 보고하지 않는다")
            return 2
        entered = (allowed - base_allowed) if base_allowed is not None else set()
        targets, nearby = split_scope(all_sites, lines, affected, entered)
        scope_note = (f"변경 귀속 base={args.base} · 바뀐 줄 {len(lines)} "
                      f"→ 건드린 함수 {len(touched)} → 영향 {len(affected)}")
        if touched:
            print(f"  건드린 함수: {', '.join(sorted(touched))}")
        if entered:
            print(f"  게이트에 새로 들어온 함수 {len(entered)}: "
                  f"{', '.join(sorted(entered))}")
        if base_allowed is None:
            # base 에 파일이 아예 없다 = 모든 판정이 새것이고, diff 가 파일 전체를
            # 추가로 보고하므로 줄 범위가 이미 전부를 덮는다. 경고가 아니라 사실이다.
            print(f"  base({args.base}) 에 lint.py 가 없다 — 모든 판정이 신규다")

    print(f"게이트 진입점 {len(entries)} → 호출 폐포 {len(allowed)} 함수 "
          f"→ 판정 지점 {len(all_sites)}")
    print(f"범위: {scope_note} → 대상 {len(targets)}")
    if nearby:
        # 게이트 밖이라고 숨기지는 않는다 — 보이되 exit code 를 좌우하지 않는다.
        print(f"  참고: 이 변경이 닿는 함수 안에 줄이 그대로인 판정 {len(nearby)}건 "
              f"(기존 빚 — 게이트 밖)")
    if not targets:
        # **PASS 라고 말하지 않는다.** 범위가 0 인 것과 전부 관측되는 것은 다르다.
        # 참고가 있으면 "닿지 않는다" 는 거짓이다 — 닿되 게이트 밖인 것이다.
        print("대상 0 — 바뀐 줄 위에 판정이 없다 (참고 "
              f"{len(nearby)}건은 게이트 밖이다)" if nearby else
              "대상 0 — 이 변경은 게이트 검사기의 판정에 닿지 않는다")
        return 0

    import tempfile
    with tempfile.TemporaryDirectory(dir=args.work) as tmp:
        # 의미-중립 대조를 **먼저**. 이것이 죽으면 기준선이 빨간 것이고 아래가 전부 거짓이다.
        ctrl_site = {**targets[0], "to": "(" + targets[0]["label"] + ")"}
        ctrl = _run_one((999, ctrl_site, src, repo, tmp, False))
        print(f"대조(의미-중립): killed={ctrl['killed']} {ctrl['killer'][:90]}")
        if ctrl["killed"]:
            print("!! 기준선이 빨갛다 — 결과를 보고하지 않는다")
            return 2

        t0 = time.time()
        tasks = [(i, s, src, repo, tmp, False) for i, s in enumerate(targets)]
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            results = list(ex.map(_run_one, tasks))
        elapsed = time.time() - t0

    survivors = [r for r in results if not r["killed"]]
    print(f"\n{len(results)} 변이 · 생존 {len(survivors)} · {elapsed:.0f}s "
          f"(워커 {args.workers})")
    if survivors:
        print("\n생존 — 어떤 테스트도 이 판정을 요구하지 않는다:")
        for r in survivors:
            print(f"  L{r['line']:5d}  {r['label']:8s} {r['fn']}")
        if args.all:
            print(f"\n전수 생존 {len(survivors)}/{len(results)} — 레거시 부채의 "
                  f"현재 수치다. 게이트가 아니므로 exit 0 이다.")
        else:
            print("\n이 지점들이 BLOCK/CONCERN 을 내야 하는 상황을 단언하는 "
                  "테스트를 쓰라.")
    elif args.all:
        print(f"전수 생존 0/{len(results)}")
    else:
        print("생존 0 — 바뀐 줄 위의 모든 판정이 테스트에 관측된다")
    return verdict(len(survivors), args.all)


if __name__ == "__main__":
    sys.exit(main())
