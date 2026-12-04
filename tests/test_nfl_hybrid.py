"""NFL hybrid: multi-matchup pregame slates, live-only full-screen focus."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from sportsmatrix.selection import nfl_hybrid_pages
from render.nfl_slate import render_slate

PT = ZoneInfo("America/Los_Angeles")


def game(ident, day, hour, minute=0, state="pre", month=11):
    return {"id": ident,
            "date": datetime(2026, month, day, hour, minute,
                             tzinfo=PT).isoformat(),
            "status": {"type": {"state": state}},
            "competitions": [{"competitors": [
                {"homeAway": "away", "team": {"id": ident+"a",
                    "abbreviation": "BUF", "color": "00338D"}},
                {"homeAway": "home", "team": {"id": ident+"h",
                    "abbreviation": "MIA", "color": "008E97"}},
            ]}]}


class NFLHybridTests(unittest.TestCase):
    def test_sunday_morning_and_afternoon_stacked_with_primetime_feature(self):
        games = ([game("morning"+str(i), 29, 10, 0) for i in range(7)] +
                 [game("afternoon"+str(i), 29, 13, 5) for i in range(4)] +
                 [game("snf", 29, 17, 20), game("mnf", 30, 17, 15)])
        pages = nfl_hybrid_pages(games,
                                 datetime(2026, 11, 28, 12, tzinfo=PT))
        self.assertEqual([p["kind"] for p in pages],
                         ["slate", "slate", "slate",
                          "slate", "slate", "game", "game"])
        self.assertEqual([p["page"] for p in pages[:5]], [0, 1, 2, 0, 1])
        self.assertEqual([len(p["events"]) for p in pages[:5]],
                         [7, 7, 7, 4, 4])
        self.assertEqual([p["events"][0]["id"] for p in pages[-2:]],
                         ["snf", "mnf"])

    def test_normal_thursday_is_standalone_feature(self):
        pages = nfl_hybrid_pages(
            [game("tnf", 26, 17, 20)],
            datetime(2026, 11, 25, 12, tzinfo=PT))
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["kind"], "game")

    def test_thanksgiving_three_separate_kickoffs_one_slate(self):
        games = [game("early", 26, 9, 30),
                 game("middle", 26, 13, 30),
                 game("late", 26, 17, 20),
                 game("sunday", 29, 10)]
        pages = nfl_hybrid_pages(
            games, datetime(2026, 11, 25, 12, tzinfo=PT))
        self.assertEqual([p["kind"] for p in pages], ["slate", "game"])
        self.assertEqual([e["id"] for e in pages[0]["events"]],
                         ["early", "middle", "late"])
        with tempfile.TemporaryDirectory() as temp, patch(
                "render.nfl_slate.team_logo", return_value=None):
            frame = render_slate(pages[0]["events"],
                                 output=Path(temp) / "thanksgiving.png")
            self.assertEqual(frame.size, (128, 64))

    def test_live_thanksgiving_game_owns_screen(self):
        games = [game("early", 26, 9, 30, state="post"),
                 game("middle", 26, 13, 30, state="in"),
                 game("late", 26, 17, 20)]
        pages = nfl_hybrid_pages(
            games, datetime(2026, 11, 26, 14, tzinfo=PT))
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["kind"], "game")
        self.assertEqual(pages[0]["events"][0]["id"], "middle")

    def test_multiple_live_games_rotate_individually_not_stacked(self):
        games = [game("one", 29, 10, state="in"),
                 game("two", 29, 10, state="in"),
                 game("three", 29, 10, state="post"),
                 game("four", 29, 10),
                 game("snf", 29, 17, 20)]
        pages = nfl_hybrid_pages(
            games, datetime(2026, 11, 29, 11, tzinfo=PT))
        self.assertEqual([p["kind"] for p in pages], ["game", "game"])
        self.assertEqual([p["events"][0]["id"] for p in pages],
                         ["one", "two"])

    def test_after_live_ends_return_to_upcoming_slate(self):
        games = [game("tnf", 26, 17, 20, state="post"),
                 game("early1", 29, 10), game("early2", 29, 10),
                 game("snf", 29, 17, 20)]
        pages = nfl_hybrid_pages(
            games, datetime(2026, 11, 27, 10, tzinfo=PT))
        self.assertEqual([p["kind"] for p in pages], ["slate", "game"])
        self.assertEqual([e["id"] for e in pages[0]["events"]],
                         ["early1", "early2"])

    def test_after_all_games_show_todays_finals(self):
        games = [game("one", 29, 10, state="post"),
                 game("two", 29, 13, state="post")]
        pages = nfl_hybrid_pages(
            games, datetime(2026, 11, 29, 20, tzinfo=PT))
        self.assertEqual([p["kind"] for p in pages], ["game", "game"])

    def test_no_old_completed_games_in_upcoming_slate(self):
        games = [game("thursday", 26, 17, state="post"),
                 game("sunday1", 29, 10), game("sunday2", 29, 10)]
        pages = nfl_hybrid_pages(
            games, datetime(2026, 11, 28, 10, tzinfo=PT))
        self.assertEqual([p["kind"] for p in pages], ["slate"])
        self.assertEqual(len(pages[0]["events"]), 2)


if __name__ == "__main__":
    unittest.main()
