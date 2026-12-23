#!/usr/bin/env python3
"""학습 인출의 **배선·관측·fail-closed** 를 잠근다 (F050 / ADR-030, stdlib unittest).

왜 이 파일이 있는가:
  F050 의 결론은 "인출은 고장나지 않았고 **불리지 않았다**" 였다. 그래서 지은 것이
  호출 지점(훅)과 그 호출의 관측(analytics)인데, **배선과 관측은 조용히 죽는다** —
  훅이 안 울려도, 이벤트가 안 남아도 아무 에러가 나지 않고 모든 게이트가 초록이다.
  그 침묵을 잡을 수단이 여기 말고는 없다.

  특히 두 가지를 변이로 관측한다 (주장이 아니라 **판정**이 되도록):
    · 말뭉치 한 줄이 깨졌을 때 **순위를 내지 않는가** (일부만 읽고 낸 순위는
      전부를 읽고 낸 순위와 생김새가 같다 — F040 이 게이트에서 닫은 그 결함)
    · 해소 기록이 **만료되는가** (두 학습의 본문이 바뀌면 면죄부는 끝나야 한다.
      낡은 면죄부는 없는 것보다 나쁘다)

실행:
    python3 tests/test_learn_recall.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_RECALL_REL = ".claude/bin/learn_recall.py"
_LINT_REL = ".claude/bin/lint.py"
_HOOK_REL = ".claude/hooks/post-write-check.sh"

# 모순 쌍 — 하나는 '금지', 하나는 '사용' 을 같은 주제어와 **같은 문장**에 둔다.
_NEG = {"ts": "2026-01-01T00:00:00+09:00", "type": "pitfall", "key": "neg-one",
        "insight": "widgetcache 는 절대 사용 금지다.", "confidence": 9}
_POS = {"ts": "2026-01-02T00:00:00+09:00", "type": "pattern", "key": "pos-one",
        "insight": "widgetcache 를 사용해야 한다. 권장한다.", "confidence": 9}
_TARGET = {"ts": "2026-01-03T00:00:00+09:00", "type": "pitfall", "key": "zarquon-gate",
           "insight": "zarquon 게이트는 플러그보드 범위를 못 구하면 0 으로 읽는다.",
           "confidence": 9}


def _run(root: Path, *args, **kw):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root)}
    return subprocess.run([sys.executable, str(root / _RECALL_REL), *args],
                          capture_output=True, text=True, env=env,
                          cwd=str(root), timeout=120, **kw)


class _Base(unittest.TestCase):
    """격리된 리포 모사본. 실제 `.claude/state/` 는 절대 건드리지 않는다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / ".claude/bin").mkdir(parents=True)
        (self.root / ".claude/hooks").mkdir(parents=True)
        (self.root / ".claude/state").mkdir(parents=True)
        for rel in (_RECALL_REL, _LINT_REL, _HOOK_REL):
            shutil.copy2(_REPO / rel, self.root / rel)
        self.learn = self.root / ".claude/state/learnings.jsonl"
        self.analytics = self.root / ".claude/state/analytics.jsonl"
        self.resolutions = self.root / ".claude/state/learn-resolutions.jsonl"
        self.write_corpus([_NEG, _POS, _TARGET])

    def write_corpus(self, entries):
        self.learn.write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries),
            encoding="utf-8")

    def events(self):
        if not self.analytics.exists():
            return []
        return [json.loads(l) for l in
                self.analytics.read_text(encoding="utf-8").splitlines() if l.strip()]

    def lint_learn(self):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)}
        return subprocess.run(
            [sys.executable, str(self.root / _LINT_REL), "check", "--only=LINT-LEARN"],
            capture_output=True, text=True, env=env, cwd=str(self.root), timeout=120)


