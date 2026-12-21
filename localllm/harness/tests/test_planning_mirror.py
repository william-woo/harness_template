"""test_planning_mirror.py — 기획 하네스 **두 사본**이 같은가 (ADR-026 결정 19-bis).

`LINT-CO` 가 이 디렉토리를 보지 못하게 된 자리를 메운다. 결정 19 까지는 사본이 넷
(메인 + 활성 3 변형)이었고 전부 변형 루트 안이라 `check_content_overlay` 가 상대경로로
묶어 비교했다. 결정 19-bis 가 사본을 **템플릿 루트 한 벌**로 줄이면서 그 경로가 끊겼다:

  - 템플릿 루트는 **어느 변형 루트에도 속하지 않는다** → `_co_collect` 의 상대경로
    묶음에 들어가지 않는다
  - MAIN 쪽에서 본 `src/harness_template/` 는 **중첩 리포**라 `git ls-files` 에 잡히지
    않아 미러 계약 밖으로 필터된다
  - 남은 MAIN 한 벌은 `shared`(사본 ≥2)에 못 들어 **비교가 일어나지 않는다**

즉 가드를 지우면 `lint --strict` 는 계속 `0 BLOCK` 인데 아무것도 안 보는 상태가 된다 —
이 리포가 반복해서 고발해 온 '초록이 거짓' 이다. 그래서 검사기에서 **테스트로 옮겼다**.

두 층이다:
  1. **결함 도출** (`MirrorDeltaTest`) — 비교 함수에 합성 입력을 먹여 누락·잉여·불일치가
     각각 **그 이름으로** 잡히는지 본다. 실트리가 마침 깨끗하면 2층은 아무것도
     구별하지 못하므로, 메커니즘은 실트리와 무관하게 관측한다.
  2. **실트리** (`RealTreeMirrorTest`) — 두 리포의 git 추적 목록에서 집합을 **도출**해
     바이트로 비교한다. 손 목록을 두면 그것이 또 하나의 경계가 되어 갈린다.
"""

import hashlib
import subprocess
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_MAIN_PLAN = _PROJECT_ROOT / "planning-harness"
_TEMPLATE = _PROJECT_ROOT / "src" / "harness_template"
_TMPL_PLAN = _TEMPLATE / "planning-harness"


def _tracked(repo: Path, prefix: str) -> dict:
    """`repo` 안에서 `prefix/` 아래 **git 추적 파일**의 `{상대경로: 해시}`.

    경계를 '디스크에 있는 것' 이 아니라 '추적되는 것' 으로 잡는다 — 미러 계약이
    그것이기 때문이다. gitignore 된 로컬 산출물이 섞이면 거짓 실패가 난다
    (`mirror-files` 가 rsync 113 vs 검사기 83 으로 갈렸던 것과 같은 함정).

    git 을 쓸 수 없는 배치면 `None` — 호출자가 skip 한다. 빈 dict 로 돌려주면
    '추적 0건' 과 'git 없음' 이 같아져 비교가 공회전한다.
    """
    try:
        out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", prefix],
                             capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    files = {}
    for raw in out.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8")
        q = repo / rel
        if not q.is_file():
            continue            # 추적되는데 워크트리에 없다 — 비교 대상이 아니다
        files[str(Path(rel).relative_to(prefix))] = hashlib.sha256(
            q.read_bytes()).hexdigest()[:12]
    return files


def _mirror_delta(main: dict, tmpl: dict, exclude: set) -> dict:
    """두 사본의 차이를 **종류별로** 낸다. 순수 함수 — 1층이 여기에 합성 입력을 먹인다.

    `exclude` 는 메인에만 있어야 하는 것(우리 제품 brief). 제외는 **메인 쪽에만**
    적용한다 — 템플릿에 brief 가 섞여 들어오면 그것은 잉여로 잡혀야 한다.
    """
    expected = {rel: h for rel, h in main.items() if rel not in exclude}
    return {
        "누락": sorted(set(expected) - set(tmpl)),
        "잉여": sorted(set(tmpl) - set(expected)),
        "불일치": sorted(rel for rel in set(expected) & set(tmpl)
                       if expected[rel] != tmpl[rel]),
    }


