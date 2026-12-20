# ⚠️ 이 디렉토리에 자격증명을 두지 마십시오

**여기는 리포 트리 안입니다.** 예전 안내는 Graph 토큰을 이 디렉토리의 `teams_token.txt` 에
넣으라고 했는데, 그 지침은 **철회**합니다 (F019 리뷰 MUST-4).

이유는 두 가지입니다:

1. **백업 유출 경로** — `backup.py sync` 는 프로젝트 산출물을 백업 리포로 push 합니다.
   `.claude/state/consortium/` 이 제외 목록에 없으면 토큰이 그대로 따라갑니다.
   (지금은 제외·차단 패턴을 추가했지만, 애초에 리포 안에 두지 않는 것이 옳습니다.)
2. **`docs/consortium-gateway-setup.md` 와 충돌** — 그 문서는 `~/.config/consortium/` 을
   씁니다. 지침이 둘이면 둘 중 위험한 쪽을 누군가는 따릅니다.

## 올바른 위치

```bash
mkdir -p ~/.config/consortium && chmod 700 ~/.config/consortium
printf '%s\n' 'PASTE_VALUE_HERE' > ~/.config/consortium/teams_webhook.txt
chmod 600 ~/.config/consortium/teams_webhook.txt
```

사용할 때는 환경변수로 주입합니다 — 값이 명령줄·로그에 남지 않게 파일에서 읽어 씁니다:

```bash
CONSORTIUM_TEAMS_WEBHOOK="$(< ~/.config/consortium/teams_webhook.txt)" \
  python3 .claude/bin/consortium.py gateway teams
```

수신(Graph 폴링)에 필요한 토큰·ID도 같은 자리에 둡니다. 자세한 절차와 앱 등록 권한은
`docs/consortium-gateway-setup.md` 를 따르십시오 — **그 문서가 유일한 지침**입니다.

## 이 디렉토리는 왜 남아 있나

과거 안내를 따라 이미 파일을 만든 사람이 이 경고를 보도록 두었습니다.
`teams_*.txt` 에 값이 들어 있다면 **지금 지우고** `~/.config/consortium/` 으로 옮기십시오.