class RecallOutcomeTest(_Base):
    """0건 · 말뭉치 없음 · 읽기 실패가 **서로 다른 출력과 코드**를 낸다 (AC3)."""

    def test_hit_is_exit_0_and_observed(self):
        res = _run(self.root, "recall", "zarquon 플러그보드 범위")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("zarquon-gate", res.stdout)
        event = self.events()[-1]
        self.assertEqual(event["event"], "learn_recall")
        self.assertEqual(event["outcome"], "hit")
        self.assertEqual(event["top1"], "zarquon-gate")
        self.assertGreaterEqual(event["returned"], 1)

    def test_no_match_is_exit_2_and_observed(self):
        res = _run(self.root, "recall", "qqqxyzzy nonexistent")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("매칭 0건", res.stdout)
        self.assertEqual(self.events()[-1]["outcome"], "no_match")

    def test_missing_corpus_is_distinguishable_from_no_match(self):
        self.learn.unlink()
        res = _run(self.root, "recall", "zarquon")
        self.assertEqual(res.returncode, 2)
        self.assertEqual(self.events()[-1]["outcome"], "no_corpus")
        # 같은 종료 코드라도 **문구가 다르다** — 사람이 둘을 구별할 수 있어야 한다
        self.assertNotIn("매칭 0건", res.stdout)
        self.assertIn("말뭉치 파일이 없다", res.stdout)

    def test_broken_line_refuses_to_rank(self):
        """변이: 말뭉치 한 줄을 깨뜨린다. 부분 성공을 허용하면 이 테스트가 깨진다."""
        with self.learn.open("a", encoding="utf-8") as handle:
            handle.write("{이건 JSON 이 아니다\n")
        res = _run(self.root, "recall", "zarquon 플러그보드 범위")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(self.events()[-1]["outcome"], "corpus_error")
        # 읽을 수 있던 3줄로 순위를 내면 안 된다 — 전부 읽은 것과 구별되지 않는다
        self.assertNotIn("zarquon-gate", res.stdout)
        self.assertEqual(self.events()[-1]["returned"], 0)


class FeatureQueryTest(_Base):
    """Feature 질의는 `title + scope + AC 2건` 이다 (측정 3 이 잰 그 질의)."""

    def _write_features(self, **over):
        feature = {"id": "F999", "title": "게이트가 범위를 못 구하면", "status": "todo",
                   "passes": False, "scope": ["플러그보드"],
                   "acceptance_criteria": ["zarquon 이 0 으로 읽히지 않는다", "두 번째"]}
        feature.update(over)
        (self.root / "feature_list.json").write_text(
            json.dumps([feature], ensure_ascii=False), encoding="utf-8")

    def test_feature_query_finds_the_learning(self):
        self._write_features()
        res = _run(self.root, "feature", "F999")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("zarquon-gate", res.stdout)
        self.assertEqual(self.events()[-1]["feature_id"], "F999")

    def test_acceptance_criteria_are_part_of_the_query(self):
        """변이: AC 를 빼면 신호가 약해진다 — AC 가 질의에 실제로 들어간다는 판정."""
        self._write_features()
        with_ac = json.loads(_run(self.root, "feature", "F999", "--json").stdout)
        self._write_features(acceptance_criteria=[])
        without_ac = json.loads(_run(self.root, "feature", "F999", "--json").stdout)
        self.assertGreater(with_ac["terms"], without_ac["terms"])

    def test_unknown_feature_is_an_error_not_an_empty_result(self):
        self._write_features()
        res = _run(self.root, "feature", "F000")
        self.assertEqual(res.returncode, 1)


class CaptureReportTest(_Base):
    """신선도는 **보고**한다. 기준선이 없으면 0 이 아니라 '모름' 이다 (AC4)."""

    def test_unknown_baseline_is_not_zero(self):
        res = _run(self.root, "capture-report")
        self.assertEqual(res.returncode, 0)
        self.assertIn("모름", res.stdout)
        self.assertNotIn("0건", res.stdout)

    def test_delta_against_previous_session_end(self):
        self.analytics.write_text(json.dumps(
            {"ts": "2026-01-01T00:00:00+09:00", "event": "session_end",
             "learn_total": 3}, ensure_ascii=False) + "\n", encoding="utf-8")
        report = json.loads(_run(self.root, "capture-report", "--json").stdout)
        self.assertEqual(report["baseline"], 3)
        self.assertEqual(report["delta"], 0)

        self.write_corpus([_NEG, _POS, _TARGET, dict(_TARGET, key="new-one")])
        report = json.loads(_run(self.root, "capture-report", "--json").stdout)
        self.assertEqual(report["delta"], 1)

    def test_unreadable_corpus_reports_no_total(self):
        """기준선을 **틀리게 쓰지 않는다** — 틀린 기준선은 다음 세션을 영영 속인다."""
        with self.learn.open("a", encoding="utf-8") as handle:
            handle.write("not json\n")
        report = json.loads(_run(self.root, "capture-report", "--json").stdout)
        self.assertIsNone(report["total"])


