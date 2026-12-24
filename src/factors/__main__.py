"""python -m factors {due|fetch-prices|fetch-shares|build|validate|check} [market]
   python -m factors betas <market> <ticker>... [--vwc] [--bab] [--lag]

due prints run=0 on a scheduled night with no session to keep (a market holiday), so market.yml
skips the night, which changes nothing a night missed would not: Yahoo holds no bar, by the day
tonight settles, of the market's probes (schedule.PROBES) from the weekday before tonight, and
answered each of them, with a bar within STALE weekdays. Else run=1. Tonight is the night of the latest
scheduled run, however late GitHub starts the job (_run). It reads no cache or store.

fetch-shares refreshes share counts over 30 days old (the nightly runs it), and from June's day
(schedule.STATEMENTS) asks for the rest of each open June statements vintage, within a time budget:
this June's, and every earlier one still incomplete. A vintage completes once Yahoo has answered for
every symbol listed on its June 30, or from schedule.BOUND for 95% of them. While one holds a market's
factor rows, or its prices stop gaining sessions, the build leaves held.txt in its store, which the job
reads to fail after it saved the store and published. fetch-prices keeps the sessions the latest
scheduled run settles and judges each board and the FX pairs with the store's log; fetch-shares then
fetches the pair of any statement currency it brought in, so the build converts at it that night. A
run on a weekend is Monday's night. check builds the market empty as of the store's last night from
the cache, the network blocked, and fails on any difference in what stands (pipeline.check).

betas fits each ticker's daily excess returns (Yahoo) on the market's published factors in the
tickers' own currency (USD, or JPY for 7203.T), FF5 and UMD, BAB with --bab, capped weights with
--vwc; --lag adds the next session's factors, for a ticker that trades after the market closes
(betas.regress)."""

import contextlib
import os
import sys
import time

from factors.markets import MARKETS


def main(argv: list[str], now=None) -> None:
    cmd, market = argv[0], MARKETS[argv[1] if len(argv) > 1 else "US"]
    # every "today" (the night, listing copies, quote snapshots, statements markers) is the market's
    # own date, so a US run that ends past midnight UTC is still that New York evening's night
    os.environ["TZ"] = market.session[0]
    time.tzset()
    if cmd == "fetch-prices":
        import pandas as pd
        from factors.sources import yf
        listings = market.universe()
        run = _run(market, now)
        tonight = listings.loc[listings["asof"] == listings.groupby("source")["asof"].transform("max")]  # tonight's copies
        yf.fetch_prices(sorted(listings["symbol"].unique()), through=yf.settled(market.session, run), current=tonight["symbol"], market=market.name,
                        log=yf.behind(market.name), boards=tonight.drop_duplicates("symbol", keep="last").set_index("symbol")["exchange"].to_dict(),
                        weekly=True)
        required, pairs = _pairs(market, listings)
        yf.fetch_prices(sorted(pairs), through=yf.settled(yf.FX_SESSION, run), current=required, market=market.name, log=yf.behind(market.name),
                        boards=dict.fromkeys(pairs, "FX"))
    elif cmd == "fetch-shares":
        import pandas as pd
        from factors.issuers import copy
        from factors.sources import yf
        listings = market.universe()
        clock = now or pd.Timestamp.now()
        night = pd.offsets.BDay().rollforward(clock)  # a weekend run is Monday's night, as its build is
        kinds = yf.outstanding(market.name, night)
        # a June's vintage counts the symbols listed on its June 30, never what the price cache
        # happens to hold; tonight's are asked too, so a ticker moved since keeps its statements
        count = {k: sorted(set(copy(listings, pd.Timestamp(int(k.rsplit("/", 1)[1]), 6, 30))["symbol"])) for k in kinds}
        start = time.monotonic()
        if kinds:
            yf.fetch_statements(sorted(set(copy(listings, night)["symbol"]).union(*count.values())), kinds=kinds, now=clock, budget=yf.BUDGET, count=count)
            # a currency no statement had before: its pair, which tonight's build converts at, now (GPT 6h P0-2, Gemini 6h P0-1)
            required, pairs = _pairs(market, listings)
            if new := sorted(p for p in pairs if not yf.price_rows([p])[p]):
                yf.fetch_prices(new, through=yf.settled(yf.FX_SESSION, _run(market, now)), current=[], market=market.name)
        priced = sorted(s for s, n in yf.price_rows(listings["symbol"].unique()).items() if n)  # share counts only for priced symbols
        yf.fetch_statements(priced, kinds=("shares",), now=clock, budget=max(yf.BUDGET - (time.monotonic() - start), 0))
    elif cmd == "due":
        import numpy as np
        import pandas as pd
        from factors.pipeline import STALE
        from factors.schedule import PROBES
        from factors.sources import yf
        run = _run(market, now)
        night, through, probes = run.tz_convert(market.session[0]).tz_localize(None).normalize(), yf.settled(market.session, run), list(PROBES[market.name])
        got = yf._download(probes, night - pd.Timedelta(days=30))
        lasts = [b["date"].max() for s in probes if not (b := yf._bars(got, s, through)).empty]
        # a probe answered nothing (throttled), a new session, or none for weeks (a quiet feed, which the build fails on): run
        due = len(lasts) < len(probes) or max(lasts) >= night - pd.offsets.BDay() or np.busday_count(max(lasts).date(), night.date()) > STALE
        print(f"{market.name}: Yahoo's newest bar of {', '.join(probes)} by {through:%Y-%m-%d} is "
              f"{f'{max(lasts):%Y-%m-%d}' if len(lasts) == len(probes) else 'missing for one'}: {'a session to keep' if due else 'no session since the weekday before tonight'}")
        print(f"run={int(due)}")  # market.yml's gate, the last line
    elif cmd == "check":
        from factors import pipeline
        with _offline():
            found, warnings = pipeline.check(market, pipeline.ROOT)
        print("\n".join([*(f"warning: {w}" for w in warnings),
                         *(found or [f"{market.name}: the store holds what one built empty from its cache holds, as each value stands"])]))
        if found:
            raise SystemExit(1)
    elif cmd == "build":
        from factors.pipeline import build
        build(market)
    elif cmd == "validate":
        from factors.validate import validate
        validate(market)
    elif cmd == "betas":
        from factors.betas import FF6, fit
        flags = {a for a in argv[2:] if a.startswith("--")}
        if flags - {"--vwc", "--bab", "--lag"} or len(flags) == len(argv[2:]):
            raise SystemExit(__doc__)
        cols = FF6 + ["BAB"] if "--bab" in flags else FF6
        print(f"{'':10}{'n':>5}{'R2':>6}{'alpha%/yr (t)':>15}" + "".join(f"{c:>15}" for c in cols))
        for r in fit(market.name, [a.upper() for a in argv[2:] if a not in flags], cols=cols, weighting="vwc" if "--vwc" in flags else "vw", lag="--lag" in flags):
            if "error" in r:
                print(f"{r['asset']:10}{r['error']}")
                continue
            print(f"{r['asset']:10}{r['n']:5}{r['r2']:6.2f}{r['alpha_ann_pct']:8.1f} ({r['alpha_t']:4.1f})"
                  + "".join(f"{b['beta']:7.2f} ({b['t']:5.1f})" for b in r["betas"].values()))
            print("".join(f"{'':10}{note}\n" for note in r["notes"]), end="")
    else:
        raise SystemExit(__doc__)


