"""Live ESPN team logo inventory: availability, identity, format, contact sheets.

Run: python -m sportsmatrix.logo_audit --all
Requires network; never substitutes sample/fictional logos for failures.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import logging
from pathlib import Path
import re
import time

import requests
from PIL import Image, ImageDraw, ImageFont

from render.team_logos import LEAGUES, identity_issue, load, logo_urls

BASE = Path(__file__).resolve().parent.parent
OUT = BASE / "output" / "logo_audit"
PATHS = {
    "cfb": "football/college-football",
    "nfl": "football/nfl",
    "nhl": "hockey/nhl",
    "nba": "basketball/nba",
    "wnba": "basketball/wnba",
    "mlb": "baseball/mlb",
    "mls": "soccer/usa.1",
    "nwsl": "soccer/usa.nwsl",
    "epl": "soccer/eng.1",
}
LOG = logging.getLogger("sportsmatrix.logo_audit")


def teams_from_catalog(data):
    """Read all ESPN teams, across divisions/leagues, without duplicates."""
    teams = {}
    for sport in data.get("sports") or []:
        for league in sport.get("leagues") or []:
            for record in league.get("teams") or []:
                team = record.get("team") if isinstance(record, dict) else None
                if not isinstance(team, dict):
                    continue
                ident = str(team.get("id") or "")
                if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", ident):
                    teams[ident] = team
    return sorted(teams.values(), key=lambda t: str(t.get("displayName") or t.get("name") or t.get("id")))


def fetch_catalog(league):
    response = requests.get(
        f"https://site.api.espn.com/apis/site/v2/sports/{PATHS[league]}/teams",
        params={"limit": 1000},
        headers={"User-Agent": "SportsMatrixV2/0.26 logo integrity audit"},
        timeout=(5, 25))
    response.raise_for_status()
    teams = teams_from_catalog(response.json())
    if not teams:
        raise ValueError("No team records in " + league + " ESPN catalog")
    return teams


def check_team(league, team):
    ident = str(team.get("id") or "")
    abbreviation = str(team.get("abbreviation") or "")
    name = str(team.get("displayName") or team.get("name") or ident)
    issue = identity_issue(team, league)
    sources = logo_urls(team, league)
    image = load(team, league, "game")
    if issue:
        state, reason = "identity_mismatch", issue
    elif image is None:
        state = "missing"
        reason = "No valid image returned from provider or allowed fallback"
    else:
        state, reason = "ok", ""
    return {"league": league, "id": ident, "abbreviation": abbreviation,
            "name": name, "state": state, "reason": reason,
            "source_candidates": sources,
            "slot_size": list(image.size) if image else None}


def contact_sheet(league, rows, teams):
    """Render human-reviewable artwork + identity labels, not fake logos."""
    by_id = {str(t["id"]): t for t in teams}
    cols, cw, ch = 7, 150, 92
    image = Image.new("RGB", (cols * cw, ((len(rows) + cols - 1) // cols) * ch),
                      "#17202a")
    draw = ImageDraw.Draw(image)
    for index, record in enumerate(rows):
        x, y = (index % cols) * cw, (index // cols) * ch
        team = by_id.get(record["id"])
        logo = load(team, league, "game") if team and record["state"] == "ok" else None
        if logo:
            icon = logo.copy()
            icon.thumbnail((72, 49), Image.Resampling.LANCZOS)
            image.paste(icon, (x + (cw - icon.width) // 2, y + 3), icon)
        else:
            draw.rectangle((x + 43, y + 7, x + 107, y + 48),
                           outline="#c34c4c", width=2)
            draw.text((x + 51, y + 20), "MISSING", fill="#ffb7b7")
        label = record["name"][:23]
        draw.text((x + 4, y + 56), label, fill="#ffffff")
        draw.text((x + 4, y + 73),
                  f"{record['abbreviation']}  #{record['id']}",
                  fill="#c1d0df")
    path = OUT / (league + "_contact_sheet.png")
    image.save(path)
    return str(path)


def audit(leagues, workers=12, make_sheets=True):
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    errors = {}
    summaries = {}
    for league in leagues:
        print("Auditing", league, flush=True)
        try:
            teams = fetch_catalog(league)
        except (requests.RequestException, ValueError, KeyError) as exc:
            errors[league] = str(exc)
            print("CATALOG ERROR", league, str(exc), flush=True)
            continue
        rows = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(check_team, league, t) for t in teams]
            for future in as_completed(futures):
                try:
                    rows.append(future.result())
                except Exception as exc:
                    errors[league] = "Unexpected audit failure: " + str(exc)
        rows.sort(key=lambda r: (r["name"], r["id"]))
        results.extend(rows)
        counts = Counter(row["state"] for row in rows)
        summaries[league] = {"teams": len(teams), **dict(counts)}
        print(league, summaries[league], flush=True)
        for row in rows:
            if row["state"] != "ok" or (league == "cfb" and row["abbreviation"] == "TTU"):
                print("  ", row["state"], row["id"], row["name"], row["reason"], flush=True)
        if make_sheets and rows:
            contact_sheet(league, rows, teams)
    report = {"created_at": time.time(), "leagues": leagues,
              "summaries": summaries, "catalog_errors": errors,
              "teams": results,
              "coverage": "ESPN teams catalogs (not a human certification of trademark correctness)"}
    (OUT / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--league", choices=sorted(LEAGUES))
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--no-sheets", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    if not args.all and not args.league:
        parser.error("Specify --all or --league")
    leagues = sorted(LEAGUES) if args.all else [args.league]
    report = audit(leagues, workers=max(1, min(args.workers, 20)),
                   make_sheets=not args.no_sheets)
    failures = (len(report["catalog_errors"]) +
                sum(row["state"] != "ok" for row in report["teams"]))
    print("LOGO AUDIT:", len(report["teams"]), "teams,", failures,
          "issues; report:", OUT / "report.json", flush=True)
    ttu = next((row for row in report["teams"]
                if row["league"] == "cfb" and row["id"] == "2641"
                and row["abbreviation"] == "TTU"), None)
    if args.all or args.league == "cfb":
        if not ttu or ttu["state"] != "ok":
            print("CRITICAL: Texas Tech (TTU / ESPN 2641) logo failed validation")
            raise SystemExit(1)
        print("TTU VERIFIED: Texas Tech Red Raiders / ESPN ID 2641", flush=True)
    if args.strict and failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
