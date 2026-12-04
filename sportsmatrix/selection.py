"""Reusable favorite-team selection and duration policy."""
from datetime import datetime, timezone

def is_favorite(event, favorite):
    if not favorite: return False
    aliases = {"SJ": {"SJ", "SJS"}, "SJS": {"SJ", "SJS"}}
    wanted = aliases.get(favorite.upper(), {favorite.upper()})
    return any(str(c.get("team",{}).get("abbreviation", "")).upper() in wanted
               for competition in event.get("competitions", [])
               for c in competition.get("competitors", []))

def choose(events, prefs):
    mode = prefs.get("mode", "all")
    favorite = prefs.get("favorite_team", "")
    if mode != "only" or not favorite:
        return list(events)
    matches = [e for e in events if is_favorite(e, favorite)]
    live = [e for e in matches if e.get("status",{}).get("type",{}).get("state") == "in"]
    future = [e for e in matches if e.get("status",{}).get("type",{}).get("state") == "pre"]
    finals = [e for e in matches if e.get("status",{}).get("type",{}).get("state") == "post"]
    future.sort(key=lambda e: e.get("date", ""))
    finals.sort(key=lambda e: e.get("date", ""), reverse=True)
    return live or future[:1] or finals[:1]

def duration(event, prefs):
    if prefs.get("mode") == "prefer" and is_favorite(event, prefs.get("favorite_team", "")):
        return prefs.get("favorite_seconds", 90)
    return prefs.get("other_seconds", 30)


def nfl_broadcast_window(events, now=None):
    """Only rotate the current NFL broadcast block, not the whole week.

    Live games win. Between windows, show the next kickoff group. After
    the day's last game, retain today's finals instead of next Sunday.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local_day = now.astimezone(ZoneInfo("America/Los_Angeles")).date()

    def start(event):
        try:
            return datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
        except (KeyError, ValueError, TypeError):
            return None

    def state(event):
        return event.get("status", {}).get("type", {}).get("state")

    live = [e for e in events if state(e) == "in"]
    if live:
        return live

    upcoming = sorted(
        (e for e in events if state(e) == "pre" and start(e) and start(e) >= now),
        key=lambda e: start(e),
    )
    finals = [e for e in events if state(e) == "post" and start(e)
              and start(e).astimezone(ZoneInfo("America/Los_Angeles")).date() == local_day]
    # After the last Sunday window, prefer today's results to next week's games.
    if finals and (not upcoming or
                   start(upcoming[0]).astimezone(ZoneInfo("America/Los_Angeles")).date() > local_day):
        return finals
    if upcoming:
        first = start(upcoming[0])
        # Games with kickoffs within 45 minutes belong to the same block.
        return [e for e in upcoming if start(e) <= first + timedelta(minutes=45)]

    finals = [e for e in events if state(e) == "post" and start(e)
              and start(e).astimezone(ZoneInfo("America/Los_Angeles")).date() == local_day]
    return finals or list(events)



def nfl_active_window_pages(events, now=None):
    """One full-screen game per page, from the current NFL kickoff window.

    A window groups kickoffs within 45 minutes on the same Pacific date.
    Before the first kickoff, show the next window; once it begins, keep
    showing that window (including its final scores) until a later one
    actually kicks off. An overnight live game survives the date change.
    Never cycle through unrelated Thursday/Sunday/Monday windows.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    pacific = ZoneInfo("America/Los_Angeles")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local_now = now.astimezone(pacific)
    today = local_now.date()

    ordered = []
    for event in events:
        try:
            start = datetime.fromisoformat(event["date"].replace("Z", "+00:00")).astimezone(pacific)
            state = event["status"]["type"]["state"]
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if state not in ("pre", "in", "post"):
            continue
        # Keep today's games and upcoming fixtures. The only prior-day
        # exception is a game still live across local midnight.
        overnight = state == "in" and timedelta(0) <= local_now - start < timedelta(hours=16)
        if start.date() >= today or overnight:
            ordered.append((start, event))
    ordered.sort(key=lambda item: (item[0], str(item[1].get("id", ""))))
    if not ordered:
        return []

    groups = []
    for start, event in ordered:
        if (not groups or start.date() != groups[-1][0].date()
                or start - groups[-1][0] > timedelta(minutes=45)):
            groups.append((start, [event]))
        else:
            groups[-1][1].append(event)

    # Kickoff determines the active broadcast block, not the feed's
    # potentially delayed live/final status. This also allows a later
    # Sunday block to take over while an early game runs into overtime.
    started_today = [group for group in groups
                     if group[0].date() == today and group[0] <= local_now]
    if started_today:
        active = started_today[-1]
    else:
        overnight_live = [group for group in groups
                          if group[0].date() < today and any(
                              e["status"]["type"]["state"] == "in"
                              for e in group[1])]
        if overnight_live:
            active = overnight_live[-1]
        else:
            upcoming = [group for group in groups if group[0] > local_now]
            if not upcoming:
                return []
            active = upcoming[0]

    return [{"kind": "game", "events": [event], "page": 0,
             "key": ("game", str(event.get("id")))}
            for event in active[1]]



