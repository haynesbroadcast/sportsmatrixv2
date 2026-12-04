"""NFL live viewing: pin standalone broadcasts; rotate only the active block."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from sportsmatrix.selection import nfl_active_window_pages
from sportsmatrix.worker import VirtualWorker

PT = ZoneInfo("America/Los_Angeles")


def game(name, day, hour, minute=0, state="pre", month=11):
    start = datetime(2026, month, day, hour, minute, tzinfo=PT)
    return {"id": name, "date": start.isoformat(),
            "status": {"type": {"state": state}}}


def names(pages):
    return [page["events"][0]["id"] for page in pages]


class NFLActiveWindowTests(unittest.TestCase):
    def setUp(self):
        self.events = [
            game("tnf", 26, 17, 20),
            game("early-1", 29, 10),
            game("early-2", 29, 10),
            game("early-3", 29, 10, 5),
            game("early-4", 29, 10, 25),
            game("late-1", 29, 13, 5),
            game("late-2", 29, 13, 25),
            game("snf", 29, 17, 20),
            game("mnf", 30, 17, 15),
        ]

    def test_thursday_is_one_stationary_full_screen_game(self):
        pages = nfl_active_window_pages(self.events,
                                        datetime(2026, 11, 26, 19, tzinfo=PT))
        self.assertEqual(names(pages), ["tnf"])
        self.assertEqual(pages[0]["kind"], "game")
        self.assertEqual(pages[0]["page"], 0)

    def test_sunday_morning_four_individual_pages(self):
        expected = ["early-1", "early-2", "early-3", "early-4"]
        for hour, minute in [(9, 30), (10, 15), (12, 55)]:
            with self.subTest(hour=hour, minute=minute):
                pages = nfl_active_window_pages(
                    self.events, datetime(2026, 11, 29, hour, minute, tzinfo=PT))
                self.assertEqual(names(pages), expected)
                self.assertEqual([p["kind"] for p in pages], ["game"] * 4)
                self.assertTrue(all(len(p["events"]) == 1 for p in pages))

    def test_switches_to_afternoon_then_primetime_at_kickoff(self):
        self.assertEqual(names(nfl_active_window_pages(
            self.events, datetime(2026, 11, 29, 13, 4, tzinfo=PT))),
            ["early-1", "early-2", "early-3", "early-4"])
        self.assertEqual(names(nfl_active_window_pages(
            self.events, datetime(2026, 11, 29, 13, 5, tzinfo=PT))),
            ["late-1", "late-2"])
        self.assertEqual(names(nfl_active_window_pages(
            self.events, datetime(2026, 11, 29, 17, 20, tzinfo=PT))),
            ["snf"])
        self.assertEqual(names(nfl_active_window_pages(
            self.events, datetime(2026, 11, 30, 19, tzinfo=PT))),
            ["mnf"])

    def test_friday_does_not_replay_thursday_final(self):
        self.events[0]["status"]["type"]["state"] = "post"
        pages = nfl_active_window_pages(
            self.events, datetime(2026, 11, 27, 12, tzinfo=PT))
        self.assertEqual(names(pages),
                         ["early-1", "early-2", "early-3", "early-4"])

    def test_final_and_live_games_remain_in_same_block(self):
        self.events[1]["status"]["type"]["state"] = "post"
        self.events[2]["status"]["type"]["state"] = "in"
        self.assertEqual(names(nfl_active_window_pages(
            self.events, datetime(2026, 11, 29, 12, 30, tzinfo=PT))),
            ["early-1", "early-2", "early-3", "early-4"])
        # An early game still live must not keep the board in the
        # morning block once the afternoon block actually kicks off.
        self.assertEqual(names(nfl_active_window_pages(
            self.events, datetime(2026, 11, 29, 13, 25, tzinfo=PT))),
            ["late-1", "late-2"])

    def test_single_game_is_still_selected_after_final(self):
        self.events[0]["status"]["type"]["state"] = "post"
        self.assertEqual(names(nfl_active_window_pages(
            self.events, datetime(2026, 11, 26, 21, tzinfo=PT))),
            ["tnf"])

    def test_overnight_live_game_remains_visible(self):
        events = [game("overnight", 26, 23, 30, state="in"),
                  game("sunday", 29, 10)]
        self.assertEqual(names(nfl_active_window_pages(
            events, datetime(2026, 11, 27, 0, 15, tzinfo=PT))),
            ["overnight"])

    def test_45_minute_grouping_is_anchored_to_first_kickoff(self):
        events = [game("a", 29, 10), game("b", 29, 10, 40),
                  game("c", 29, 10, 50)]
        self.assertEqual(names(nfl_active_window_pages(
            events, datetime(2026, 11, 29, 10, 45, tzinfo=PT))),
            ["a", "b"])
        self.assertEqual(names(nfl_active_window_pages(
            events, datetime(2026, 11, 29, 10, 50, tzinfo=PT))),
            ["c"])

    def test_invalid_feed_records_do_not_break_window(self):
        events = [{"id": "bad"}, game("good", 29, 10)]
        self.assertEqual(names(nfl_active_window_pages(
            events, datetime(2026, 11, 29, 9, tzinfo=PT))), ["good"])


class NFLWorkerRotationTests(unittest.TestCase):
    def make_worker(self, directory):
        config = Path(directory) / "settings.json"
        config.write_text(json.dumps({"league": "nfl", "power": "on",
                                      "profile": "enhanced_128x64"}))
        return VirtualWorker(config)

    def test_single_game_never_rotates_even_after_many_intervals(self):
        with tempfile.TemporaryDirectory() as temp:
            worker = self.make_worker(temp)
            one = game("tnf", 26, 17, 20, state="in")
            pages = [{"kind": "game", "events": [one], "page": 0,
                      "key": ("game", "tnf")}]
            with patch.object(worker, "fetch", return_value=[one]), \
                 patch.object(worker, "render", return_value="enhanced_128x64") as render, \
                 patch("sportsmatrix.selection.nfl_active_window_pages",
                       return_value=pages), \
                 patch("sportsmatrix.worker.STATUS", Path(temp) / "state.json"), \
                 patch("sportsmatrix.worker.time.monotonic",
                       side_effect=[100, 200, 500, 1000]):
                for _ in range(4):
                    self.assertEqual(worker.tick()["event_id"], "nfl-window-1-of-1")
                self.assertEqual(worker.page, 0)
                self.assertTrue(all(c.kwargs["carousel"] == (0, 1)
                                    for c in render.call_args_list))
                self.assertEqual(render.call_count, 4)

    def test_multiple_games_rotate_and_reset_on_new_window(self):
        with tempfile.TemporaryDirectory() as temp:
            worker = self.make_worker(temp)
            games = [game(str(i), 29, 10, state="in") for i in range(4)]
            later = game("snf", 29, 17, 20)
            morning = [{"kind": "game", "events": [g], "page": 0,
                        "key": ("game", g["id"])} for g in games]
            evening = [{"kind": "game", "events": [later], "page": 0,
                        "key": ("game", "snf")}]
            with patch.object(worker, "fetch", return_value=games + [later]), \
                 patch.object(worker, "render", return_value="enhanced_128x64") as render, \
                 patch("sportsmatrix.selection.nfl_active_window_pages",
                       side_effect=[morning] * 5 + [evening]), \
                 patch("sportsmatrix.worker.STATUS", Path(temp) / "state.json"), \
                 patch("sportsmatrix.worker.time.monotonic",
                       side_effect=[100, 131, 162, 193, 224, 255]):
                ids = [worker.tick()["event_id"] for _ in range(6)]
                self.assertEqual(ids, [
                    "nfl-window-1-of-4", "nfl-window-2-of-4",
                    "nfl-window-3-of-4", "nfl-window-4-of-4",
                    "nfl-window-1-of-4", "nfl-window-1-of-1"])
                self.assertEqual(render.call_args.kwargs["carousel"], (0, 1))


if __name__ == "__main__":
    unittest.main()
