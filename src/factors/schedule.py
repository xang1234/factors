"""When each market trades and when its scheduled job runs. factors-ops's workflows run on these
crons (nightly.yml the US, asia.yml the rest) and its tests check them against this file, which
needs only the standard library so they can read it.

A night is a market's own date. Its job runs at RUNS (UTC, Monday to Friday) on that date, after
each of its SESSIONS (time zone, local close) closed and settled (SETTLE): a replay of the night sees what
that run's fetch kept (an FX bar only once its UTC day was over) and the US cap rows computed by
US runs that started before it (pipeline). HKSG, research and never scheduled, replays as if it
ran with Asia. STATEMENTS is the June day: from it each market's nightly run asks for that June's statements
vintage until Yahoo has answered for every symbol, or, from BOUND, for 95% of them."""

SESSIONS = {
    "US": ("America/New_York", "16:00"),
    "JP": ("Asia/Tokyo", "15:30"),
    "HK": ("Asia/Hong_Kong", "16:10"),
    "SG": ("Asia/Singapore", "17:16"),
    "HKSG": ("Asia/Singapore", "17:16"),  # the later close of the two
    "KR": ("Asia/Seoul", "15:30"),
    "TW": ("Asia/Taipei", "13:30"),
}
RUNS = {"US": "22:30", **{m: "10:30" for m in ("JP", "HK", "SG", "HKSG", "KR", "TW")}}  # UTC, Monday to Friday
WEEKDAYS = (0, 1, 2, 3, 4)
SETTLE = 60  # minutes after its close by which a session's bars are final (yf.settled)
STATEMENTS = (6, 26)  # month, day
BOUND = (7, 15)  # month, day: from the first run on it, a June's vintage completes with what Yahoo answered (yf.fetch_statements)