class MirrorDeltaTest(unittest.TestCase):
    """1층 — 비교 함수가 세 종류의 차이를 **각각** 잡는가."""

    MAIN = {"CLAUDE.md": "aaa", "bin/x.py": "bbb", "docs/product/p-brief.md": "ccc"}
    EXCL = {"docs/product/p-brief.md"}

    def test_같으면_차이가_없다(self):
        tmpl = {"CLAUDE.md": "aaa", "bin/x.py": "bbb"}
        self.assertEqual(_mirror_delta(self.MAIN, tmpl, self.EXCL),
                         {"누락": [], "잉여": [], "불일치": []})

    def test_템플릿에_없으면_누락으로_잡힌다(self):
        tmpl = {"CLAUDE.md": "aaa"}
        self.assertEqual(_mirror_delta(self.MAIN, tmpl, self.EXCL)["누락"], ["bin/x.py"])

    def test_템플릿에만_있으면_잉여로_잡힌다(self):
        tmpl = {"CLAUDE.md": "aaa", "bin/x.py": "bbb", "bin/z.py": "zzz"}
        self.assertEqual(_mirror_delta(self.MAIN, tmpl, self.EXCL)["잉여"], ["bin/z.py"])

    def test_내용이_다르면_불일치로_잡힌다(self):
        tmpl = {"CLAUDE.md": "aaa", "bin/x.py": "DIFFERENT"}
        self.assertEqual(_mirror_delta(self.MAIN, tmpl, self.EXCL)["불일치"], ["bin/x.py"])

    def test_brief_가_템플릿에_있으면_잉여다(self):
        """제외는 메인 쪽에만 건다 — 양쪽에 걸면 brief 유출이 **면죄**된다."""
        tmpl = {"CLAUDE.md": "aaa", "bin/x.py": "bbb", "docs/product/p-brief.md": "ccc"}
        self.assertEqual(_mirror_delta(self.MAIN, tmpl, self.EXCL)["잉여"],
                         ["docs/product/p-brief.md"])


