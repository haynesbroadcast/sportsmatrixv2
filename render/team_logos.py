"""Validated, league-scoped ESPN team logos for every SportsMatrix renderer.

Never synthesize team artwork. Use a provider-supplied URL and, for NCAA
football only, ESPN's documented numeric-ID logo path. Reject corrupt,
blank, and mislabeled assets; render the team abbreviation instead.
"""
import hashlib
import io
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

import requests
from PIL import Image, UnidentifiedImageError

BASE = Path(__file__).resolve().parent.parent
CACHE = BASE / "assets" / "team_logos" / "v026"
LOG = logging.getLogger("sportsmatrix.team_logos")
MAX_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 2048 * 2048
SLOTS = {"slate": (22, 17), "feature": (38, 32),
         "game": (38, 32), "nhl_game": (42, 35),
         "other_game": (37, 29)}
LEAGUES = frozenset(("cfb", "nfl", "nhl", "nba", "wnba",
                     "mlb", "mls", "nwsl", "epl"))
# Confirmed ESPN identity: Texas Tech Red Raiders, not Texas or Texas State.
KNOWN_IDS = {("cfb", "TTU"): "2641"}


def identity_issue(team, league):
    """Return a specific verified identity conflict, not a guessed team match."""
    abbreviation = str(team.get("abbreviation") or "").upper()
    expected = KNOWN_IDS.get((league, abbreviation))
    if expected and str(team.get("id") or "") != expected:
        return f"{league} {abbreviation}: expected ESPN ID {expected}, got {team.get('id')}"
    return None


def logo_urls(team, league):
    """Only ESPN team-provided artwork or a documented NCAA ID fallback."""
    if league not in LEAGUES:
        raise ValueError("Unknown league " + str(league))
    issue = identity_issue(team, league)
    if issue:
        LOG.warning("Rejecting mismatched team identity: %s", issue)
        return []
    urls = []
    if isinstance(team.get("logo"), str):
        urls.append(team["logo"])
    for entry in team.get("logos") or []:
        if isinstance(entry, dict) and isinstance(entry.get("href"), str):
            urls.append(entry["href"])
    ident = str(team.get("id") or "")
    if league == "cfb" and re.fullmatch(r"[0-9]{1,8}", ident):
        urls.append(f"https://a.espncdn.com/i/teamlogos/ncaa/500/{ident}.png")
    valid = []
    for url in urls:
        try:
            # A provider URL for another NCAA team is never a valid
            # replacement for this team, even if the PNG itself opens.
            if league == "cfb":
                match = re.search(r"/i/teamlogos/ncaa/500(?:-dark)?/(\\d+)\\.png", url)
                if match and match.group(1) != ident:
                    LOG.warning("Rejecting wrong-team NCAA logo: %s != %s", match.group(1), ident)
                    continue
            parts = urlsplit(url)
            # Prevent untrusted feed URLs from fetching internal services.
            if (parts.scheme != "https" or parts.hostname not in
                    ("a.espncdn.com", "a1.espncdn.com", "a2.espncdn.com",
                     "a3.espncdn.com", "a4.espncdn.com", "a5.espncdn.com",
                     "a6.espncdn.com", "a7.espncdn.com",
                     "cdn.espn.com", "espncdn.com")):
                continue
            if url not in valid:
                valid.append(url)
        except (ValueError, TypeError):
            continue
    return valid


def decode_logo(raw):
    """Validate image bytes and return tightly trimmed, unwarped RGBA art."""
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Logo is empty or too large")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ("PNG", "WEBP", "JPEG", "GIF"):
                raise ValueError("Unexpected logo image format")
            if image.width < 9 or image.height < 9:
                raise ValueError("Placeholder-size logo")
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("Logo pixel count too large")
            image.load()
            result = image.convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Corrupt logo image") from exc
    alpha = result.getchannel("A")
    bbox = alpha.point(lambda a: 255 if a > 12 else 0).getbbox()
    if not bbox:
        raise ValueError("Logo has no visible artwork")
    result = result.crop(bbox)
    if result.width < 3 or result.height < 3:
        raise ValueError("Logo artwork is effectively blank")
    return result


def fetch_bytes(url):
    response = requests.get(
        url, timeout=(3, 8), allow_redirects=False,
        headers={"User-Agent": "SportsMatrixV2/0.26"})
    response.raise_for_status()
    if response.is_redirect:
        raise ValueError("Logo URL redirects unexpectedly")
    if len(response.content) > MAX_BYTES:
        raise ValueError("Logo exceeds maximum download size")
    return response.content


def load(team, league, slot="game"):
    """Return validated RGBA artwork or None; always keep original proportions."""
    if slot not in SLOTS:
        raise ValueError("Unknown logo slot " + str(slot))
    ident = str(team.get("id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", ident):
        return None
    width, height = SLOTS[slot]
    for url in logo_urls(team, league):
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
        path = CACHE / league / (ident + "-" + digest + ".png")
        try:
            if path.exists():
                try:
                    artwork = decode_logo(path.read_bytes())
                except (OSError, ValueError):
                    path.unlink(missing_ok=True)
                    artwork = None
            else:
                artwork = None
            if artwork is None:
                artwork = decode_logo(fetch_bytes(url))
                path.parent.mkdir(parents=True, exist_ok=True)
                artwork.save(path, format="PNG")
            artwork.thumbnail((width, height), Image.Resampling.LANCZOS)
            return artwork
        except (OSError, ValueError, requests.RequestException) as exc:
            LOG.warning("Logo unavailable: %s/%s (%s): %s",
                        league, ident, url, exc)
    return None
