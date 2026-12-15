"""Regression coverage for shared, league-safe SportsMatrix logo pipeline."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from render import team_logos
from sportsmatrix.logo_audit import PATHS, teams_from_catalog, check_team


def png(size=(100, 100), opaque=False):
    image = Image.new("RGBA", size, "white" if opaque else (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((20, 15, 80, 70), fill="#da291c")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


class LogoSourceTests(unittest.TestCase):
    def test_texas_tech_uses_correct_ncaa_identity_and_fallback(self):
        team = {"id": "2641", "abbreviation": "TTU", "name": "Red Raiders"}
        self.assertEqual(team_logos.logo_urls(team, "cfb"),
                         ["https://a.espncdn.com/i/teamlogos/ncaa/500/2641.png"])

    def test_wrong_team_artwork_url_rejected(self):
        team = {"id": "2641", "abbreviation": "TTU",
                "logo": "https://a.espncdn.com/i/teamlogos/ncaa/500/2640.png"}
        self.assertEqual(team_logos.logo_urls(team, "cfb"),
                         ["https://a.espncdn.com/i/teamlogos/ncaa/500/2641.png"])

    def test_wrong_texas_tech_id_rejected(self):
        team = {"id": "251", "abbreviation": "TTU",
                "logo": "https://a.espncdn.com/i/teamlogos/ncaa/500/251.png"}
        self.assertIsNotNone(team_logos.identity_issue(team, "cfb"))
        self.assertEqual(team_logos.logo_urls(team, "cfb"), [])

    def test_untrusted_host_and_insecure_urls_rejected(self):
        team = {"id": "7", "abbreviation": "TST", "logos": [
            {"href": "http://a.espncdn.com/logo.png"},
            {"href": "https://evil.example/logo.png"},
            {"href": "https://a.espncdn.com/i/teamlogos/nba/500/7.png"}]}
        self.assertEqual(team_logos.logo_urls(team, "nba"),
                         ["https://a.espncdn.com/i/teamlogos/nba/500/7.png"])

    def test_all_rendered_leagues_have_pipeline(self):
        self.assertEqual(set(PATHS), set(team_logos.LEAGUES))
        for league in team_logos.LEAGUES:
            self.assertIn(league, PATHS)

    def test_opaque_white_artwork_is_preserved_not_artificially_removed(self):
        art = team_logos.decode_logo(png(opaque=True))
        self.assertEqual(art.mode, "RGBA")
        self.assertEqual(art.size, (100, 100))

    def test_reject_empty_and_fake_images(self):
        for raw in (b"", b"<html>404</html>", b"not a PNG"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    team_logos.decode_logo(raw)
        image = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
        out = io.BytesIO()
        image.save(out, "PNG")
        with self.assertRaises(ValueError):
            team_logos.decode_logo(out.getvalue())

    def test_transparency_trim_and_aspect_ratio(self):
        art = team_logos.decode_logo(png())
        self.assertEqual(art.size, (61, 56))
        art.thumbnail(team_logos.SLOTS["slate"], Image.Resampling.LANCZOS)
        self.assertLessEqual(art.width, 22)
        self.assertLessEqual(art.height, 17)
        self.assertAlmostEqual(art.width / art.height, 61 / 56, delta=.12)

    def test_cache_by_league_id_and_source_url(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                team_logos, "CACHE", Path(tmp)), patch.object(
                team_logos, "fetch_bytes", return_value=png()) as fetch:
            a = {"id": "2641", "abbreviation": "TTU"}
            b = {"id": "2641", "abbreviation": "TTU",
                 "logo": "https://a.espncdn.com/i/teamlogos/ncaa/500-dark/2641.png"}
            self.assertIsNotNone(team_logos.load(a, "cfb", "slate"))
            self.assertIsNotNone(team_logos.load(a, "cfb", "game"))
            self.assertEqual(fetch.call_count, 1)
            self.assertIsNotNone(team_logos.load(b, "cfb", "game"))
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(len(list(Path(tmp).rglob("*.png"))), 2)

    def test_corrupt_cache_is_replaced(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                team_logos, "CACHE", Path(tmp)), patch.object(
                team_logos, "fetch_bytes", return_value=png()) as fetch:
            team = {"id": "2641", "abbreviation": "TTU"}
            team_logos.load(team, "cfb")
            path = next(Path(tmp).rglob("*.png"))
            path.write_bytes(b"corrupt")
            self.assertIsNotNone(team_logos.load(team, "cfb"))
            self.assertEqual(fetch.call_count, 2)

    def test_all_league_loaders_keep_separate_cache_paths(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                team_logos, "CACHE", Path(tmp)), patch.object(
                team_logos, "fetch_bytes", return_value=png()):
            for league in ("nfl", "nhl", "nba", "wnba", "mls", "nwsl", "epl"):
                team = {"id": "1", "logo": "https://a.espncdn.com/logo.png"}
                self.assertIsNotNone(team_logos.load(team, league))
                self.assertTrue((Path(tmp) / league).is_dir())


class CatalogTests(unittest.TestCase):
    def test_all_teams_are_discovered_and_deduplicated(self):
        data = {"sports": [{"leagues": [{"teams": [
            {"team": {"id": "2641", "abbreviation": "TTU",
                      "displayName": "Texas Tech Red Raiders"}},
            {"team": {"id": "251", "abbreviation": "TEX"}},
            {"team": {"id": "2641", "abbreviation": "TTU"}},
        ]}]}]}
        teams = teams_from_catalog(data)
        self.assertEqual(len(teams), 2)
        self.assertEqual({t["id"] for t in teams}, {"2641", "251"})

    def test_missing_logo_is_explicit_not_invented(self):
        with patch("sportsmatrix.logo_audit.load", return_value=None):
            record = check_team("nba", {"id": "1", "abbreviation": "ABC"})
        self.assertEqual(record["state"], "missing")
        self.assertIsNone(record["slot_size"])


if __name__ == "__main__":
    unittest.main()
