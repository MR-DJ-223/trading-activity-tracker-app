#!/usr/bin/env python3
"""OPTIONAL live smoke test against the real public data sources (needs internet; not part of unit tests).

    python scripts/smoke_live.py

Prints which sources answer, their latency and a few sanity numbers - useful on a new laptop/network
(corporate proxies sometimes block NSE/BSE/Yahoo)."""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from clients.bse_client import BseClient  # noqa: E402
from clients.custom_client_exception import CustomClientException  # noqa: E402
from clients.global_sentiment_client import GlobalSentimentClient  # noqa: E402
from clients.nse_client import NseClient, parse_all_indices  # noqa: E402
from clients.yahoo_client import YahooClient  # noqa: E402


def check(name, fn):
    start = time.perf_counter()
    try:
        detail = fn()
        print("  OK   %-28s %5d ms  %s" % (name, (time.perf_counter() - start) * 1000, detail))
        return True
    except (CustomClientException, Exception) as exc:  # report everything, never crash
        print("  FAIL %-28s %5d ms  %s" % (name, (time.perf_counter() - start) * 1000, str(exc)[:120]))
        return False


def main() -> int:
    nse, bse, yahoo = NseClient(), BseClient(), YahooClient()
    gs = GlobalSentimentClient(nse=nse, yahoo=yahoo)
    print("QuantPulse live source check")
    results = [
        check("NSE allIndices", lambda: "NIFTY 50 = %s" % parse_all_indices(nse.all_indices())["NIFTY 50"]["ltp"]),
        check("NSE GIFT Nifty", lambda: "GIFT = %s" % gs.get_gift_nifty().get("last")),
        check("NSE option chain", lambda: "%d expiries" % len(nse.option_chain_expiries("NIFTY"))),
        check("NSE FII/DII", lambda: str(gs.get_fii_dii().get("date"))),
        check("NSE participant OI", lambda: gs.get_participant_oi()["date"]),
        check("BSE SENSEX", lambda: "SENSEX = %s" % bse.sensex_quote()["ltp"]),
        check("Yahoo 5m candles", lambda: "%d bars" % len(yahoo.chart("^NSEI", "5m", "5d")[0])),
        check("Yahoo global (S&P 500)", lambda: "%d bars" % len(yahoo.chart("^GSPC", "1d", "1mo")[0])),
    ]
    ok = sum(results)
    print("%d/%d sources reachable" % (ok, len(results)))
    return 0 if ok >= 5 else 1


if __name__ == "__main__":
    sys.exit(main())