class ResolutionTest(_Base):
    """LINT-LEARN 모순의 해소 경로 (AC5) — 그리고 그 면죄부의 **만료**."""

    def test_contradiction_is_reported_then_resolved(self):
        before = self.lint_learn().stdout
        self.assertIn("| CONCERN |", before)

        res = _run(self.root, "resolve", "neg-one", "pos-one", "--reason", "문맥이 다르다")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        after = self.lint_learn().stdout
        self.assertNotIn("| CONCERN |", after)
        self.assertIn("모순 해소됨", after)
        self.assertIn("| PASS |", after)

    def test_resolution_expires_when_the_text_changes(self):
        """변이: 해소한 뒤 한쪽 본문을 바꾼다. 키로만 묶으면 이 테스트가 깨진다."""
        _run(self.root, "resolve", "neg-one", "pos-one", "--reason", "문맥이 다르다")
        self.assertNotIn("| CONCERN |", self.lint_learn().stdout)

        changed = dict(_NEG, insight="widgetcache 는 이제 정말로 절대 사용 금지다.")
        self.write_corpus([changed, _POS, _TARGET])
        after = self.lint_learn().stdout
        self.assertIn("| CONCERN |", after)
        self.assertIn("만료", after)

    def test_unreadable_resolutions_grant_nothing(self):
        """fail-closed: 해소 기록이 깨지면 **모든** 모순이 다시 보고된다."""
        _run(self.root, "resolve", "neg-one", "pos-one", "--reason", "문맥이 다르다")
        self.resolutions.write_text("{깨진 줄\n", encoding="utf-8")
        after = self.lint_learn().stdout
        self.assertIn("| CONCERN |", after)
        self.assertIn("어떤 해소도 인정하지 않는다", after)

    def test_resolve_rejects_unknown_key(self):
        res = _run(self.root, "resolve", "neg-one", "no-such-key", "--reason", "x")
        self.assertEqual(res.returncode, 1)
        self.assertFalse(self.resolutions.exists())

    def test_resolve_requires_a_reason(self):
        res = _run(self.root, "resolve", "neg-one", "pos-one", "--reason", "   ")
        self.assertEqual(res.returncode, 1)


class HookWiringTest(_Base):
    """배선 자체의 판정 (AC1) — 훅이 울리지 않으면 이 Feature 는 아무것도 아니다."""

    def _fire(self, features):
        (self.root / "feature_list.json").write_text(
            json.dumps(features, ensure_ascii=False), encoding="utf-8")
        payload = json.dumps({"tool_input": {
            "file_path": str(self.root / "feature_list.json")}})
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)}
        return subprocess.run(["bash", str(self.root / _HOOK_REL)],
                              input=payload, capture_output=True, text=True,
                              env=env, cwd=str(self.root), timeout=120)

    def test_opening_a_feature_triggers_recall(self):
        res = self._fire([{"id": "F999", "status": "in-progress", "passes": False,
                           "title": "게이트가 범위를 못 구하면", "scope": ["플러그보드"],
                           "acceptance_criteria": ["zarquon 이 0 으로 읽히지 않는다"]}])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("learn-recall", res.stderr)
        self.assertIn("zarquon-gate", res.stderr)
        self.assertEqual(self.events()[-1]["source"], "post-write-hook")

    def test_feature_not_open_does_not_trigger(self):
        res = self._fire([{"id": "F999", "status": "todo", "passes": False,
                           "title": "게이트가 범위를 못 구하면"}])
        self.assertEqual(res.returncode, 0)
        self.assertNotIn("learn-recall", res.stderr)

    def test_hook_survives_a_broken_corpus(self):
        """말뭉치가 깨져도 편집을 막지 않는다 — 다만 **조용하지도 않다**."""
        with self.learn.open("a", encoding="utf-8") as handle:
            handle.write("not json\n")
        res = self._fire([{"id": "F999", "status": "in-progress", "passes": False,
                           "title": "게이트", "scope": [], "acceptance_criteria": []}])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("읽지 못했다", res.stderr)


