#!/usr/bin/env python3
"""학습 인출의 **배선과 관측** (F050).

이 파일이 있는 이유 — 2026-12-22 실측 (재현: `docs/measurements/`):
  키워드 인출은 **고장나지 않았다**. IDF 가중 순위에서 P@5 는 무작위의 1.8배대이고
  Recall@5 는 75% 다. 처음 세운 가설("같은 부류가 다른 어휘로 와서 못 찾는다")은
  측정 2' 가 반증했다. 고장난 것은 **호출**이다 — `analytics.jsonl` 의 이벤트는
  `session_end`·`handoff`·`qa_pass` 셋뿐이어서, 인출이 일어났는지조차 관측되지 않았다.

  그래서 새 저장소도 의미 검색(임베딩)도 짓지 않는다. 짓는 것은 둘뿐이다 —
  ① 부를 수 있는 인출 ② 그 호출의 기록.

  `docs/measurements/` 의 세 스크립트는 이 파일의 `tokens`·`load_corpus`·
  `build_index`·`score` 를 **그대로 import 한다**. 측정과 실물이 각자 토큰화를
  가지면 둘은 반드시 갈리고, 그 뒤로 측정은 **돌지 않는 코드를 재는 일**이 된다.

종료 코드 (`recall`/`feature`) — 0건과 못 구함을 **구별한다**:
  0  말뭉치를 읽었고 1건 이상 인출했다
  2  판정할 것이 없다 — 말뭉치를 읽었는데 매칭 0건이거나, 말뭉치 파일이 없다
     (둘 다 정상이지만 **출력 문구와 analytics 의 `outcome` 이 서로 다르다**)
  1  말뭉치를 **읽지 못했다** — 줄 하나라도 깨지면 여기이고, 순위를 내지 않는다

외부 의존성: 없음 (Python stdlib only)
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_STATE = _ROOT / ".claude" / "state"
LEARNINGS = _STATE / "learnings.jsonl"
ANALYTICS = _STATE / "analytics.jsonl"
RESOLUTIONS = _STATE / "learn-resolutions.jsonl"
FEATURES = _ROOT / "feature_list.json"

TOP_K = 5

HIT = "hit"
NO_MATCH = "no_match"
NO_CORPUS = "no_corpus"
CORPUS_ERROR = "corpus_error"

_EXIT = {HIT: 0, NO_MATCH: 2, NO_CORPUS: 2, CORPUS_ERROR: 1}

_TOKEN_RE = re.compile(r"[0-9a-zA-Z_./-]{3,}|[가-힣]{2,}")

# 불용어를 빼지 않으면 계사·지시어가 전부를 연결한다 — 실제로 `있다` 하나가
# F049 질의와 2026-11-21 학습을 '연결' 로 만들었다. 순위 인출은 IDF 가 같은 일을
# 자동으로 하지만, 집합 겹침을 보는 쪽(측정 2)에는 가중이 없으므로 여기서 거른다.
_STOP = set("""그 이 저 것 수 등 때 더 안 못 를 을 은 는 이다 하다 있다 없다 된다 한다
있는 없는 하는 되는 아니 아니다 같은 같다 전부 전혀 매번 그것 거기 여기 무엇 어느 어디""".split())


# ---------------------------------------------------------------------------
# 말뭉치
# ---------------------------------------------------------------------------

def tokens(text: str) -> set:
    """인출 모델의 토큰화 — 사람이 grep 할 때 고를 법한 단위로 자른다.

    Args:
        text: 질의 또는 대상 문서.

    Returns:
        set[str]: 소문자 토큰 집합 (라틴 3자 이상 / 한글 2자 이상, 불용어 제외).
    """
    out = set()
    for word in _TOKEN_RE.findall(text.lower()):
        word = word.strip("-./_")
        if len(word) >= 2 and word not in _STOP:
            out.add(word)
    return out


def load_corpus(path=None):
    """learnings.jsonl 을 읽어 두 세대 스키마를 한 모양으로 정규화한다.

    구세대는 `key`/`insight`, 신세대는 `id`/`title`/`body`/`summary` 를 쓴다.

    **부분 성공을 허용하지 않는다.** 줄 하나라도 파싱에 실패하면 읽은 행을 전부
    버리고 `corpus_error` 를 돌려준다 — 114줄 중 80줄만 보고 낸 순위는 전부를
    보고 낸 순위와 **생김새가 같기 때문**이다. 모르는 것을 0 으로 읽으면 결과는
    늘 초록이다 (F040 이 게이트에서 닫은 것과 같은 규율).

    Args:
        path: 말뭉치 경로 (기본값: `.claude/state/learnings.jsonl`).

    Returns:
        (rows, outcome, detail): outcome 은 `""`(정상)·`no_corpus`·`corpus_error`.
            rows 의 `idx` 는 **파일의 줄 번호(0-기준)** 이고 철회분도 그대로 들어 있다
            — 측정이 줄 번호로 라벨을 붙이므로 여기서 재배열하지 않는다.
    """
    src = Path(path) if path else LEARNINGS
    if not src.exists():
        return [], NO_CORPUS, f"{src} 없음"

    rows = []
    try:
        text = src.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        # `UnicodeDecodeError` 는 `ValueError` 계열이라 `OSError` 로는 **잡히지 않는다**.
        # 전 판은 바이트가 깨진 말뭉치에서 트레이스백으로 죽었고, 그러면 `corpus_error`
        # 이벤트조차 남지 않는다 — 읽기 실패가 **관측되지 않는** 한 가지 입력이 있었다.
        return [], CORPUS_ERROR, f"읽기 실패 — {exc}"

    for i, line in enumerate(text.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            return [], CORPUS_ERROR, f"{src.name}:{i + 1} JSON 파싱 실패 — {exc}"
        if not isinstance(raw, dict):
            return [], CORPUS_ERROR, f"{src.name}:{i + 1} 객체가 아님"
        key = raw.get("key") or raw.get("id") or raw.get("title") or ""
        body = raw.get("insight") or raw.get("body") or raw.get("summary") or ""
        rows.append({
            "idx": i,
            "ts": (raw.get("ts") or "")[:10],
            "type": raw.get("type", ""),
            "key": key,
            "text": body,
            "fid": raw.get("feature_id") or raw.get("feature") or "",
            "hay": (key + " " + body).lower(),
        })
    return rows, "", f"{len(rows)}건"


def live_rows(rows: list) -> list:
    """철회(tombstone)된 key 를 뺀 행들. `idx` 는 그대로 둔다."""
    dead = {r["key"] for r in rows if r.get("type") == "tombstone"}
    return [r for r in rows if r.get("type") != "tombstone" and r["key"] not in dead]


# ---------------------------------------------------------------------------
# 순위 인출
# ---------------------------------------------------------------------------

def build_index(rows: list):
    """말뭉치의 토큰 집합과 IDF 표를 만든다.

    Args:
        rows: `load_corpus()` 가 돌려준 행들.

    Returns:
        (docs, idf): 행별 토큰 집합 리스트와 토큰→IDF 사전.
    """
    docs = [tokens(row["hay"]) for row in rows]
    n = len(docs)
    df = Counter()
    for doc in docs:
        for token in doc:
            df[token] += 1
    return docs, {t: math.log(n / c) for t, c in df.items()} if n else {}


def score(query: set, doc: set, idf: dict) -> float:
    """질의와 문서의 IDF 가중 겹침 점수.

    흔한 말은 거의 0 점이다 — grep 을 쓰는 사람이 변별력 있는 말을 고르는 것과
    같은 효과이고, 이것이 키워드 인출의 상한이다.
    """
    return sum(idf[t] for t in (query & doc) if t in idf)


def rank(query: set, rows: list, top: int = TOP_K) -> list:
    """질의에 대한 상위 `top` 건. **점수 0 은 매칭이 아니다**.

    Returns:
        list[(row, score)]: 점수 내림차순.
    """
    if not rows or not query:
        return []
    docs, idf = build_index(rows)
    scored = [(rows[j], score(query, docs[j], idf)) for j in range(len(rows))]
    scored = [(r, s) for r, s in scored if s > 0]
    scored.sort(key=lambda pair: (-pair[1], pair[0]["idx"]))
    return scored[:top]


# ---------------------------------------------------------------------------
# 관측 — 인출의 호출을 남긴다
# ---------------------------------------------------------------------------

def log_event(payload: dict) -> None:
    """analytics.jsonl 에 이벤트 한 줄을 남긴다.

    기록 실패는 인출을 막지 않지만 **조용히 넘어가지도 않는다** — 관측이 사라진
    것을 모르는 것이 이 Feature 가 고발하는 결함 그 자체다.
    """
    entry = {"ts": datetime.now().astimezone().isoformat(timespec="seconds")}
    entry.update(payload)
    try:
        ANALYTICS.parent.mkdir(parents=True, exist_ok=True)
        with ANALYTICS.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"⚠️  [learn-recall] 관측 기록 실패 — {exc}", file=sys.stderr)


# ---------------------------------------------------------------------------
# 모순 해소 기록 (LINT-LEARN 의 CONCERN 을 비우는 경로)
# ---------------------------------------------------------------------------

def resolution_digest(pairs) -> str:
    """해소 기록을 **내용에 묶는다** — insight 가 바뀌면 그 기록은 만료된다.

    키만으로 묶으면 글이 바뀐 뒤에도 해소가 유지되고, 그러면 모순이 되살아나도
    아무도 모른다. 낡은 면죄부는 없는 것보다 나쁘다.

    Args:
        pairs: `[(key, insight), (key, insight)]` — 순서는 무관하다.

    Returns:
        str: `sha256:` 접두의 짧은 digest.
    """
    norm = sorted((k or "", (t or "").strip()) for k, t in pairs)
    blob = json.dumps(norm, ensure_ascii=False, sort_keys=True)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def read_resolutions(path=None):
    """해소 기록을 읽는다. **읽지 못하면 아무것도 인정하지 않는다** (fail-closed).

    읽기 실패의 입력을 **열거해서** 닫는다 — 파일 없음 · OSError · 디코드 실패 ·
    JSON 오류 · 비객체 줄 · 형식 오류. 전 판은 이 중 **JSON 오류 하나에서만**
    fail-closed 였고, 나머지는 트레이스백으로 죽어 `check_learn` 의 포괄 `except` 에
    INFO 한 줄로 삼켜졌다. 그 INFO 뒤에서는 CONCERN 도 PASS 도 나오지 않는다 —
    모순이 재보고되지도, 통과가 선언되지도 않는 **판정 부재**가 초록처럼 보였다.

    Returns:
        (mapping, error): mapping 은 `frozenset({keyA, keyB}) → {digest, reason, ts}`.
            error 가 비어 있지 않으면 mapping 은 **빈 사전**이고, 호출자는 모든
            모순을 미해소로 취급해야 한다.
    """
    src = Path(path) if path else RESOLUTIONS
    if not src.exists():
        return {}, ""
    out = {}
    try:
        text = src.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {}, f"읽기 실패 — {exc}"
    for i, line in enumerate(text.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            return {}, f"{src.name}:{i + 1} JSON 파싱 실패 — {exc}"
        if not isinstance(raw, dict):
            return {}, f"{src.name}:{i + 1} 객체가 아님"
        pair = raw.get("pair")
        if not (isinstance(pair, list) and len(pair) == 2 and raw.get("digest")):
            return {}, f"{src.name}:{i + 1} 형식 오류 — pair 2건과 digest 가 필요하다"
        out[frozenset(pair)] = {
            "digest": raw["digest"],
            "reason": raw.get("reason", ""),
            "ts": raw.get("ts", ""),
        }
    return out, ""


# ---------------------------------------------------------------------------
# 서브커맨드
# ---------------------------------------------------------------------------

def _emit(result: dict, as_json: bool) -> int:
    """인출 결과를 출력하고 종료 코드를 돌려준다."""
    outcome = result["outcome"]
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return _EXIT[outcome]

    if outcome == CORPUS_ERROR:
        print(f"🚫 [learn-recall] 말뭉치를 **읽지 못했다** — {result['detail']}")
        print("   매칭 0건이 아니다. 일부만 읽고 낸 순위는 전부를 읽은 것과 구별되지 "
              "않으므로 순위를 내지 않는다.")
        return _EXIT[outcome]
    if outcome == NO_CORPUS:
        print(f"ℹ️  [learn-recall] 말뭉치 파일이 없다 ({result['detail']}) — "
              "학습 0건이다. '매칭 없음' 과 다르다.")
        return _EXIT[outcome]
    if outcome == NO_MATCH:
        print(f"ℹ️  [learn-recall] 말뭉치 {result['corpus']}건을 읽었고 **매칭 0건**이다.")
        return _EXIT[outcome]

    head = f"🧠 [learn-recall] 말뭉치 {result['corpus']}건 중 상위 {len(result['hits'])}건"
    if result.get("feature_id"):
        head += f" (질의: {result['feature_id']})"
    print(head)
    for hit in result["hits"]:
        print(f"   • [{hit['type'] or '?'}] {hit['key']}  ({hit['ts']}, score {hit['score']:.1f})")
        if hit["text"]:
            print(f"     └─ {hit['text'][:160]}")
    return _EXIT[outcome]


def do_recall(query_text: str, top: int, feature_id: str, as_json: bool,
              source: str = "cli") -> int:
    """질의 텍스트로 인출하고, 그 호출을 analytics 에 남긴다."""
    rows, outcome, detail = load_corpus()
    query = tokens(query_text)
    hits = []
    if not outcome:
        hits = rank(query, live_rows(rows), top)
        outcome = HIT if hits else NO_MATCH

    result = {
        "outcome": outcome,
        "detail": detail,
        "corpus": len(rows),
        "feature_id": feature_id,
        "terms": len(query),
        "hits": [{
            "idx": row["idx"], "key": row["key"], "type": row["type"],
            "ts": row["ts"], "text": row["text"], "score": round(value, 3),
        } for row, value in hits],
    }
    log_event({
        "event": "learn_recall",
        "source": source,
        "feature_id": feature_id,
        "terms": len(query),
        "corpus": len(rows),
        "returned": len(hits),
        "outcome": outcome,
        "top1": hits[0][0]["key"] if hits else "",
    })
    return _emit(result, as_json)


def _load_features():
    """feature_list.json 을 읽는다.

    Returns:
        (features, error)
    """
    if not FEATURES.exists():
        return [], f"{FEATURES} 없음"
    try:
        data = json.loads(FEATURES.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], f"읽기 실패 — {exc}"
    if not isinstance(data, list):
        return [], "feature_list.json 은 배열이어야 한다"
    return data, ""


def query_for(feature: dict) -> str:
    """Feature 를 열 때 하네스가 쥐고 있는 텍스트로 질의를 만든다.

    `title + scope + 앞 AC 2건` — 측정 3 이 잰 바로 그 질의다 (F040 은 이 질의로
    해당 학습을 1위에 올렸다. 다만 그 모의는 **지금의 말뭉치 전체**를 보므로 시간
    누수가 있다 — ADR-030 '정직한 한계'). 바꾸면 그 측정은 더 이상 이 배선을
    설명하지 않는다.
    """
    parts = [feature.get("title", "")]
    parts += feature.get("scope", []) or []
    parts += (feature.get("acceptance_criteria", []) or [])[:2]
    return " ".join(parts)


def do_feature(fid: str, top: int, as_json: bool, source: str = "cli") -> int:
    """Feature ID 로 질의를 만들어 인출한다 (Feature 를 여는 경로의 배선)."""
    features, error = _load_features()
    if error:
        print(f"🚫 [learn-recall] {error}", file=sys.stderr)
        log_event({"event": "learn_recall", "source": source, "feature_id": fid,
                   "outcome": CORPUS_ERROR, "returned": 0, "detail": error})
        return 1
    feature = next((f for f in features if f.get("id") == fid), None)
    if feature is None:
        print(f"🚫 [learn-recall] Feature {fid} 없음", file=sys.stderr)
        return 1
    return do_recall(query_for(feature), top, fid, as_json, source=source)


def do_capture_report(as_json: bool) -> int:
    """이번 세션의 학습 포획 건수를 **보고한다** — 강제하지 않는다.

    강제하면 빈 학습이 쌓이고, 쌓인 빈 학습은 인출을 더 나쁘게 만든다.

    기준선은 `analytics.jsonl` 의 가장 최근 `session_end` 이벤트가 들고 있는
    `learn_total` 이다. 기준선이 없으면 **'모름' 이라고 적는다 — 0 으로 읽지 않는다.**
    """
    rows, outcome, detail = load_corpus()
    total = len(live_rows(rows)) if not outcome else None

    baseline = None
    if ANALYTICS.exists():
        try:
            for line in ANALYTICS.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or '"learn_total"' not in line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("event") == "session_end" and isinstance(
                        event.get("learn_total"), int):
                    baseline = event["learn_total"]
        except (OSError, UnicodeDecodeError):
            # 기준선을 읽지 못한 것은 '0 건' 이 아니라 **모름**이다. 아래에서
            # `delta is None` 으로 갈라져 '모름' 으로 보고된다.
            baseline = None

    delta = None if (total is None or baseline is None) else total - baseline
    report = {"total": total, "baseline": baseline, "delta": delta,
              "outcome": outcome or "ok", "detail": detail}

    if as_json:
        print(json.dumps(report, ensure_ascii=False))
    elif total is None:
        print(f"⚠️  [learn-recall] 포획 보고 불가 — 말뭉치를 읽지 못했다 ({detail})")
    elif delta is None:
        print(f"ℹ️  [learn-recall] 학습 {total}건. 직전 세션 기준선이 없어 "
              "이번 세션 포획 건수는 **모름**이다 (0 이 아니다).")
    elif delta == 0:
        print(f"ℹ️  [learn-recall] 이번 세션 학습 포획 **0건** (누적 {total}건). "
              "비자명한 것이 없었다면 그대로 둔다 — 채우려고 적지 않는다.")
    else:
        print(f"✅ [learn-recall] 이번 세션 학습 포획 {delta}건 (누적 {total}건).")
    return 0


def do_resolve(key_a: str, key_b: str, reason: str, by: str) -> int:
    """LINT-LEARN 이 보고한 모순 한 쌍을 해소로 기록한다.

    말뭉치에 없는 key 는 거부한다 — 오타로 적힌 해소는 영영 아무것과도 매칭되지
    않으면서 "해소했다" 고 말한다.
    """
    rows, outcome, detail = load_corpus()
    if outcome:
        print(f"🚫 [learn-recall] 말뭉치를 읽지 못해 해소를 기록할 수 없다 — {detail}",
              file=sys.stderr)
        return 1
    by_key = {r["key"]: r for r in live_rows(rows)}
    missing = [k for k in (key_a, key_b) if k not in by_key]
    if missing:
        print(f"🚫 [learn-recall] 말뭉치에 없는 key — {missing}", file=sys.stderr)
        return 1
    if not reason.strip():
        print("🚫 [learn-recall] --reason 이 비어 있다 — 왜 모순이 아닌지 적는다.",
              file=sys.stderr)
        return 1

    digest = resolution_digest([(key_a, by_key[key_a]["text"]),
                                (key_b, by_key[key_b]["text"])])
    entry = {
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "pair": sorted([key_a, key_b]),
        "digest": digest,
        "reason": reason.strip(),
        "by": by,
    }
    RESOLUTIONS.parent.mkdir(parents=True, exist_ok=True)
    with RESOLUTIONS.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"✅ 해소 기록: {entry['pair'][0]} ↔ {entry['pair'][1]}  ({digest})")
    print(f"   사유: {entry['reason']}")
    print("   두 학습의 insight 가 바뀌면 이 기록은 **만료되고** 모순이 다시 보고된다.")
    return 0


def do_resolutions(as_json: bool) -> int:
    """기록된 해소를 보여준다 (만료 여부 포함)."""
    mapping, error = read_resolutions()
    if error:
        print(f"🚫 [learn-recall] 해소 기록을 읽지 못했다 — {error}", file=sys.stderr)
        print("   이 상태에서는 어떤 해소도 인정되지 않는다 (fail-closed).",
              file=sys.stderr)
        return 1
    rows, outcome, _ = load_corpus()
    by_key = {r["key"]: r for r in live_rows(rows)} if not outcome else {}

    items = []
    for pair, meta in mapping.items():
        keys = sorted(pair)
        live = all(k in by_key for k in keys)
        current = resolution_digest([(k, by_key[k]["text"]) for k in keys]) if live else ""
        items.append({"pair": keys, "reason": meta["reason"], "ts": meta["ts"],
                      "state": "valid" if current == meta["digest"] else
                               ("stale" if live else "unknown")})
    if as_json:
        print(json.dumps(items, ensure_ascii=False))
        return 0
    if not items:
        print("ℹ️  기록된 해소 없음")
        return 0
    for item in items:
        mark = {"valid": "✅", "stale": "⏳", "unknown": "❓"}[item["state"]]
        print(f"{mark} {item['pair'][0]} ↔ {item['pair'][1]}  [{item['state']}]")
        print(f"   {item['reason']}")
    return 0


def do_self() -> int:
    """의존성·경로·쓰기 가능 여부를 점검한다."""
    rows, outcome, detail = load_corpus()
    print(f"말뭉치      : {LEARNINGS}")
    print(f"  상태      : {outcome or 'ok'} ({detail})")
    print(f"  활성      : {len(live_rows(rows))}건")
    mapping, error = read_resolutions()
    print(f"해소 기록   : {RESOLUTIONS}")
    print(f"  상태      : {error or 'ok'} ({len(mapping)}건)")
    writable = os.access(ANALYTICS.parent, os.W_OK) if ANALYTICS.parent.exists() else False
    print(f"관측        : {ANALYTICS} (쓰기 가능: {writable})")
    print(f"feature_list: {FEATURES} ({'있음' if FEATURES.exists() else '없음'})")
    return 0 if not outcome and not error else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="learn_recall.py", description="학습 인출 + 그 호출의 관측 (F050)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_recall = sub.add_parser("recall", help="질의 텍스트로 인출")
    p_recall.add_argument("query")
    p_recall.add_argument("--top", type=int, default=TOP_K)
    p_recall.add_argument("--feature", default="")
    p_recall.add_argument("--source", default="cli")
    p_recall.add_argument("--json", action="store_true")

    p_feat = sub.add_parser("feature", help="Feature ID 로 인출 (title+scope+AC)")
    p_feat.add_argument("fid")
    p_feat.add_argument("--top", type=int, default=TOP_K)
    p_feat.add_argument("--source", default="cli")
    p_feat.add_argument("--json", action="store_true")

    p_cap = sub.add_parser("capture-report", help="이번 세션 학습 포획 건수 보고")
    p_cap.add_argument("--json", action="store_true")

    p_res = sub.add_parser("resolve", help="LINT-LEARN 모순 한 쌍을 해소로 기록")
    p_res.add_argument("key_a")
    p_res.add_argument("key_b")
    p_res.add_argument("--reason", required=True)
    p_res.add_argument("--by", default="user-stated")

    p_list = sub.add_parser("resolutions", help="기록된 해소 목록")
    p_list.add_argument("--json", action="store_true")

    sub.add_parser("self", help="의존성·경로 점검")

    args = parser.parse_args(argv)
    if args.cmd == "recall":
        return do_recall(args.query, args.top, args.feature, args.json, args.source)
    if args.cmd == "feature":
        return do_feature(args.fid, args.top, args.json, args.source)
    if args.cmd == "capture-report":
        return do_capture_report(args.json)
    if args.cmd == "resolve":
        return do_resolve(args.key_a, args.key_b, args.reason, args.by)
    if args.cmd == "resolutions":
        return do_resolutions(args.json)
    return do_self()


if __name__ == "__main__":
    sys.exit(main())
