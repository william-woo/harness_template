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