class ContradictionCoverageTest(_Base):
    """주제당 **한 쌍**이 아니라 **교차 쌍 전수**를 본다 (AC5).

    전 판은 `negs[0]`/`poss[0]` 한 쌍만 보고했다. 해소 경로가 생기기 전에는 CONCERN 이
    어쨌든 남아 있었지만, 경로가 생긴 뒤로는 **그 한 쌍의 면죄부가 주제 전체의
    면죄부**가 됐다 — 기능을 더하다 게이트를 껐다.
    """

    _TOPIC = "widgetcache"
    _NEG_TWO = {"ts": "2026-01-01T12:00:00+09:00", "type": "pitfall", "key": "neg-two",
                "insight": "widgetcache 는 절대 쓰면 안 된다. 금지다.", "confidence": 9}

    def test_resolving_one_pair_does_not_absolve_the_other(self):
        """변이: 주제당 첫 쌍만 보도록 되돌리면 이 테스트가 깨진다."""
        self.write_corpus([_NEG, self._NEG_TWO, _POS])
        before = self.lint_learn().stdout
        self.assertIn("neg-one", before)
        self.assertIn("neg-two", before)

        res = _run(self.root, "resolve", "neg-one", "pos-one", "--reason", "문맥이 다르다")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        after = self.lint_learn().stdout
        self.assertIn("모순 해소됨", after)
        # 해소한 것은 한 쌍뿐이다 — 나머지 쌍은 **여전히 보고돼야 한다**
        self.assertIn("| CONCERN |", after)
        self.assertIn("neg-two", after)
        self.assertNotIn("| PASS |", after)

    def test_every_cross_pair_is_either_reported_or_resolved(self):
        """보고 + 해소 = 교차 쌍 전수. 둘 다 아닌 쌍은 **아무도 본 적이 없다**."""
        self.write_corpus([_NEG, self._NEG_TWO, _POS])
        _run(self.root, "resolve", "neg-one", "pos-one", "--reason", "문맥이 다르다")
        out = self.lint_learn().stdout
        reported = out.count("모순 가능성")
        resolved = out.count("모순 해소됨")
        self.assertIn(f"교차쌍 {reported + resolved}건", out)
        self.assertEqual(reported + resolved, 2)

    def test_pair_selection_is_deterministic(self):
        """set 순서로 첫 쌍을 고르면 실행마다 다른 쌍이 보고된다 (PYTHONHASHSEED)."""
        self.write_corpus([_NEG, self._NEG_TWO, _POS, _TARGET])
        runs = {self.lint_learn().stdout for _ in range(4)}
        self.assertEqual(len(runs), 1, "같은 입력에 서로 다른 출력이 나왔다")


class ClauseSentimentTest(_Base):
    """극성은 **절**에 붙고, 본문은 **두 세대 스키마**를 읽고, 분할기는 식별자를 쪼개지 않는다."""

    def test_new_schema_contradiction_is_caught(self):
        """변이: `_learn_text` 를 `insight` 전용으로 되돌리면 이 테스트가 깨진다."""
        self.write_corpus([
            {"ts": "2026-10-01T00:00:00+09:00", "type": "pitfall", "id": "ng-neg",
             "title": "신세대 스키마 1", "body": "zarkwidget 는 절대 사용 금지다."},
            {"ts": "2026-10-02T00:00:00+09:00", "type": "pattern", "id": "ng-pos",
             "title": "신세대 스키마 2", "body": "zarkwidget 를 사용해야 한다."},
        ])
        out = self.lint_learn().stdout
        self.assertIn("| CONCERN |", out)
        self.assertIn("zarkwidget", out)
        self.assertIn("ng-neg", out)
        self.assertIn("ng-pos", out)

    def test_unrelated_clause_is_not_tainted_by_the_ban_clause(self):
        """변이: 극성을 글 전체에 붙이면 이 테스트가 깨진다.

        한 글 안에서 `금지` 절과 **무관한 절**의 주제어(`위젯캐시`)는 부정으로 물들지
        않는다. 전 판은 글에 `금지` 가 한 번 나오면 그 글의 **모든** 주제어를 neg 로
        만들었고, 20건 중 다수가 그렇게 만들어진 가짜였다.
        """
        self.write_corpus([
            {"ts": "2026-02-01T00:00:00+09:00", "type": "pitfall", "key": "mixed-one",
             "insight": "플러그보드 사용 금지다. 위젯캐시 구현은 별도 모듈에 둔다."},
            {"ts": "2026-02-02T00:00:00+09:00", "type": "pattern", "key": "pos-widget",
             "insight": "위젯캐시 를 사용해야 한다."},
        ])
        out = self.lint_learn().stdout
        self.assertNotIn("| CONCERN |", out)
        self.assertNotIn("위젯캐시", out)
        self.assertIn("| PASS |", out)

    def test_dotted_identifier_contradiction_is_caught(self):
        """변이: 분할기를 `[.!?\\n]+` 로 되돌리면 이 테스트가 깨진다.

        `verify_loop.py` 의 점에서 자르면 식별자가 극성 키워드와 **다른 절**로
        떨어져 나가 그 모순이 영영 보고되지 않는다 (실제 말뭉치의 문장부호 중
        1/4 가 토큰 내부다).
        """
        self.write_corpus([
            {"ts": "2026-03-01T00:00:00+09:00", "type": "pitfall", "key": "dot-neg",
             "insight": "verify_loop.py 는 직접 호출 금지다."},
            {"ts": "2026-03-02T00:00:00+09:00", "type": "pattern", "key": "dot-pos",
             "insight": "verify_loop.py 를 직접 사용해야 한다."},
        ])
        out = self.lint_learn().stdout
        self.assertIn("| CONCERN |", out)
        self.assertIn("verify_loop.py", out)


