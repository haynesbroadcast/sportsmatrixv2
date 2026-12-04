# SportsMatrix V2 v0.24 — NFL hybrid schedule and live focus

Corrects v0.23's overcorrection: the NFL does **not** show every
pregame matchup as an individual full-screen page.

## Display rules

- **No games live:** the remaining Thursday–Monday schedule rotates
  as grouped 3-up pregame matchup slates, organized by Pacific kickoff
  window (Sunday 10AM, Sunday 1PM, etc.). True standalone TNF/SNF/MNF
  games retain their full-screen feature artwork.
- **Thanksgiving:** multiple Thursday kickoffs (early, afternoon,
  evening) share a single 3-up pregame slate even though they are
  separated by hours. The vertical strip says `THU GAMES`, not an
  inaccurate single kickoff time.
- **Exactly one game live:** one full-screen score-first game, **no
  rotation**, while its score/clock continues refreshing.
- **Multiple games live:** one full-screen score-first page per live
  game; rotate only between those live games.
- **No games live again:** return to remaining upcoming pregame
  slates. Completed earlier games are excluded from the upcoming
  carousel. Once no future games remain, show today's finals.
- Pregame slates rotate every 12 seconds; multiple live score pages
  use the existing 30-second default/favorite preference.
- CFB, NHL, basketball, soccer, golf, MLB are unchanged.
- v0.22 accurate Control Room live mirror remains in place.

## Pi installation

```bash
cd ~/sports/sportsmatrixv2-v0.06
git fetch origin
if git show-ref --verify --quiet refs/heads/feature/v0.24-nfl-hybrid-live-focus; then
    git switch feature/v0.24-nfl-hybrid-live-focus
else
    git switch --track origin/feature/v0.24-nfl-hybrid-live-focus
fi
git pull --ff-only origin feature/v0.24-nfl-hybrid-live-focus
git branch --show-current
.venv/bin/python -m unittest discover -s tests -v
```

If tests pass:

```bash
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
systemctl is-active sportsmatrix-v2-worker sportsmatrix-v2-web
cat output/virtual_state.json
```

Worker event IDs now use `nfl-hybrid-1-of-N`. A one-game live
broadcast should remain `1-of-1`; when idle, N counts pregame slate
and standalone feature pages.

## Rollback

```bash
git switch feature/v0.23-nfl-active-kickoff-window
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
```
