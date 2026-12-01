import math
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd

from tests.helpers import daily_frame, fresh_db, quote, raw_chain
from clients.custom_client_exception import CustomClientException
from data import dao
from service import market_data_service as mds


class TestQuotesFailoverAndCache(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_ttl_cache_avoids_duplicate_upstream_calls(self):
        free = MagicMock()
        free.get_quotes.return_value = {"NIFTY": quote()}
        with patch.object(mds, "free_client", return_value=free):
            mds.get_quotes(["NIFTY"])
            mds.get_quotes(["NIFTY"])
            mds.get_quotes(["NIFTY"])
        self.assertEqual(free.get_quotes.call_count, 1)

    def test_all_sources_down_serves_last_snapshot(self):
        dao.add_snapshot("NIFTY", "quote", "free", quote(ltp=24999.0), False, "test")
        free = MagicMock()
        free.get_quotes.side_effect = CustomClientException(502, "NSE down", "NSE")
        with patch.object(mds, "free_client", return_value=free):
            res = mds.get_quotes(["NIFTY"], force=True)
        self.assertTrue(res["is_cached"])
        self.assertEqual(res["provider"], "cache")
        self.assertEqual(res["quotes"]["NIFTY"]["ltp"], 24999.0)

    def test_no_snapshot_and_no_source_raises(self):
        free = MagicMock()
        free.get_quotes.side_effect = CustomClientException(502, "down", "NSE")
        with patch.object(mds, "free_client", return_value=free):
            with self.assertRaises(CustomClientException):
                mds.get_quotes(["NIFTY"], force=True)

    def test_session_date_parsing(self):
        self.assertEqual(mds.quote_session_date({"timestamp": "01-Dec-2026 15:30"}), "2026-12-01")
        self.assertEqual(mds.quote_session_date({"timestamp": "01 Dec 26 | 16:00"}), "2026-12-01")
        self.assertEqual(mds.quote_session_date({"timestamp": 1796119275}), "2026-12-01")


class TestDailyReconciliation(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self.daily = daily_frame(50, end=date(2026, 11, 30))

    def test_missing_session_bar_is_appended(self):
        q = {"open": 26032.95, "high": 26077.15, "low": 25864.35, "ltp": 25893.25, "session_date": "2026-12-01"}
        out = mds.reconcile_daily(self.daily, q)
        self.assertEqual(out["date"].iloc[-1], date(2026, 12, 1))
        self.assertEqual(len(out), len(self.daily) + 1)
        self.assertAlmostEqual(out["close"].iloc[-1], 25893.25)

    def test_same_session_bar_is_replaced(self):
        q = {"open": 1.0, "high": 3.0, "low": 0.5, "ltp": 2.0, "session_date": "2026-11-30"}
        out = mds.reconcile_daily(self.daily, q)
        self.assertEqual(len(out), len(self.daily))
        self.assertAlmostEqual(out["close"].iloc[-1], 2.0)

    def test_stale_quote_is_ignored(self):
        q = {"open": 1.0, "high": 3.0, "low": 0.5, "ltp": 2.0, "session_date": "2026-11-02"}
        out = mds.reconcile_daily(self.daily, q)
        pd.testing.assert_frame_equal(out, self.daily)


class TestChainEnrichment(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_enrich_chain_metrics(self):
        raw = raw_chain(spot=25000.0)
        ch = mds.enrich_chain(raw, "NIFTY", dividend_yield=0.012)
        self.assertTrue(ch["available"])
        self.assertEqual(ch["atm_strike"], 25000.0)
        tot_ce = sum(r["ce"]["oi"] for r in raw["strikes"])
        tot_pe = sum(r["pe"]["oi"] for r in raw["strikes"])
        self.assertAlmostEqual(ch["pcr"], tot_pe / tot_ce)
        self.assertIsNotNone(ch["max_pain"])
        self.assertAlmostEqual(ch["atm_iv"], 15.0)
        self.assertTrue(math.isfinite(ch["forward"]))
        self.assertIn("walls", ch)

    def test_dhan_oi_in_shares_is_converted_to_contracts(self):
        raw = raw_chain(spot=25000.0)
        raw["oi_unit"] = "shares"
        first_oi = raw["strikes"][0]["ce"]["oi"]
        ch = mds.enrich_chain(raw, "NIFTY")
        self.assertAlmostEqual(ch["strikes"][0]["ce"]["oi"], first_oi / 65)

    def test_unavailable_chain_has_neutral_defaults(self):
        ch = mds.enrich_chain({"strikes": [], "source": "x"}, "NIFTY", spot_hint=25000)
        self.assertFalse(ch["available"])
        self.assertEqual(ch["pcr"], 1.0)

    def test_contract_quote_lookup(self):
        with patch.object(mds, "get_option_chain", return_value=mds.enrich_chain(raw_chain(spot=25000.0), "NIFTY")):
            q = mds.get_contract_quote("NIFTY", "2026-12-08", 25000.0, "CE")
            self.assertTrue(q["available"])
            self.assertGreater(q["ask"], q["bid"])
            self.assertFalse(mds.get_contract_quote("NIFTY", "2026-12-08", 99999.0, "CE")["available"])
            fut = mds.get_contract_quote("NIFTY", "2026-12-08", None, None, "FUTIDX")
            self.assertTrue(fut["synthetic"])


if __name__ == "__main__":
    unittest.main()