class RealTreeMirrorTest(unittest.TestCase):
    """2층 — 실제 두 사본이 같은가."""

    def setUp(self):
        if not _TMPL_PLAN.is_dir():
            # 템플릿 트리를 안 가져가는 배치 — 사본이 하나뿐이라 지킬 관계가 없다.
            self.skipTest("템플릿 트리 없음 — 단독 배포")
        self.main = _tracked(_PROJECT_ROOT, "planning-harness")
        self.tmpl = _tracked(_TEMPLATE, "planning-harness")
        if self.main is None or self.tmpl is None:
            self.skipTest("git 추적 목록을 쓸 수 없다 — '추적되는 내용' 계약이 없다")

    def _briefs(self) -> set:
        """제외 집합을 **`plan_lint` 에게 묻는다.**

        '무엇이 brief 인가' 의 경계는 거기 한 곳에 있다. 여기 글로브를 또 적으면
        같은 사실에 경계가 둘이 되고, 둘은 갈린다 (handoff 게이트가 `*-brief.md` 를
        보고 검사기는 `*.md` 를 봐서 창이 열렸던 것과 같은 함정 — F044 리뷰 MUST-2).
        """
        out = subprocess.run(
            ["python3", ".claude/bin/plan_lint.py", "targets"],
            cwd=str(_MAIN_PLAN), capture_output=True, text=True)
        if out.returncode == 2:
            return set()        # brief 0건 — 제외할 것이 없다
        self.assertEqual(out.returncode, 0,
                         f"`plan_lint.py targets` 가 예상 밖 종료({out.returncode}) — "
                         "'brief 없음' 이 아니라 검사기 고장이다")
        return {str(Path(line).resolve().relative_to(_MAIN_PLAN))
                for line in out.stdout.split("\n") if line.strip()}

    def test_두_사본이_같다(self):
        delta = _mirror_delta(self.main, self.tmpl, self._briefs())
        self.assertEqual(delta, {"누락": [], "잉여": [], "불일치": []},
                         "기획 하네스 두 사본이 갈렸다 — 고칠 때 "
                         "`src/harness_template/planning-harness/` 를 **같은 커밋에서** "
                         f"맞춘다 (ADR-026 결정 19-bis): {delta}")

    def test_비교가_공회전하지_않는다(self):
        """비교한 파일이 0건이면 위 단언은 **무조건 통과**한다.

        `prefix` 오타·경로 이동 하나로 가드가 통째로 꺼지는 길이라, 양을 함께 본다.
        수를 적지 않는다 — 양쪽이 **비어 있지 않다**는 것만 본다.
        """
        self.assertTrue(self.main, "메인 쪽 추적 파일이 0건 — 경로가 바뀌었다")
        self.assertTrue(self.tmpl, "템플릿 쪽 추적 파일이 0건 — 경로가 바뀌었다")

    def test_동명_두_에이전트가_갈라진_채로_있다(self):
        """
        `product-manager.md` 가 **둘인데 어느 검사기도 둘의 관계를 지키지 않았다**
        (F045 AC7-A).

        개명하는 길도 있었지만 택하지 않았다 — 두 문서 다 그 역할의 이름이 맞고,
        이름을 비트는 것은 호출 어휘(`Use the product-manager agent to …`)를 포트마다
        갈라 놓는다. 대신 **'걷어낸 것' 을 테스트로 고정한다**: 기획 쪽에 개발
        라이프사이클의 기제(`--from=` 중간 진입 · `passes` · `product-cycle` 단계
        게이트)가 **없어야** 한다. 섞이면 그 순간 둘은 '다른 문서' 가 아니라
        '한쪽만 낡은 사본' 이 된다.

        **인용(`>`)은 본문에서 걷어낸다.** 기획 쪽 문서는 두 문서의 관계를 설명하며
        그 토큰들을 **인용한다** — 설명을 지워야 통과하는 가드는 설명을 지우게 만든다
        (`handoff` 게이트에서 주석을 걷어내는 것과 같은 이유).

        **양방향으로 본다.** 메인 쪽이 그 기제를 잃으면 이 테스트는 아무것도 지키지
        못하므로, 거기 있다는 것부터 고정한다.
        """
        markers = ("--from=", "passes", "product-cycle", "단계 게이트")
        main_agent = _PROJECT_ROOT / ".claude" / "agents" / "product-manager.md"
        plan_agent = _MAIN_PLAN / ".claude" / "agents" / "product-manager.md"
        if not main_agent.is_file():
            self.skipTest("개발 하네스 밖 — 비교할 동명 문서가 없다")
        self.assertTrue(plan_agent.is_file(), f"기획 쪽 에이전트가 없다: {plan_agent}")

        def body(path: Path) -> str:
            """인용(설명) 줄을 걷어낸 본문 — 에이전트가 **따라 하는 자리**."""
            return "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                             if not line.lstrip().startswith(">"))

        main_body, plan_body = body(main_agent), body(plan_agent)
        for marker in markers:
            with self.subTest(기제=marker):
                self.assertIn(
                    marker, main_body,
                    f"메인 PM 이 `{marker}` 를 더 이상 쓰지 않는다 — 그러면 아래 "
                    "단언은 '걷어냈다' 가 아니라 '애초에 없었다' 를 본다")
                self.assertNotIn(
                    marker, plan_body,
                    f"기획 PM 본문에 `{marker}` 가 들어왔다 — 기획 하네스에는 그 "
                    "단계도 그 권한 필드도 **없다**. 동명 두 문서가 갈라져 있다는 "
                    "것이 ADR-026 결정 6 의 전제다")

    def test_변형_안에_사본이_남아_있지_않다(self):
        """결정 19-bis 는 **한 벌**이다. 변형 안에 남으면 가드 밖 사본이 생긴다.

        `LINT-CO` 는 변형 안의 사본을 서로 비교할 뿐 템플릿 루트와는 못 맞춘다 —
        그래서 '변형에 둘, 루트에 하나' 는 조용히 갈릴 수 있는 배치다.

        경계는 **git 추적**이다. 디스크를 훑으면 `__pycache__` 같은 미추적 잔여물이
        사본으로 잡혀 거짓 실패가 난다 — 배포되는 것은 추적되는 것뿐이므로
        '사본이 남았다' 의 뜻도 거기 맞춘다 (같은 함정: `mirror-files` 가 rsync
        113 vs 검사기 83 으로 갈렸던 것).
        """
        out = subprocess.run(
            ["git", "-C", str(_TEMPLATE), "ls-files", "-z",
             "*/harness/planning-harness/*"],
            capture_output=True)
        strays = sorted(raw.decode("utf-8")
                        for raw in out.stdout.split(b"\0") if raw)
        self.assertEqual(strays, [],
                         "변형 안에 기획 하네스 사본이 남았다 — 템플릿 루트 한 벌로 "
                         f"모은다 (ADR-026 결정 19-bis): {strays[:5]}")


if __name__ == "__main__":
    unittest.main()