class ReadFailureEnumerationTest(_Base):
    """읽기 실패의 **입력을 열거해서** 닫는다 (AC2·AC3).

    전 판은 `except OSError` 로만 막아서 **디코드 실패**(`UnicodeDecodeError` 는
    `ValueError` 계열)를 놓쳤고, 그 입력에서는 트레이스백으로 죽어 `corpus_error`
    이벤트조차 남지 않았다. 해소 기록 쪽은 **비객체 줄**을 보지 않아 AttributeError
    로 죽었고, `check_learn` 의 포괄 `except` 가 그것을 INFO 한 줄로 삼켜
    **CONCERN 0 · PASS 0** 이 됐다 — 모순이 재보고되지도, 통과가 선언되지도 않는
    판정 부재가 초록처럼 보였다.
    """

    def _break_corpus(self, kind):
        if kind == "파일 없음":
            self.learn.unlink()
        elif kind == "OSError":
            self.learn.unlink()
            self.learn.mkdir()          # 디렉토리를 읽으면 IsADirectoryError
        elif kind == "디코드 실패":
            self.learn.write_bytes(b'{"key": "a", "insight": "\xff\xfe"}\n')
        elif kind == "JSON 오류":
            with self.learn.open("a", encoding="utf-8") as handle:
                handle.write("{이건 JSON 이 아니다\n")
        elif kind == "비객체":
            with self.learn.open("a", encoding="utf-8") as handle:
                handle.write("[1, 2]\n")
        else:
            raise AssertionError(kind)

    def test_corpus_read_failures_are_enumerated(self):
        expected = {
            "파일 없음": (2, "no_corpus"),
            "OSError": (1, "corpus_error"),
            "디코드 실패": (1, "corpus_error"),
            "JSON 오류": (1, "corpus_error"),
            "비객체": (1, "corpus_error"),
        }
        for kind, (code, outcome) in expected.items():
            with self.subTest(input=kind):
                self.setUp()
                self._break_corpus(kind)
                res = _run(self.root, "recall", "zarquon 플러그보드 범위")
                self.assertEqual(res.returncode, code, res.stdout + res.stderr)
                self.assertNotIn("Traceback", res.stderr)
                event = self.events()[-1]
                self.assertEqual(event["outcome"], outcome)
                self.assertEqual(event["returned"], 0)
                self.assertNotIn("zarquon-gate", res.stdout)

    def test_corpus_accepts_entries_without_key_or_body(self):
        """열거의 나머지 칸 — 말뭉치에 '형식 오류' 는 **없다**. 그것이 설계다.

        key 도 body 도 없는 객체는 거부가 아니라 **빈 문서**로 들어온다 (점수 0 이라
        순위에 오르지 않는다). 거부하면 과거 줄 하나가 전체 인출을 영영 막는다.
        """
        self.write_corpus([_TARGET, {"ts": "2026-01-04T00:00:00+09:00"}])
        res = _run(self.root, "recall", "zarquon 플러그보드 범위")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.events()[-1]["outcome"], "hit")

    def _break_resolutions(self, kind):
        if kind == "OSError":
            self.resolutions.mkdir()
        elif kind == "디코드 실패":
            self.resolutions.write_bytes(b'\xff\xfe\n')
        elif kind == "JSON 오류":
            self.resolutions.write_text("{깨진 줄\n", encoding="utf-8")
        elif kind == "비객체":
            self.resolutions.write_text("[1, 2]\n", encoding="utf-8")
        elif kind == "형식 오류":
            self.resolutions.write_text(
                json.dumps({"pair": ["neg-one"], "reason": "x"}) + "\n",
                encoding="utf-8")
        else:
            raise AssertionError(kind)

    def test_resolution_read_failures_grant_nothing_and_say_so(self):
        for kind in ("OSError", "디코드 실패", "JSON 오류", "비객체", "형식 오류"):
            with self.subTest(input=kind):
                self.setUp()
                _run(self.root, "resolve", "neg-one", "pos-one", "--reason", "문맥")
                self.resolutions.unlink()
                self._break_resolutions(kind)

                listing = _run(self.root, "resolutions")
                self.assertEqual(listing.returncode, 1, listing.stdout + listing.stderr)
                self.assertNotIn("Traceback", listing.stderr)

                out = self.lint_learn().stdout
                self.assertIn("어떤 해소도 인정하지 않는다", out)
                # 면죄부가 무효면 **모순이 다시 보고돼야** 한다 — INFO 한 줄로 끝나면
                # CONCERN 도 PASS 도 없는 '판정 부재' 가 된다
                self.assertIn("모순 가능성", out)
                self.assertNotIn("| PASS |", out)

    def test_missing_resolutions_file_is_not_an_error(self):
        """열거의 첫 칸 — 파일 없음은 실패가 아니라 '해소 0건' 이다."""
        self.assertFalse(self.resolutions.exists())
        listing = _run(self.root, "resolutions")
        self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)
        out = self.lint_learn().stdout
        self.assertNotIn("어떤 해소도 인정하지 않는다", out)
        self.assertIn("모순 가능성", out)


