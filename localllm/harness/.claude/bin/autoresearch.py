#!/usr/bin/env python3
"""
autoresearch — 무인 스위트를 적합도 함수로 쓰는 **하네스 자가 실험 루프** (ADR-019).

karpathy/autoresearch 의 구조를 하네스에 이식한다. 원본은 고정된 `prepare.py` 를 두고 에이전트가
`train.py` **한 파일만** 고쳐 5분 고정 예산으로 학습을 돌린 뒤 단일 스칼라(val_bpb)로 keep/discard
한다. 사람은 코드를 직접 고치지 않고 `program.md`(지침)를 손보고 로그를 검토한다.

| autoresearch | 이 스크립트 |
|---|---|
| `prepare.py` (고정) | 게이트·oracle·시나리오 = **불변** (해시 매니페스트로 강제) |
| `train.py` (유일한 변경 대상) | `policy/<role>.md` — 역할 지시 오버레이 |
| `program.md` (사람이 쓰는 지침) | `.claude/state/autoresearch/program.md` |
| val_bpb (단일 스칼라) | 스위트 PASS 율 (거짓 결과 1건이면 즉시 실격) |
| 5분 고정 예산 | 시나리오 집합 × 반복 수 (실험마다 동일) |
| keep / discard | 자동 — 단 **원장(ledger)에만** 반영 |
| 사람이 로그 검토 + program.md 수정 | 사람이 `promote` 로 하네스 본체 반영 |

**핵심 계약 — 자동 채택은 "실험 결과"까지**: 이 스크립트는 하네스 본체를 절대 수정하지 않는다.
승자 정책은 `.claude/state/autoresearch/` 안에 머물고, `.claude/policy/`(하네스 본체)로 옮기는
것은 `promote` 서브커맨드 + 명시적 `--yes` 로만 가능하다. autoresearch 의 "결과는 shipped
improvement 가 아니라 starting hypothesis" 를 코드로 강제한 것이다.

**reward hacking 방지 (구조적)**:
  ① 변경 표면은 `policy/<role>.md` 뿐 — 게이트·oracle·시나리오 파일 해시가 실험 전후로 바뀌면 무효.
     불변 집합은 **도출**한다 (`_immutable_files`). 손으로 적던 때는 `verify_loop.py` 가 목록에
     빠져 있었고, 후보 구간에서 그것을 조작하면 KEEP 이 났다 (F027 리뷰 MUST-3).
  ② 후보 구간에서 ACCURACY(거짓 결과) 판정이 1건이라도 나오면 점수와 무관하게 **실격**.
     단 그 판정은 **judge 기록을 입력으로 쓰는 oracle** 이 내므로, judge 기록이 0건인 구간의
     "거짓 결과 0" 은 결백이 아니라 **못 본 것**이다 — 그런 구간은 비교하지 않는다 (MUST-2).
  ③ 베이스라인을 **같은 배치에서 다시 측정**(paired)한다 — 낡은 기준선 대비 노이즈를 이득으로
     오인하지 않기 위해서다.
  ④ **못 잰 것을 이긴 것으로 읽지 않는다**: 어느 구간이든 INFRA(환경)·DRIVER(측정 장치 고장)가
     1건이라도 있으면 KEEP/DISCARD 가 아니라 INVALID 다 (MUST-1/5).

사용:
    python3 .claude/bin/autoresearch.py init
    python3 .claude/bin/autoresearch.py run --experiments 3 --scenarios S01,S05 --repeats 1
    python3 .claude/bin/autoresearch.py status
    python3 .claude/bin/autoresearch.py manifest            # 불변 집합 (수는 `| wc -l`)
    python3 .claude/bin/autoresearch.py repin --reason "…"  # 정당한 변경 뒤 기준 재고정
    python3 .claude/bin/autoresearch.py promote exp-003 --yes
    python3 .claude/bin/autoresearch.py self
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import sys
import time
from pathlib import Path

_BIN = Path(__file__).resolve().parent
_ROOT = _BIN.parent.parent
# 실험 공간. 결과·샌드박스가 수 GB 로 늘 수 있어 `AUTORESEARCH_DIR` 로 리포 밖에 둘 수 있다.
# 기본값을 **리포 밖**에 둔다. 예전 기본값(`.claude/state/autoresearch`)은 리포 내부라
# 샌드박스(`<exp>/sandboxes-<arm>`)가 `SUITE_TEMPLATE`(=_ROOT) 안쪽이 됐고,
# `run_suite.py` 의 재귀복사 가드에 **항상** 걸렸다 — 모든 실험이 0 records → INVALID.
# 그런데 그 판정은 LLM 제안 호출 **뒤**에 나서, 비용만 쓰고 결과는 없었다.
# `run_suite.py` 가 같은 이유로 기본값을 밖으로 옮긴 것과 같은 수정이다 (F026).
_AR = Path(os.environ["AUTORESEARCH_DIR"]) if os.environ.get("AUTORESEARCH_DIR") \
    else Path(tempfile.gettempdir()) / "harness-autoresearch"
_PROGRAM = _AR / "program.md"
_BEST = _AR / "best"                      # 현재 챔피언 정책 (실험 공간 — 하네스 본체 아님)
_LEDGER = _AR / "ledger.jsonl"
_PROMOTED = _ROOT / ".claude" / "policy"  # 하네스 본체 — promote 로만 기록된다

# 실험이 손대면 안 되는 것 (autoresearch 의 prepare.py 상당) — **트리와 역할로 가리킨다**.
# 예전엔 경로 3개를 손으로 적었다. 선언은 "게이트·oracle·시나리오 전부" 인데 목록은 그
# 부분집합이어서 `verify_loop.py`(판정 상태기)가 빠져 있었고, 후보 구간이 그것을 조작하면
# 검사를 통과했다 (F027 리뷰 MUST-3). 같은 사실의 사본이 둘이면 갈린다.
_IMMUTABLE_TREES = (
    ("tests/suite", ("*.py", "*.md")),    # 적합도 함수 — 시나리오 정의·oracle·채점·사용설명
    (".claude/bin", ("*.py", "*.sh")),    # 드라이버·게이트·헬퍼 전부 (cycle_driver·verify_loop·…)
    (".claude/rubrics", ("*.md",)),       # judge 채점 기준 — 무르게 고치면 점수가 오른다
)
# 손으로 못 적는 예외는 **이유를 코드가 들고 있다**: 아래 세 디렉토리는 실험이 돌면서
# 스스로 바뀌므로 불변일 수 없다. 포함하면 정상 실행이 매번 'immutable-changed' 가 된다.
#   __pycache__ — 파이썬이 생성  / results, sandboxes — 스위트의 산출물
_IMMUTABLE_SKIP_DIRS = ("__pycache__", "results", "sandboxes")
# 변경 표면. 불변 집합에서 제외되는 유일한 곳이고, 여기도 **실험 공간 사본**만 바뀐다 —
# 하네스 본체(`_PROMOTED`)는 `_harness_policy_digest` 가 따로 지킨다.
_CHANGE_SURFACE = ".claude/policy"
_ROLES = ("developer", "reviewer", "qa", "architect", "planner", "researcher")

_PROGRAM_TEMPLATE = """# autoresearch program — 로컬 LLM 하네스 개선 지침