def nfl_hybrid_pages(events, now=None):
    """Pregame multi-matchup slates; only live games get full-screen focus.

    When no game is live, preview the remaining Thursday–Monday schedule
    in 3-up kickoff-window slates, with genuinely standalone broadcasts
    as full-screen features. Multi-game Thursdays (e.g. Thanksgiving)
    are a single slate even if kickoff times are hours apart.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    pacific = ZoneInfo("America/Los_Angeles")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local_now = now.astimezone(pacific)
    today = local_now.date()
    end_day = today + timedelta(days=(7 - today.weekday()) % 7)

    def kickoff(event):
        try:
            return datetime.fromisoformat(
                event["date"].replace("Z", "+00:00")).astimezone(pacific)
        except (KeyError, ValueError, TypeError, AttributeError):
            return None

    def state(event):
        return event.get("status", {}).get("type", {}).get("state")

    # Never rotate through a pregame slate while a game is actually live.
    # Multiple simultaneous live games get one score-first page each.
    live = [(kickoff(e), e) for e in events if state(e) == "in"]
    live = [(t, e) for t, e in live
            if t and timedelta(0) <= local_now - t < timedelta(hours=16)]
    live.sort(key=lambda pair: (pair[0], str(pair[1].get("id", ""))))
    if live:
        return [{"kind": "game", "events": [e], "page": 0,
                 "key": ("game", str(e.get("id")))} for _, e in live]

    future = [(kickoff(e), e) for e in events if state(e) == "pre"]
    future = [(t, e) for t, e in future
              if t and today <= t.date() <= end_day]
    future.sort(key=lambda pair: (pair[0], str(pair[1].get("id", ""))))
    if future:
        groups = []
        for start, event in future:
            # Thursday's multi-game holiday schedule gets consolidated
            # after grouping. Sunday 10AM and 1PM remain separate blocks.
            if (not groups or start.date() != groups[-1][0].date()
                    or start - groups[-1][0] > timedelta(minutes=45)):
                groups.append((start, [event]))
            else:
                groups[-1][1].append(event)

        # A Thursday with multiple games is not automatically TNF:
        # Thanksgiving's early, afternoon, and evening games belong on
        # one multi-matchup pregame slate.
        thursday_dates = {
            start.date() for start, _ in future if start.weekday() == 3
        }
        for day in thursday_dates:
            thursday = [e for start, e in future if start.date() == day]
            if len(thursday) < 2:
                continue
            groups = [(t, g) for t, g in groups if t.date() != day]
            first = min(t for t, _ in future if t.date() == day)
            groups.append((first, thursday))
        groups.sort(key=lambda pair: pair[0])

        pages = []
        for _, group in groups:
            if len(group) == 1:
                e = group[0]
                pages.append({"kind": "game", "events": [e], "page": 0,
                              "key": ("game", str(e.get("id")))})
            else:
                ids = tuple(str(e.get("id")) for e in group)
                for index in range((len(group) + 2) // 3):
                    pages.append({"kind": "slate", "events": group, "page": index,
                                  "key": ("slate", ids, index)})
        return pages

    # With no live or upcoming games, show today's final scores rather
    # than an unrelated old week. Finals remain full-screen score-first.
    finals = [(kickoff(e), e) for e in events if state(e) == "post"]
    finals = [(t, e) for t, e in finals if t and t.date() == today]
    finals.sort(key=lambda pair: (pair[0], str(pair[1].get("id", ""))))
    return [{"kind": "game", "events": [e], "page": 0,
             "key": ("game", str(e.get("id")))} for _, e in finals]


def nfl_weekend_pages(events, now=None):
    """Chronological NFL carousel from today through the coming Monday (PT).

    Tuesday begins the next NFL viewing week. Past calendar days never appear,
    even when ESPN still reports their games as completed. Games sharing a
    local kickoff window (within 45 minutes) use 3-up pregame slate pages.
    Single games, and any window with live/final games, use full-game pages
    to preserve scores and situation details.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    pacific = ZoneInfo("America/Los_Angeles")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    today = now.astimezone(pacific).date()
    # Monday is weekday 0. On Monday show Monday only; on Tuesday begin
    # the upcoming Thu/Fri/Sun/Mon sequence, including holiday exceptions.
    end_day = today + timedelta(days=(7 - today.weekday()) % 7)

    ordered = []
    for event in events:
        try:
            start = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
            local_start = start.astimezone(pacific)
            state = event["status"]["type"]["state"]
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if today <= local_start.date() <= end_day and state in ("pre", "in", "post"):
            ordered.append((local_start, event))
    ordered.sort(key=lambda pair: (pair[0], str(pair[1].get("id", ""))))

    groups = []
    for start, event in ordered:
        if (not groups or start.date() != groups[-1][0].date()
                or start - groups[-1][0] > timedelta(minutes=45)):
            groups.append((start, [event]))
        else:
            groups[-1][1].append(event)

    pages = []
    for start, group in groups:
        # A live game must never appear as a pregame graphic without its score.
        if len(group) == 1 or any(
                e["status"]["type"]["state"] != "pre" for e in group):
            for event in group:
                pages.append({"kind": "game", "events": [event], "page": 0,
                              "key": ("game", str(event.get("id")))})
        else:
            for index in range((len(group) + 2) // 3):
                # Even a lone overflow matchup keeps the slate visual
                # treatment. Only genuinely standalone windows go full-screen.
                pages.append({"kind": "slate", "events": group, "page": index,
                              "key": ("slate", tuple(str(e.get("id")) for e in group),
                                      index)})
    return pages



def cfb_weekend_pages(events, now=None):
    """Show every eligible CFB game through Monday, not just today's games.

    Reuse the established football viewing-week paging: chronological
    kickoff windows, 3-up pregame slates, and dedicated live/final
    score-first screens. Tuesday starts the next viewing week, which
    also works for midweek bowl season. Ranked/bowl eligibility is
    handled separately by ranked_cfb_games.
    """
    return nfl_weekend_pages(events, now)


def daily_matchup_pages(events, now=None):
    """Non-NFL team sports: focus on the active local day, or next game day.

    Unlike the NFL's Thursday–Monday broadcast week, NBA/NHL/CFB/soccer
    calendars have different rhythms. Show all of today's games (including
    completed games), then fall forward to the next scheduled game day.
    Never mix unrelated calendar days into one slate. Games within 45
    minutes of a window start use 3-up pages while still pregame; live/final
    games keep their dedicated score-first screens.
    """
    from datetime import timezone, timedelta
    from zoneinfo import ZoneInfo

    pacific = ZoneInfo("America/Los_Angeles")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    today = now.astimezone(pacific).date()
    valid = []
    for event in events:
        try:
            start = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
            local = start.astimezone(pacific)
            state = event["status"]["type"]["state"]
            if state not in ("pre", "in", "post"):
                continue
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        valid.append((local, state, event))
    if not valid:
        return []

    # An overnight game is still relevant while live, even if it started
    # before local midnight. Today's games win over a future schedule.
    active = [(t, e) for t, state, e in valid
              if t.date() == today or state == "in"]
    if not active:
        future_days = [t.date() for t, state, _ in valid
                       if state == "pre" and t.date() > today]
        if not future_days:
            return []
        focus = min(future_days)
        active = [(t, e) for t, state, e in valid
                  if t.date() == focus and state == "pre"]

    active.sort(key=lambda pair: (pair[0], str(pair[1].get("id", ""))))
    groups = []
    for start, event in active:
        if (not groups or start.date() != groups[-1][0].date()
                or start - groups[-1][0] > timedelta(minutes=45)):
            groups.append((start, [event]))
        else:
            groups[-1][1].append(event)

    pages = []
    for _, group in groups:
        if len(group) == 1 or any(
                e["status"]["type"]["state"] != "pre" for e in group):
            for event in group:
                pages.append({"kind": "game", "events": [event], "page": 0,
                              "key": ("game", str(event.get("id")))})
        else:
            signature = tuple(str(e.get("id")) for e in group)
            for index in range((len(group) + 2) // 3):
                pages.append({"kind": "slate", "events": group, "page": index,
                              "key": ("slate", signature, index)})
    return pages


def ranked_cfb_games(events):
    """CFB: at least one Top 25 team, plus every postseason bowl game.

    ESPN's FBS season type 3 covers bowl season and the College Football
    Playoff, including its non-bowl first round. There are no rivalry or
    regular-season championship exceptions.
    """
    from render.cfb_v2 import rank

    def qualifies(event):
        season = event.get("season") or {}
        if str(season.get("type", "")) == "3":
            return True
        return any(
            rank(competitor) is not None
            for competition in event.get("competitions", [])
            for competitor in competition.get("competitors", [])
        )

    return [event for event in events if qualifies(event)]