class GitFixtureHookTest(_Base):
    """훅의 '여는 순간' 술어를 **git 리포**로 고정한다 (AC1).

    비-git tmp 에서는 `prev` 가 늘 비어 있어 '이미 in-progress → 침묵' 분기에
    **한 번도 도달하지 않는다**. 그래서 "in-progress 면 항상 발화" 변이가 생존했다.
    실트리는 git 이고 비교 기준은 `HEAD` 다 — 그 사실을 여기서 잠근다.
    """

    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.learn = self.root / ".claude/state/learnings.jsonl"
        self.analytics = self.root / ".claude/state/analytics.jsonl"
        self.resolutions = self.root / ".claude/state/learn-resolutions.jsonl"
        self.features = self.root / "feature_list.json"
        self._git("init", "-q", "-b", "main")
        self._git("config", "user.email", "t@example.invalid")
        self._git("config", "user.name", "test")

    def _git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args],
                              capture_output=True, text=True, timeout=120)

    def _feature(self, fid, status):
        return {"id": fid, "status": status, "passes": False,
                "title": "게이트가 범위를 못 구하면", "scope": ["플러그보드"],
                "acceptance_criteria": ["zarquon 이 0 으로 읽히지 않는다"]}

    def _write(self, features):
        self.features.write_text(json.dumps(features, ensure_ascii=False),
                                 encoding="utf-8")

    def _commit(self, features):
        self._write(features)
        self._git("add", "feature_list.json")
        self._git("commit", "-q", "-m", "fixture")

    def _fire(self):
        payload = json.dumps({"tool_input": {"file_path": str(self.features)}})
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)}
        return subprocess.run(["bash", str(self.root / _HOOK_REL)],
                              input=payload, capture_output=True, text=True,
                              env=env, cwd=str(self.root), timeout=120)

    def _recalls(self):
        return [e for e in self.events() if e.get("event") == "learn_recall"]

    def test_head_todo_opens_and_fires(self):
        self._commit([self._feature("F001", "todo")])
        self._write([self._feature("F001", "in-progress")])
        res = self._fire()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("zarquon-gate", res.stderr)
        self.assertEqual([e["feature_id"] for e in self._recalls()], ["F001"])

    def test_head_already_in_progress_stays_silent(self):
        """변이: '전이' 술어를 빼고 in-progress 면 항상 발화하면 이 테스트가 깨진다."""
        self._commit([self._feature("F001", "in-progress")])
        self._write([self._feature("F001", "in-progress")])
        res = self._fire()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("learn-recall", res.stderr)
        self.assertEqual(self._recalls(), [])

    def test_only_the_newly_opened_feature_fires(self):
        self._commit([self._feature("F001", "in-progress"),
                      self._feature("F002", "todo")])
        self._write([self._feature("F001", "in-progress"),
                     self._feature("F002", "in-progress")])
        res = self._fire()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual([e["feature_id"] for e in self._recalls()], ["F002"])

    def test_uncommitted_rewrite_fires_again_until_committed(self):
        """문서가 주장하는 **그대로**를 잠근다 — 기준은 직전 편집이 아니라 `HEAD` 다.

        훅은 `git show HEAD:…` 말고 과거를 기억하지 않는다. 그래서 커밋 전에는 같은
        전이가 다시 울리고, 커밋 뒤에는 침묵한다. ADR-030 결정 2 와 훅 주석이 이
        셋째 줄을 빠뜨려 '재개할 때는 울리지 않는다' 가 커밋 뒤에만 참이었다.
        """
        self._commit([self._feature("F001", "todo")])
        self._write([self._feature("F001", "in-progress")])
        self._fire()
        self.assertEqual(len(self._recalls()), 1)

        self._write([self._feature("F001", "in-progress")])   # 커밋 전 재기록
        self._fire()
        self.assertEqual(len(self._recalls()), 2, "커밋 전에는 다시 운다")

        self._git("add", "feature_list.json")
        self._git("commit", "-q", "-m", "open F001")
        self._write([self._feature("F001", "in-progress")])
        self._fire()
        self.assertEqual(len(self._recalls()), 2, "커밋 뒤에는 침묵한다")