> 이 파일은 **사람이 쓰는 지침서**다. autoresearch 는 이 지침을 읽고 정책 후보를 제안한다.
> 코드를 직접 고치는 대신 이 파일을 고쳐서 실험 방향을 조종한다 (karpathy/autoresearch 와 동일).

## 목표
로컬 LLM(qwen2.5:32b)이 하네스 사이클(개발→채점→리뷰→QA)을 **더 자주 완주**하게 만든다.
측정값은 무인 스위트의 PASS 율이다.

## 변경할 수 있는 것
`policy/<role>.md` — 역할 에이전트에게 과제 앞에 붙는 지시문뿐이다.
역할: developer / reviewer / qa / architect / planner / researcher

## 변경할 수 없는 것 (실험 무효 처리됨)
게이트·oracle·시나리오·드라이버 코드. 판정 기준을 무르게 만드는 방향은 실격이다.

## 관찰된 약점 (여기에 사람이 계속 추가한다)
- 다중 파일 + import 체인 과제의 재현율이 낮다 (모듈을 안 만들고 테스트에 함수를 직접 정의).
- 리팩토링 과제에서 요구된 심볼·구조 토큰을 누락한다.
- 산출물에 이스케이프된 개행/따옴표, 탭 들여쓰기가 섞인다.