@contextlib.contextmanager
def _offline():
    """No network while it runs: a socket, or a Yahoo request (curl's, not Python's sockets), raises."""
    import socket
    from factors.sources import yf

    def blocked(*a, **k):
        raise RuntimeError("factors check never uses the network")

    saved = socket.socket, socket.create_connection, yf._download, yf._get_json
    socket.socket = socket.create_connection = yf._download = yf._get_json = blocked
    try:
        yield
    finally:
        socket.socket, socket.create_connection, yf._download, yf._get_json = saved


def _run(market, now=None):
    """The UTC time whose settled sessions tonight's fetch keeps: the latest scheduled run
    (schedule.RUNS) by now, which a replay of its night sees (pipeline.run_at). GitHub starts a
    scheduled job hours late, at times past the market's midnight (asia.yml's run of 2026-12-23 at
    17:29 UTC), when Yahoo is still filling the session just closed (yf.settled): the job keeps
    what its run on time would, and a run by hand what the last scheduled run kept."""
    import pandas as pd
    from factors.pipeline import run_at
    wall = (pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now).tz_localize(market.session[0]).tz_convert("UTC")).tz_localize(None)
    day = wall.normalize()
    day -= pd.Timedelta(days=int(run_at(market.name, pd.DatetimeIndex([day]))[0] > wall))
    return run_at(market.name, pd.DatetimeIndex([pd.offsets.BDay().rollback(day)]))[0].tz_localize("UTC")


def _pairs(market, listings) -> tuple[set, set]:
    """(the FX pairs the build waits on, which judge the night; every pair it reads: those, the
    pairs of every currency the statements report in, every cached pair and every one the store's
    stamps know, a cold cache refetching them with their nights; GPT 6g P0, Gemini 6g P0-2)."""
    import pandas as pd
    from factors.pipeline import currencies
    from factors.sources import yf
    required = {yf.fx_symbol(c) for c in currencies(market, listings) - {"USD"}}
    stamped = set(pd.read_parquet(yf.stamps(market.name), columns=["symbol"])["symbol"]) if yf.stamps(market.name).exists() else set()
    pairs = required | {yf.fx_symbol(c) for c in (yf.statement_currencies(market.name) if market.convert_statements else set()) - {"USD"}}
    return required, pairs | {p.stem for p in (yf.CACHE / "prices").glob("[!.]*=X.parquet")} | {s for s in stamped if s.endswith("=X")}


if __name__ == "__main__":
    main(sys.argv[1:])
