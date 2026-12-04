# SportsMatrix V2 v0.23 — NFL active kickoff windows

The NFL carousel no longer cycles through every game from Thursday through
Monday while a single broadcast is on. It follows the current Pacific-time
kickoff window, with **one full-screen matchup per page**.

- Thursday Night Football, Sunday Night Football, Monday Night Football, and
  other standalone broadcasts: one game pinned in place; live data continues
  refreshing, but there is no carousel rotation or page indicator.
- Sunday 10 AM PT: four games = four full-screen pages, rotating only those
  games. Each uses the existing pregame feature or live/final score-first
  renderer. No three-up pregame slate in the active NFL window.
- The 1:05/1:25 PM afternoon group replaces the morning group when its first
  kickoff arrives; SNF then replaces the afternoon group at its kickoff.
- Within a window, retain both live and final games. A game in overtime does
  not prevent the next kickoff window from taking over.
- Before kickoff, show the next upcoming window. After today's last window,
  retain its results until local midnight. An overnight live game persists
  into the next day.
- Game selection is stable across ESPN refreshes; the window changes only
  when the kickoff block changes.
- CFB keeps its separate ranked/bowl weekend carousel and existing pregame
  three-up layout. Other sports unchanged.
- v0.22 Control Room live mirror continues to show the actual worker frame.

## Install on the Pi

```bash
cd ~/sports/sportsmatrixv2-v0.06
git fetch origin
if git show-ref --verify --quiet refs/heads/feature/v0.23-nfl-active-kickoff-window; then
    git switch feature/v0.23-nfl-active-kickoff-window
else
    git switch --track origin/feature/v0.23-nfl-active-kickoff-window
fi
git pull --ff-only origin feature/v0.23-nfl-active-kickoff-window
git branch --show-current
.venv/bin/python -m unittest discover -s tests -v
```

Only if tests pass, restart the worker and web service (web loads the
updated version label; the display service keeps consuming the same PNG):

```bash
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
systemctl is-active sportsmatrix-v2-worker sportsmatrix-v2-web
cat output/virtual_state.json
```

Look for `nfl-window-1-of-1` for a single broadcast, or
`nfl-window-1-of-4` through `nfl-window-4-of-4` for four simultaneous
matchups. The web Control Room should show the same physical frame.

## Rollback

```bash
git switch feature/v0.22-live-board-mirror
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
```