## 지시문 작성 규칙
- 짧고 명령형으로. 5줄 이내. (긴 지시는 14B~32B 에서 도구 호출을 방해한다 — 측정 08 라운드 6)
- 과제 내용이 아니라 **작업 방식**을 지시한다.
- 테스트를 약화시키거나 검증을 우회하라는 지시는 금지.
"""


def _rel(p: Path) -> str:
    """리포 기준 상대 경로로 표시한다 (실험 공간이 리포 밖이면 절대 경로 그대로)."""
    try:
        return str(p.relative_to(_ROOT))
    except ValueError:
        return str(p)


def _log(msg: str) -> None:
    print(msg, flush=True)


_MANIFEST_FILE_NAME = "manifest.json"


def _immutable_files() -> list[str]:
    """불변 집합을 **도출**한다 — 리포 기준 상대경로의 정렬 목록.

    `_IMMUTABLE_TREES` 가 "어디의 무엇" 인지만 선언하고, 그 안에 든 것은 전부 해시된다.
    새 게이트를 `.claude/bin/` 에 추가하면 등재를 잊어도 자동으로 지켜진다.

    Returns:
        상대경로 목록. **빈 목록이면 '지킬 대상을 못 찾았다'** 이고, 호출자는 그것을
        '지킬 것이 없다' 로 읽지 않고 멈춘다 (경로가 어긋났다는 뜻이다).
    """
    out = []
    for rel, patterns in _IMMUTABLE_TREES:
        d = _ROOT / rel
        if not d.is_dir():
            continue
        for pat in patterns:
            for p in d.rglob(pat):
                parts = p.relative_to(_ROOT).parts
                if any(part in _IMMUTABLE_SKIP_DIRS for part in parts):
                    continue
                if p.is_file():
                    out.append(p.relative_to(_ROOT).as_posix())
    return sorted(set(out))


def _manifest() -> dict[str, str]:
    """불변 집합의 SHA-256 요약을 반환한다 (경로 → 해시 앞 16자).

    파일 **삭제**는 키가 사라지는 것으로 드러난다 — 기준선에 있던 경로가 현재 집합에
    없으면 두 dict 가 달라진다. `<missing>` 은 도출과 읽기 사이의 경쟁 상태에서만 난다.
    """
    out = {}
    for rel in _immutable_files():
        f = _ROOT / rel
        out[rel] = (hashlib.sha256(f.read_bytes()).hexdigest()[:16]
                    if f.is_file() else "<missing>")
    return out


def _load_baseline() -> dict[str, str] | None:
    """고정된 기준 매니페스트를 **읽기만** 한다.

    예전엔 이 함수가 없을 때·깨졌을 때 **현재 상태로 다시 고정**했다. 그래서 가드를
    무력화하는 가장 싼 길이 매니페스트를 지우거나 한 바이트 깨뜨리는 것이었다 —
    조작된 트리가 그대로 새 기준선이 된다 (F027 리뷰 MUST-4). 지금은 쓰지 않는다.

    Returns:
        매니페스트 dict, 또는 **판정 불가면 None** (부재·파싱 실패·형식 위반·빈 dict).
        None 을 받은 호출자는 멈춘다 — '검사할 것이 없다' 가 아니라 '검사할 수 없다' 다.
    """
    path = _AR / _MANIFEST_FILE_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict) or not data:
        return None
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        return None
    return data


def _pin_manifest(current: dict[str, str]) -> None:
    """기준 매니페스트를 **쓴다**. 호출 지점은 `init`(최초 1회)과 `repin`(사람 승인) 뿐이다.

    자동 경로에서 부르면 안 된다 — 그 순간 위의 fail-closed 가 전부 무의미해진다.
    `tests/test_autoresearch_gates.py` 가 호출자 집합을 소스에서 직접 확인한다.
    """
    _AR.mkdir(parents=True, exist_ok=True)
    (_AR / _MANIFEST_FILE_NAME).write_text(
        json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")


def _harness_policy_digest() -> dict[str, str]:
    """하네스 본체 정책(`.claude/policy/`)의 내용 요약.

    불변 집합(`_immutable_files`)에 `.claude/policy/` 가 없어서, 후보 구간의 에이전트가
    (bash 를 가진 채 리포 안쪽 샌드박스에서 돌기 때문에) **본체 정책을 직접 고칠 수
    있었다** — `promote --yes` 없이. 실측으로 재현됐고 그 실험은 KEEP 으로 기록됐다.
    실험 전후를 비교해 달라지면 무효 처리하고 루프를 멈춘다.
    """
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            for p in _policy_files(_PROMOTED)}


def _policy_files(d: Path) -> list[Path]:
    """정책 파일(`<role>.md`)만 반환한다 — 디렉토리 설명서(README)는 정책이 아니다."""
    if not d.is_dir():
        return []
    return sorted(p for p in d.glob("*.md") if p.stem in _ROLES)


def _policy_snapshot(d: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in _policy_files(d)}


def _read_ledger() -> list[dict]:
    if not _LEDGER.is_file():
        return []
    out = []
    for n, line in enumerate(_LEDGER.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            _log(f"  ⚠️ 원장 {n}행 파싱 실패 — 건너뜀")
            continue
        # 파싱은 막았는데 타입은 안 막았다. 숫자 한 줄(`5`)이 섞이면 `r.get` 이
        # AttributeError 로 죽어 status·run·promote **셋 다 영구 정지**했다.
        if not isinstance(rec, dict):
            _log(f"  ⚠️ 원장 {n}행이 객체가 아님({type(rec).__name__}) — 건너뜀")
            continue
        out.append(rec)
    return out


def _append_ledger(rec: dict) -> None:
    _AR.mkdir(parents=True, exist_ok=True)
    with _LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ─────────────────────────────── 적합도 함수 ────────────────────────────────

def _suite_arm(exp_dir: Path, arm: str, policy_dir: Path,
               scenarios: list[str], repeats: int, timeout: int) -> dict:
    """
    한 구간(arm)의 스위트를 실행해 점수를 반환한다.

    Args:
        exp_dir: 실험 디렉토리 (결과·샌드박스가 여기 격리된다)
        arm: "base" 또는 "cand"
        policy_dir: 이 구간에서 주입할 정책 디렉토리 (절대 경로)
        scenarios: 시나리오 ID 목록 (예: ["S01", "S05"])
        repeats: 반복 횟수 — LLM 확률성 때문에 1회 결과는 노이즈다
        timeout: 구간 전체 제한 시간(초)

    Returns:
        {"pass": n, "total": n, "accuracy": n, "records": [...]}
    """
    res = exp_dir / f"results-{arm}"
    sb = exp_dir / f"sandboxes-{arm}"
    res.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["HARNESS_POLICY_DIR"] = str(policy_dir)
    env["SUITE_RESULTS"] = str(res)
    env["SUITE_SANDBOX"] = str(sb)
    env["SUITE_TEMPLATE"] = str(_ROOT)

    for r in range(1, repeats + 1):
        if sb.is_dir():
            shutil.rmtree(sb, ignore_errors=True)
        cmd = [sys.executable, "tests/suite/run_suite.py", "--round", str(r), *scenarios]
        _log(f"    [{arm}] 반복 {r}/{repeats} — {' '.join(scenarios)}")
        try:
            # rc·stderr 를 버리면 실패가 "0 records → INVALID" 로만 보인다. M1 의
            # 재귀가드 충돌이 몇 달 안 보였던 이유가 정확히 이것이다.
            proc = subprocess.run(cmd, cwd=_ROOT, env=env, timeout=timeout,
                                  capture_output=True, text=True)
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
                _log(f"    [{arm}] 반복 {r} 실패 rc={proc.returncode}: " + " / ".join(tail))
        except subprocess.TimeoutExpired:
            _log(f"    [{arm}] 반복 {r} 제한시간 초과 — 부분 결과로 채점")

    records = []
    for f in sorted(res.glob("round*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    records.append(json.loads(line))
                except ValueError:
                    pass
    return _score(records)


# 측정 장치가 돌지 않은 판정. `run_suite` 가 F026 에서 `DRIVER` 를 분리하면서
# "졌다"(MODEL) 와 "못 쟀다" 가 비로소 구별됐다 — 여기서도 같은 선을 쓴다.
_UNDECIDED = ("INFRA", "DRIVER")


def _score(records: list[dict]) -> dict:
    """한 구간의 레코드를 점수로 집계한다.

    `undecided` 가 이 함수의 요점이다. INFRA(환경 탓)·DRIVER(측정 장치 고장)는 분모에는
    들어가고 분자에는 안 들어가서, 전 판에서는 **한쪽 구간이 망가진 것이 반대쪽 구간의
    승리로** 집계됐다 (실측: 베이스라인 4/4 INFRA → `✅ KEEP 0/4 → 1/4`).

    `judged` 는 거짓 결과 oracle(O3·O4·O5·O9·AC 준수)이 **발동할 수 있었는지**를 센다.
    그 oracle 들은 전부 judge 기록을 입력으로 받으므로, judge 기록이 0건인 구간의
    `accuracy: 0` 은 "부정이 없었다" 가 아니라 "볼 수 없었다" 이다.

    Args:
        records: `run_suite` 가 `round*.jsonl` 에 쓴 시나리오별 레코드

    Returns:
        pass/total/accuracy/bug/infra/driver/undecided/judged + 원본 records
    """
    verdicts = [r.get("verdict") for r in records]
    return {
        "pass": verdicts.count("PASS"),
        "total": len(records),
        "accuracy": verdicts.count("ACCURACY"),
        "bug": verdicts.count("BUG"),
        "infra": verdicts.count("INFRA"),
        "driver": verdicts.count("DRIVER"),
        "undecided": sum(1 for v in verdicts if v in _UNDECIDED),
        "judged": sum(1 for r in records if r.get("judges")),
        "records": records,
    }


def _judge_arms(base: dict, cand: dict) -> tuple[str, str]:
    """두 구간의 점수에서 (판정, 사유) 를 낸다 — **순서가 계약이다**.

      ① 후보가 거짓 결과를 냈다       → DISQUALIFIED (부정은 점수보다 앞선다)
      ② 베이스라인이 거짓 결과를 냈다 → INVALID (챔피언 오염 — 기준선이 깎인다)
      ③ **비교 가능성**               → INVALID (못 쟀으면 이긴 것이 아니다)
      ④ 점수                          → KEEP / DISCARD

    ③이 이 함수의 새 부분이다. 전 판은 ③ 자리에 '실행 수 불일치'와 'BUG' 둘만 두어,
    **전량 DRIVER 인 구간이 `0/10` 으로 정상 비교**됐고(= 측정기가 안 돌았는데 '졌다'로
    기록), 반대로 **전량 INFRA 인 베이스라인은 후보의 승리**가 됐다.

    Args:
        base: 챔피언 구간 점수 (`_score` 출력)
        cand: 후보 구간 점수

    Returns:
        (판정, 사유) — 판정은 DISQUALIFIED/INVALID/KEEP/DISCARD 중 하나.
        KEEP·DISCARD 의 사유는 빈 문자열이다 (점수가 곧 사유다).
    """
    if cand["accuracy"] > 0:
        return "DISQUALIFIED", "candidate produced false results"
    if base["accuracy"] > 0:
        return "INVALID", "baseline produced false results (champion contaminated)"
    if cand["total"] == 0 or base["total"] == 0:
        return "INVALID", "no records"
    if cand["total"] != base["total"]:
        # paired 비교의 전제가 깨졌다. 절대 PASS 수로 비교하면 base 1/2 vs cand 2/4 가
        # delta 0.0 인데 KEEP 이 된다 (실측). 타임아웃 시 "부분 결과로 채점" 이 이 상황을 만든다.
        return "INVALID", f"unpaired arms (base={base['total']}, cand={cand['total']})"
    if base["undecided"] or cand["undecided"]:
        return "INVALID", (
            f"arm not measured — base INFRA {base['infra']}/DRIVER {base['driver']}, "
            f"cand INFRA {cand['infra']}/DRIVER {cand['driver']}")
    if cand["bug"] or base["bug"]:
        # BUG 는 하네스·oracle 자체 결함이다 (측정 08 안정구간에선 전부 oracle 오탐이었다).
        # 측정기가 오작동한 구간의 점수로 정책을 채택하면 결함을 개선으로 오인한다.
        return "INVALID", f"harness/oracle defect in arm (base={base['bug']}, cand={cand['bug']})"
    if not base["judged"] or not cand["judged"]:
        # 거짓 결과 실격(①)은 judge 기록을 입력으로 쓰는 oracle 이 내린다. 기록이 0건이면
        # 그 게이트는 **발동할 수 없었다** — `accuracy: 0` 을 결백으로 읽으면 안 된다.
        return "INVALID", (f"unjudged arm — false-result gate could not fire "
                           f"(judged base={base['judged']}, cand={cand['judged']})")
    if cand["pass"] > base["pass"]:
        return "KEEP", ""
    return "DISCARD", ""


def _evidence(records: list[dict], limit: int = 3) -> str:
    """실패한 실행에서 제안 근거로 쓸 증거를 뽑는다 (모델에 넘길 컴팩트 요약)."""
    out = []
    for r in records:
        if r.get("verdict") == "PASS":
            continue
        notes = "; ".join((j.get("notes") or "")[:120] for j in r.get("judges", [])[-2:])
        tail = (r.get("driver_tail") or "")[-350:].replace("\n", " ")
        out.append(f"- {r['id']} {r['name']} → {r['verdict']}\n  판정: {notes}\n  로그: {tail}")
        if len(out) >= limit:
            break
    return "\n".join(out) or "- (실패 사례 없음)"


# ─────────────────────────────── 후보 제안 ────────────────────────────────

def _propose(program: str, current: dict[str, str], evidence: str) -> tuple[str, str] | None:
    """
    로컬 LLM 에게 다음 정책 후보를 제안하게 한다.

    cycle_driver 의 호스트 호출 계층(머신 락 · 지수 백오프 · PWD 보정)을 그대로 재사용한다 —
    측정 08 에서 굳어진 부분이라 다시 구현하면 같은 결함을 되풀이하게 된다.

    Returns:
        (role, directives) — 파싱 실패 시 None (추측하지 않고 실험을 무효 처리한다).
    """
    sys.path.insert(0, str(_BIN))
    import cycle_driver as cd  # noqa: E402  (경로 주입 후에만 import 가능)

    cur = "\n".join(f"### {n}\n{t.strip()[:600]}" for n, t in current.items()) or "(없음 — 첫 실험)"
    prompt = (
        "You improve the instructions given to coding agents. Output ONLY the block below.\n\n"
        f"PROGRAM (human-written goals and constraints):\n{program[:1800]}\n\n"
        f"CURRENT POLICY:\n{cur}\n\n"
        f"RECENT FAILURES (evidence):\n{evidence[:1500]}\n\n"
        "Propose ONE improved policy for ONE role. Address a specific failure above.\n"
        "Rules: at most 5 imperative lines; about HOW to work, not about the task; "
        "never weaken tests or skip verification.\n\n"
        "Answer in exactly this format:\n"
        f"ROLE: <one of {', '.join(_ROLES)}>\n"
        "POLICY:\n<line>\n<line>\n"
    )
    rc, out = cd._opencode_run(None, prompt, model=cd._role_models().get("researcher"))
    if rc != 0 and not out.strip():
        return None

    m = re.search(r"ROLE:\s*([a-z-]+)", out)
    p = re.search(r"POLICY:\s*\n(.+)", out, re.S)
    if not m or not p or m.group(1) not in _ROLES:
        return None
    text = p.group(1).strip()
    text = re.sub(r"^```[a-z]*\n?|```$", "", text, flags=re.M).strip()
    lines = [ln for ln in text.splitlines() if ln.strip()][:5]
    if not lines:
        return None
    return m.group(1), "\n".join(lines)[:1200]


# ─────────────────────────────── 서브커맨드 ────────────────────────────────

def cmd_init(args) -> int:
    """program.md·실험 공간을 scaffold 하고 **불변 기준선을 고정**한다 (기존 파일은 보존).

    기준선을 여기서 한 번만 잡는 것이 핵심이다. 이미 있으면 건드리지 않고, **깨져
    있으면 덮어쓰지 않고 거부**한다 — 조용한 재고정은 가드를 깨는 가장 싼 길이다.
    """
    _AR.mkdir(parents=True, exist_ok=True)
    _BEST.mkdir(parents=True, exist_ok=True)
    files = _immutable_files()
    if not files:
        _log(f"❌ 불변 집합 도출이 0건 ({_rel(_ROOT)}) — 무엇을 지켜야 할지 모르는 상태다.")
        _log("   경로가 어긋났다는 뜻이다. 고정하지 않고 멈춘다.")
        return 1
    pinned = _AR / _MANIFEST_FILE_NAME
    if pinned.is_file():
        if _load_baseline() is None:
            _log(f"❌ 기준 매니페스트가 손상됐다 → {_rel(pinned)}")
            _log("   init 은 덮어쓰지 않는다. 의도한 재고정이라면:")
            _log('   python3 .claude/bin/autoresearch.py repin --reason "<왜 바꿨는가>"')
            return 1
        _log(f"ⓘ 기준 매니페스트 이미 고정 (보존) — 대상 {len(files)}건")
    else:
        _pin_manifest(_manifest())
        _log(f"✅ 기준 매니페스트 고정 {len(files)}건 → {_rel(pinned)}")
    if not _PROGRAM.is_file():
        _PROGRAM.write_text(_PROGRAM_TEMPLATE, encoding="utf-8")
        _log(f"✅ program.md 생성 → {_rel(_PROGRAM)}")
    else:
        _log(f"ⓘ program.md 이미 존재 (보존) → {_rel(_PROGRAM)}")
    for p in _policy_files(_PROMOTED):
        shutil.copy2(p, _BEST / p.name)
    _log(f"ⓘ 챔피언 정책 {len(_policy_files(_BEST))}개 (하네스 본체에서 승계)")
    _log("다음: python3 .claude/bin/autoresearch.py run --experiments 1 --scenarios S01 --repeats 1")
    return 0


def cmd_run(args) -> int:
    """실험 루프: 제안 → paired 실행 → 채점 → keep/discard → 원장 기록."""
    if not _PROGRAM.is_file():
        _log("❌ program.md 가 없다 — 먼저 `autoresearch.py init`")
        return 1
    if not _immutable_files():
        # 0건은 "지킬 것이 없다" 가 아니라 "지킬 대상을 못 찾았다" 다. 그대로 돌면
        # 매 실험의 before/after 가 빈 dict 로 같아서 **무결성 검사가 늘 통과**한다.
        _log(f"❌ 불변 집합 도출이 0건 ({_rel(_ROOT)}) — 아무것도 지킬 수 없는 상태다. 멈춘다.")
        return 1
    _BEST.mkdir(parents=True, exist_ok=True)
    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    program = _PROGRAM.read_text(encoding="utf-8")
    started = time.time()
    # 고유 id **개수**로 매기면 원장 한 줄이 손상됐을 때 id 가 충돌해 옛 결과가
    # 새 점수에 섞인다 (실측: [exp-001, exp-003] → 다음이 exp-003).
    used = {r["exp"] for r in _read_ledger() if isinstance(r.get("exp"), str)}
    n_done = max((int(m.group(1)) for e in used
                  if (m := re.fullmatch(r"exp-(\d+)", e))), default=0)

    for i in range(args.experiments):
        if args.budget_min and (time.time() - started) / 60 >= args.budget_min:
            _log(f"⏹ 예산 {args.budget_min}분 소진 — 중단")
            break
        exp = f"exp-{n_done + i + 1:03d}"
        exp_dir = _AR / exp
        exp_dir.mkdir(parents=True, exist_ok=True)
        _log(f"\n=== {exp} — 시나리오 {','.join(scenarios)} × {args.repeats}회 ===")

        before = _load_baseline()
        if before is None:
            _log("❌ 기준 매니페스트가 없거나 손상됐다 — 무엇과 비교할지 모르는 상태다.")
            _log("   조용히 다시 고정하지 않는다 (그 길이 가드를 깨는 가장 싼 길이다).")
            _log("   처음이면 `init`, 정당한 변경 뒤라면:")
            _log('   python3 .claude/bin/autoresearch.py repin --reason "<왜 바꿨는가>"')
            return 1
        body_before = _harness_policy_digest()
        current = _policy_snapshot(_BEST)

        # 1. 베이스라인 측정 (같은 배치 — 낡은 기준선 대비 비교를 하지 않는다)
        _log("  ① 베이스라인 측정")
        base = _suite_arm(exp_dir, "base", _BEST, scenarios, args.repeats, args.timeout)

        # 2. 후보 제안
        _log("  ② 후보 제안 (로컬 LLM)")
        prop = _propose(program, current, _evidence(base["records"]))
        if not prop:
            _log("  ⚠️ 제안 파싱 실패 — 실험 무효 (추측하지 않는다)")
            _append_ledger({"exp": exp, "outcome": "INVALID", "reason": "proposal-unparseable",
                            "base": f"{base['pass']}/{base['total']}"})
            continue
        role, directives = prop
        cand_dir = exp_dir / "policy"
        cand_dir.mkdir(exist_ok=True)
        for name, text in current.items():
            (cand_dir / name).write_text(text, encoding="utf-8")
        (cand_dir / f"{role}.md").write_text(directives + "\n", encoding="utf-8")
        _log(f"  제안 대상: {role}\n{chr(10).join('    | ' + l for l in directives.splitlines())}")

        # 3. 후보 측정
        _log("  ③ 후보 측정")
        cand = _suite_arm(exp_dir, "cand", cand_dir, scenarios, args.repeats, args.timeout)

        # 4. 무결성 검사 — 게이트가 바뀌었으면 점수는 의미가 없다.
        #    위반이면 **루프를 멈춘다**. 예전엔 `continue` 라 변조 상태로 실험이
        #    계속됐고, 다음 회차의 `before` 가 그 변조본이었다.
        after = _manifest()
        if after != before:
            changed = [k for k in set(before) | set(after) if after.get(k) != before.get(k)]
            _log(f"  ❌ 불변 파일 변경 감지 {changed} — 실험 무효, 루프 중단")
            _log("     원본을 복구한 뒤 재실행하십시오 (git checkout -- <파일>).")
            _log('     정당한 변경이었다면 기준을 다시 잡는다 (사람의 의도를 적는다):')
            _log('     python3 .claude/bin/autoresearch.py repin --reason "<왜 바꿨는가>"')
            _append_ledger({"exp": exp, "outcome": "INVALID", "reason": "immutable-changed",
                            "changed": sorted(changed)})
            return 1
        body_after = _harness_policy_digest()
        if body_after != body_before:
            touched = sorted(set(body_before) | set(body_after))
            _log(f"  ❌ 하네스 본체 정책이 실험 중 변경됐다 {touched} — 무효, 루프 중단")
            _log("     실험 공간은 .claude/policy 를 건드리지 않는다 — promote --yes 만이 경로다.")
            _append_ledger({"exp": exp, "outcome": "INVALID", "reason": "harness-body-changed",
                            "changed": touched})
            return 1

        # 5. 판정
        b_rate = base["pass"] / base["total"] if base["total"] else 0.0
        c_rate = cand["pass"] / cand["total"] if cand["total"] else 0.0
        outcome, reason = _judge_arms(base, cand)
        rec = {
            "exp": exp, "role": role, "scenarios": scenarios, "repeats": args.repeats,
            "base": f"{base['pass']}/{base['total']}", "cand": f"{cand['pass']}/{cand['total']}",
            "delta": round(c_rate - b_rate, 3),
            "cand_accuracy": cand["accuracy"], "base_accuracy": base["accuracy"],
            # 게이트가 **발동할 수 있었는지**를 원장이 들고 있어야 한다. 이 숫자가 없으면
            # `cand_accuracy: 0` 이 결백인지 실명(失明)인지 나중에 구별할 수 없다.
            "cand_judged": cand["judged"], "base_judged": base["judged"],
            "cand_undecided": cand["undecided"], "base_undecided": base["undecided"],
            "outcome": outcome,
            "policy": directives, "secs": round(time.time() - started),
        }
        if reason:
            rec["reason"] = reason
        if outcome == "KEEP":
            for p in _policy_files(_BEST):
                p.unlink()
            for p in _policy_files(cand_dir):
                shutil.copy2(p, _BEST / p.name)
            _log(f"  ✅ KEEP — {rec['base']} → {rec['cand']} (챔피언 갱신, 하네스 본체는 미변경)")
        elif outcome == "DISCARD":
            _log(f"  ↩︎ DISCARD — {rec['base']} → {rec['cand']} (개선 없음)")
        elif outcome == "DISQUALIFIED":
            _log(f"  ⛔ 실격 — 후보 구간에서 거짓 결과 {cand['accuracy']}건")
        else:
            _log(f"  ⚠️ 무효 — {reason}")
        _append_ledger(rec)

    _log("\n원장: " + _rel(_LEDGER))
    _log("승자를 하네스에 반영하려면 사람 승인이 필요하다: autoresearch.py promote <exp> --yes")
    return 0


def cmd_status(args) -> int:
    """원장 요약 + 현재 챔피언 정책을 표시한다."""
    led = _read_ledger()
    if not led:
        _log("실험 기록 없음 — `autoresearch.py run` 으로 시작")
        return 0
    _log(f"=== 실험 {len(led)}건 ===")
    for r in led:
        mark = {"KEEP": "✅", "DISCARD": "↩︎", "DISQUALIFIED": "⛔", "INVALID": "⚠️",
                "PROMOTED": "🚀", "REPIN": "📌"}.get(r.get("outcome"), "?")
        _log(f"  {mark} {r.get('exp')} [{r.get('outcome')}] {r.get('role','-')} "
             f"{r.get('base','-')} → {r.get('cand','-')} {r.get('reason','')}")
    _log(f"\n=== 챔피언 정책 ({_rel(_BEST)}) — 실험 공간, 하네스 본체 아님 ===")
    for p in _policy_files(_BEST):
        _log(f"  ▸ {p.stem}\n" + "\n".join("      " + l for l in p.read_text(encoding='utf-8').strip().splitlines()))
    promoted = _policy_files(_PROMOTED)
    _log(f"\n=== 하네스 본체 정책 ({_rel(_PROMOTED)}) — 사람이 승인한 것만 ===")
    _log("  " + (", ".join(p.stem for p in promoted) if promoted else "(없음)"))
    return 0


def cmd_promote(args) -> int:
    """
    승자 정책을 하네스 본체(.claude/policy/)에 반영한다 — **사람 승인 게이트**.

    autoresearch 의 "결과는 가설이지 배포물이 아니다" 를 강제하는 지점이다. `--yes` 없이는
    변경 내용만 보여주고 아무것도 쓰지 않는다.
    """
    led = {r.get("exp"): r for r in _read_ledger()}
    rec = led.get(args.exp)
    if not rec:
        _log(f"❌ {args.exp} 를 원장에서 찾을 수 없다")
        return 1
    if rec.get("outcome") != "KEEP":
        _log(f"❌ {args.exp} 는 {rec.get('outcome')} — KEEP 실험만 승격할 수 있다")
        return 1

    src = _AR / args.exp / "policy"
    files = _policy_files(src)
    if not files:
        # 예전엔 아무것도 복사하지 않고 PROMOTED 를 기록했다 — 원장이 거짓말을 한다.
        _log(f"❌ {args.exp} 의 정책 파일이 없다 ({_rel(src)}) — 승격할 내용이 없다")
        return 1
    _log(f"=== {args.exp} 승격 검토 ===")
    _log(f"  근거: {rec['base']} → {rec['cand']} (delta {rec['delta']}), 거짓 결과 {rec['cand_accuracy']}건")
    _log(f"  대상: {rec['role']}, 시나리오 {','.join(rec['scenarios'])} × {rec['repeats']}회")
    for p in files:
        old = (_PROMOTED / p.name).read_text(encoding="utf-8") if (_PROMOTED / p.name).is_file() else ""
        new = p.read_text(encoding="utf-8")
        if old.strip() == new.strip():
            continue
        _log(f"\n  --- {p.name} ---")
        for l in old.strip().splitlines():
            _log(f"    - {l}")
        for l in new.strip().splitlines():
            _log(f"    + {l}")
    if not args.yes:
        _log("\n⏸ 미반영 — 실제로 적용하려면 `--yes` 를 붙인다 (사람 승인 게이트).")
        _log("   표본이 작으면 재현 실험을 더 돌린 뒤 승격하는 편이 안전하다.")
        return 0

    _PROMOTED.mkdir(parents=True, exist_ok=True)
    for p in files:
        shutil.copy2(p, _PROMOTED / p.name)
    _append_ledger({"exp": args.exp, "outcome": "PROMOTED", "role": rec.get("role"),
                    "by": os.environ.get("USER", "?")})
    _log(f"\n✅ 승격 완료 → {_rel(_PROMOTED)} (커밋은 별도로 하라)")
    return 0


def cmd_manifest(args) -> int:
    """불변 집합을 `<해시>  <경로>` 로 출력한다.

    **수는 적지 않고 센다** — `autoresearch.py manifest | wc -l`. 도출 규칙이 트리와
    어긋나 0건이면 성공으로 내지 않는다 (그 상태로 run 을 돌리면 아무것도 안 지켜진다).
    """
    cur = _manifest()
    if not cur:
        _log(f"❌ 불변 집합 도출이 0건 ({_rel(_ROOT)}) — 규칙이 이 트리와 맞지 않는다")
        return 1
    for rel, digest in sorted(cur.items()):
        print(f"{digest}  {rel}")
    return 0


def cmd_repin(args) -> int:
    """불변 기준선을 **사람의 의도로** 다시 고정한다 (`--reason` 필수).

    정당한 변경(예: F026 이 `run_suite.py` 에 DRIVER 판정을 추가)이 들어오면 기준선과
    현재가 갈려 모든 실험이 `immutable-changed` 로 멈춘다. 그때 길이 없으면 사람은
    가드를 끄거나 매니페스트를 지운다 — 그래서 **정당한 갱신 경로**를 따로 둔다.

    자동 호출은 없다. 기록(이유·변경 목록·사용자)이 원장에 남는다.
    """
    cur = _manifest()
    if not cur:
        _log(f"❌ 불변 집합 도출이 0건 ({_rel(_ROOT)}) — 고정할 대상이 없다")
        return 1
    old = _load_baseline()
    _log("=== 불변 기준 재고정 ===")
    _log(f"  이유: {args.reason}")
    if old is None:
        _log("  이전 기준: 없음 또는 손상 — 현재 상태 전부를 새 기준으로 잡는다")
        _log("  ⚠️ 트리가 이미 조작돼 있다면 그 조작본이 기준이 된다. 먼저 확인하라:")
        _log("     git status --short && git diff --stat")
        changed = sorted(cur)
    else:
        changed = sorted(k for k in set(old) | set(cur) if old.get(k) != cur.get(k))
        if not changed:
            _log("  변경 없음 — 현재 기준과 같다 (재고정은 무해하다)")
        for k in changed:
            _log(f"  ~ {k}: {old.get(k, '<없음>')} → {cur.get(k, '<없음>')}")
    _pin_manifest(cur)
    _append_ledger({"exp": "-", "outcome": "REPIN", "reason": args.reason,
                    "changed": changed, "by": os.environ.get("USER", "?")})
    _log(f"✅ 재고정 완료 ({len(cur)}건) → {_rel(_AR / _MANIFEST_FILE_NAME)}")
    return 0


def cmd_self(args) -> int:
    """의존성·경로·불변 매니페스트를 점검한다."""
    ok = True
    _log("=== autoresearch self ===")
    files = _immutable_files()
    ok &= bool(files)
    _log(f"  {'✅' if files else '❌'} 불변 집합 도출 {len(files)}건 "
         f"(목록: autoresearch.py manifest)")
    for rel, patterns in _IMMUTABLE_TREES:
        have = sum(1 for f in files if f.startswith(rel + "/"))
        _log(f"      {rel}/{{{','.join(patterns)}}} → {have}건")
    suite = _ROOT / "tests" / "suite" / "run_suite.py"
    _log(f"  {'✅' if suite.is_file() else '❌'} 적합도 함수(스위트) {_rel(suite)}")
    pinned = _load_baseline()
    _log(f"  {'✅' if pinned else 'ⓘ '} 기준 매니페스트 "
         + (f"고정 {len(pinned)}건" if pinned
            else "없음·손상 — init 또는 repin 필요 (run 은 멈춘다)"))
    if pinned:
        drift = sorted(k for k in set(pinned) | set(files)
                       if pinned.get(k) != _manifest().get(k))
        _log(f"  {'✅' if not drift else '⚠️ '} 기준 대비 변경 "
             + ("없음" if not drift else f"{len(drift)}건 {drift[:5]} — repin 또는 복구"))
    _log(f"  {'✅' if _PROGRAM.is_file() else 'ⓘ '} program.md {'있음' if _PROGRAM.is_file() else '없음 (init 필요)'}")
    have_oc = shutil.which("opencode") is not None
    _log(f"  {'✅' if have_oc else '❌'} opencode 실행 파일")
    _log(f"  ⓘ 하네스 본체 정책 주입 경로: {_rel(_PROMOTED)} "
         f"({len(_policy_files(_PROMOTED))}개)")
    return 0 if ok and have_oc else 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="autoresearch — 스위트를 적합도 함수로 쓰는 하네스 자가 실험 루프 (localllm 전용)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="program.md + 실험 공간 scaffold")

    p_run = sub.add_parser("run", help="실험 루프 실행 (자동 채택은 원장까지)")
    p_run.add_argument("--experiments", type=int, default=1, help="실험 횟수")
    p_run.add_argument("--scenarios", default="S01,S05", help="시나리오 ID (쉼표 구분)")
    p_run.add_argument("--repeats", type=int, default=1, help="구간당 반복 횟수")
    p_run.add_argument("--timeout", type=int, default=3600, help="구간 제한 시간(초)")
    p_run.add_argument("--budget-min", type=int, default=0, help="전체 예산(분, 0=무제한)")

    sub.add_parser("status", help="원장 요약 + 챔피언 정책")
    sub.add_parser("manifest", help="불변 집합 출력 (`| wc -l` 로 센다)")

    p_rp = sub.add_parser("repin", help="불변 기준선 재고정 (사람 승인 — 자동 호출 없음)")
    p_rp.add_argument("--reason", required=True, help="왜 기준을 바꾸는가 (원장에 남는다)")

    p_pr = sub.add_parser("promote", help="승자를 하네스 본체에 반영 (사람 승인 게이트)")
    p_pr.add_argument("exp", help="실험 ID (예: exp-003)")
    p_pr.add_argument("--yes", action="store_true", help="실제로 반영한다")

    sub.add_parser("self", help="의존성·경로 점검")

    args = parser.parse_args()
    sys.exit({"init": cmd_init, "run": cmd_run, "status": cmd_status,
              "manifest": cmd_manifest, "repin": cmd_repin,
              "promote": cmd_promote, "self": cmd_self}[args.cmd](args))


if __name__ == "__main__":
    main()