_MEASUREMENTS = _REPO / "docs" / "measurements"


@unittest.skipUnless(_MEASUREMENTS.is_dir(),
                     "docs/measurements/ 는 메인 리포 전용 (미러 계약 밖)")
class MeasurementScriptsTest(unittest.TestCase):
    """`docs/measurements/` 의 세 스크립트가 **그대로 돈다** (AC6).

    변형에는 이 디렉토리가 없다 — 미러 대상은 `.claude/*`·`CLAUDE.md`·`docs/adr/*`
    뿐이다. 대상이 없는 곳에서 돌리면 상시 실패가 되고, 상시 실패는 꺼진다
    (ADR-029 가 동결 가드에서 얻은 교훈을 같은 모양으로 적용한다).
    """

    def test_three_scripts_run(self):
        for name in ("retrieval_exp.py", "rank_exp.py", "wiring_sim.py"):
            with self.subTest(script=name):
                res = subprocess.run(
                    [sys.executable, name], capture_output=True, text=True,
                    cwd=str(_REPO / "docs" / "measurements"), timeout=300)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_unlabeled_learning_fails_immediately(self):
        """변이: 라벨 없는 학습 1건을 더한다. 조용히 넘어가면 이 테스트가 깨진다."""
        sys.path.insert(0, str(_REPO / "docs" / "measurements"))
        sys.path.insert(0, str(_REPO / ".claude" / "bin"))
        import learn_recall
        import retrieval_exp

        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "learnings.jsonl"
            rows, outcome, _ = learn_recall.load_corpus()
            self.assertFalse(outcome, "실제 말뭉치를 읽지 못했다")
            lines = (_REPO / ".claude/state/learnings.jsonl").read_text(
                encoding="utf-8").rstrip("\n").split("\n")
            lines.append(json.dumps({"ts": "2026-12-31T00:00:00+09:00",
                                     "type": "pattern", "key": "unlabeled",
                                     "insight": "라벨이 없다"}, ensure_ascii=False))
            fake.write_text("\n".join(lines) + "\n", encoding="utf-8")

            original = learn_recall.LEARNINGS
            learn_recall.LEARNINGS = fake
            try:
                with self.assertRaises(AssertionError):
                    retrieval_exp.load()
            finally:
                learn_recall.LEARNINGS = original
            # 원복 후에는 통과해야 한다 (라벨과 말뭉치가 맞는 상태)
            self.assertEqual(len(retrieval_exp.load()), len(rows))


if __name__ == "__main__":
    unittest.main(verbosity=2)
