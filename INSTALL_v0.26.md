# SportsMatrix V2 v0.26 — Team logo integrity

This update addresses missing CFB logos such as Texas Tech (TTU) and
standardizes team artwork across all supported team sports: CFB, NFL,
NHL, NBA, WNBA, MLS, NWSL, EPL and MLB (MLB's R/H/E display remains
text-only by design).

## What changed

- A single league-scoped image pipeline replaces the inconsistent NFL,
  CFB, NHL and other-sports caches.
- Prefer ESPN's team-provided logo URLs. For NCAA football, also try
  ESPN's numeric-ID artwork path if the game feed omits a logo URL.
  **Texas Tech: TTU = ESPN team 2641**, with fallback
  `https://a.espncdn.com/i/teamlogos/ncaa/500/2641.png`.
- Reject a known team-ID mismatch or NCAA artwork URL containing a
  different team ID; never silently substitute another team's logo.
- Reject empty, corrupt, tiny, oversize or invisible images. Store
  verified RGBA PNGs in a new cache version and preserve the artwork's
  original aspect ratio when resizing to 128×64 display slots.
- Re-download corrupt cache entries. If no valid artwork is available,
  render the team's abbreviation rather than a fabricated graphic.
- The v0.25 web updater and all sports display logic remain unchanged.

## Full live logo inventory

```bash
cd ~/sports/sportsmatrixv2-v0.06
.venv/bin/python -m sportsmatrix.logo_audit --all
```

This queries each ESPN team directory and attempts to load each listed
team's image. The results are saved to
`output/logo_audit/report.json` and each league's labeled visual
contact sheet to `output/logo_audit/<league>_contact_sheet.png`.
The separate GitHub Actions **Live team logo audit** workflow runs the
same check and uploads the report/contact sheets as an artifact.

The report explicitly lists **missing**, **identity_mismatch** and
catalog errors. It is a machine-check of URLs, image validity, and
basic ESPN team-ID correspondence, not proof that every mark is the
latest officially approved branding. Review the contact sheets for
visual correctness.

To fail a manual run when anything is missing, add `--strict`.
The default audit does not fail the workflow for a temporary external
logo outage; the report still records it.

## Install on sportsmatrix-lab

```bash
cd ~/sports/sportsmatrixv2-v0.06
git fetch origin
git switch --track origin/feature/v0.26-team-logo-integrity
.venv/bin/python -m unittest discover -s tests -v
```

After tests pass:

```bash
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
```

No need to clear your existing logo cache. The new verified cache is
isolated under `assets/team_logos/v026/`.

Rollback:

```bash
git switch feature/v0.25-web-updater
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
```
