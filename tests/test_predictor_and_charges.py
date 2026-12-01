"""Mandatory checks from the service spec: 4 steps + 7 algos on synthetic and zero-volume data,
Dhan -> Free failover, and the exact Indian F&O charges benchmark."""
import math
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from tests.helpers import daily_frame, fresh_db, intraday_frame, quote, raw_chain
from clients.custom_client_exception import CustomClientException
from common import constants
from service import algo_predictor_service, analysis_4step_service, config_service, market_data_service
from service.paper_trading_service import calculate_charges
from service.quant import levels as lv
from service.quant.core import WARMUP_RATIONALE, normalize_ohlcv

DEFAULTS = {k: spec["default"] for k, spec in constants.SETTINGS_SCHEMA.items()}
RATES = {"brokerage_per_order": 20.0, "stt_options_sell": 0.0015, "stt_futures_sell": 0.0005, "exch_nse_options": 0.0003503,
         "exch_bse_options": 0.000325, "exch_nse_futures": 0.0000173, "exch_bse_futures": 0.0, "stamp_options_buy": 0.00003,
         "stamp_futures_buy": 0.00002, "sebi_per_crore": 10.0, "gst": 0.18}


def _all_finite(obj, path="root"):
    """Recursively assert no NaN / inf floats anywhere in a payload."""
    if isinstance(obj, float):
        assert math.isfinite(obj), "non-finite value at %s" % path
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _all_finite(v, "%s.%s" % (path, k))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _all_finite(v, "%s[%d]" % (path, i))


class TestAlgosAndFourStep(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def _run_all(self, volume: bool):
        intra = normalize_ohlcv(intraday_frame(sessions=5, volume=volume, seed=3))
        intra_long = normalize_ohlcv(intraday_frame(sessions=40, volume=volume, seed=4))
        daily = daily_frame(600)
        res = algo_predictor_service.run(intra, intra_long, daily, None, DEFAULTS)
        self.assertEqual(len(res["items"]), 7)
        for item in res["items"]:
            self.assertIn(item["signal"], (-1, 0, 1))
            self.assertNotIn("nan", item["metric_value"].lower())
            for k in ("id", "name", "signal", "weight", "metric_value", "rationale"):
                self.assertIn(k, item)
        cons = res["consensus"]
        self.assertIn(cons["verdict"], algo_predictor_service.VERDICTS)
        self.assertTrue(0.0 <= cons["confidence"] <= 100.0)
        _all_finite({k: v for k, v in res.items() if k != "next_session"})
        last = daily.iloc[-1]
        pivots = lv.all_pivots(last["open"], last["high"], last["low"], last["close"])
        prev = {"open": last["open"], "high": last["high"], "low": last["low"], "close": last["close"]}
        ltp = float(intra["close"].iloc[-1])
        for chain in ({"available": False}, market_data_service.enrich_chain(raw_chain(spot=ltp), "NIFTY")):
            four = analysis_4step_service.run("NIFTY", ltp, prev, pivots, chain, intra, daily, 14.5, 65, 0.06)
            self.assertEqual([s["step"] for s in four["steps"]], [1, 2, 3, 4])
            self.assertIn(four["steps"][0]["verdict"], ("BULLISH", "BEARISH", "NEUTRAL"))
            self.assertIn(four["steps"][1]["verdict"], ("BULLISH", "BEARISH", "NEUTRAL"))
            if not chain["available"]:
                self.assertTrue(four["steps"][1]["proxy"])
                self.assertIn("price proxy", four["steps"][1]["rationale"].lower())
            plan = four["steps"][3]["metrics"]
            self.assertEqual(plan["atm_strike"] % 50, 0)
            self.assertLess(plan["intraday"]["stop"], plan["intraday"]["target"]) if four["score"] >= 0 else \
                self.assertGreater(plan["intraday"]["stop"], plan["intraday"]["target"])
            _all_finite(four)
        return res

    def test_synthetic_with_volume(self):
        res = self._run_all(volume=True)
        self.assertTrue(res["calibration"]["available"])

    def test_zero_volume_index_data(self):
        intra = normalize_ohlcv(intraday_frame(sessions=5, volume=False, seed=3))
        self.assertEqual(float(intra["volume"].sum()), 0.0)
        res = self._run_all(volume=False)
        vwap_item = [i for i in res["items"] if i["id"] == 2][0]
        self.assertIn("TWAP", vwap_item["metric_value"])

    def test_warmup_guard_under_35_candles(self):
        intra = normalize_ohlcv(intraday_frame(sessions=1, bars=20, seed=5))
        res = algo_predictor_service.run(intra, None, None, None, DEFAULTS)
        self.assertTrue(all(i["signal"] == 0 for i in res["items"]))
        self.assertTrue(all(i["rationale"] == WARMUP_RATIONALE for i in res["items"]))
        self.assertEqual(res["consensus"]["verdict"], "SIDEWAYS / NO TRADE")

    def test_verdict_mapping_matches_spec(self):
        self.assertEqual(algo_predictor_service.verdict_for(5), "STRONG BUY (CE)")
        self.assertEqual(algo_predictor_service.verdict_for(3), "BUY (CE)")
        self.assertEqual(algo_predictor_service.verdict_for(2), "BUY (CE)")
        self.assertEqual(algo_predictor_service.verdict_for(1), "SIDEWAYS / NO TRADE")
        self.assertEqual(algo_predictor_service.verdict_for(-1), "SIDEWAYS / NO TRADE")
        self.assertEqual(algo_predictor_service.verdict_for(-2), "SELL (PE)")
        self.assertEqual(algo_predictor_service.verdict_for(-4), "SELL (PE)")
        self.assertEqual(algo_predictor_service.verdict_for(-5), "STRONG SELL (PE)")

    def test_consensus_weighting(self):
        items = [{"enabled": True, "weight": 1.0, "signal": 1} for _ in range(5)] + \
                [{"enabled": True, "weight": 1.0, "signal": 0}, {"enabled": False, "weight": 1.0, "signal": -1}]
        c = algo_predictor_service.consensus(items)
        self.assertAlmostEqual(c["raw_score"], 5.0)
        self.assertAlmostEqual(c["max_score"], 6.0)
        self.assertAlmostEqual(c["confidence"], 5 / 6 * 100)


class TestFailover(unittest.TestCase):
    def setUp(self):
        fresh_db()
        config_service.set_provider("dhan", "test")

    def test_dhan_error_falls_back_to_free(self):
        dhan = MagicMock()
        dhan.configured.return_value = True
        dhan.get_quotes.side_effect = CustomClientException(503, "Dhan down", "Dhan")
        free = MagicMock()
        free.get_quotes.return_value = {"NIFTY": quote("NIFTY")}
        with patch.object(market_data_service, "dhan_client", return_value=dhan), \
                patch.object(market_data_service, "free_client", return_value=free):
            res = market_data_service.get_quotes(["NIFTY"], force=True)
        self.assertTrue(res["fallback_used"])
        self.assertEqual(res["provider"], "free")
        self.assertIn("Dhan down", res["fallback_reason"])
        self.assertEqual(res["quotes"]["NIFTY"]["ltp"], 25000.0)
        dhan.get_quotes.assert_called_once()

    def test_unconfigured_dhan_uses_free_with_flag(self):
        dhan = MagicMock()
        dhan.configured.return_value = False
        free = MagicMock()
        free.get_quotes.return_value = {"NIFTY": quote("NIFTY")}
        with patch.object(market_data_service, "dhan_client", return_value=dhan), \
                patch.object(market_data_service, "free_client", return_value=free):
            res = market_data_service.get_quotes(["NIFTY"], force=True)
        self.assertTrue(res["fallback_used"])
        self.assertEqual(res["fallback_reason"], "Dhan credentials not configured")
        dhan.get_quotes.assert_not_called()


class TestChargesBenchmark(unittest.TestCase):
    def test_spec_benchmark_exact(self):
        # 15 lots @ 268 + 5 lots @ 230, SENSEX lot 20, exit 300, Rs 20 brokerage, BSE
        ch = calculate_charges([(15 * 20, 268.0), (5 * 20, 230.0)], [(20 * 20, 300.0)], exchange="BSE",
                               segment=constants.SEGMENT_OPTIONS, brokerage_per_order=20.0, orders_count=3, rates=RATES)
        self.assertAlmostEqual(ch["avg_buy"], 258.50, places=2)
        self.assertEqual(ch["gross_pnl"], 16600.00)
        self.assertEqual(ch["total_charges"], 339.74)
        self.assertEqual(ch["net_pnl"], 16260.26)
        self.assertEqual(ch["brokerage"], 60.0)
        self.assertEqual(ch["stt"], 180.0)
        self.assertEqual(ch["stamp_duty"], 3.0)
        self.assertAlmostEqual(ch["exchange_txn"], 72.605, places=3)
        self.assertAlmostEqual(ch["sebi_fee"], 0.2234, places=4)
        self.assertAlmostEqual(ch["gst"], 23.9091, places=4)

    def test_nse_rate_and_futures_segment(self):
        ch = calculate_charges([(65, 100.0)], [(65, 110.0)], exchange="NSE", segment=constants.SEGMENT_OPTIONS, rates=RATES)
        self.assertAlmostEqual(ch["exchange_txn"], (6500 + 7150) * 0.0003503, places=4)
        fut = calculate_charges([(65, 25000.0)], [(65, 25100.0)], exchange="NSE", segment=constants.SEGMENT_FUTURES, rates=RATES)
        self.assertEqual(fut["stt"], float(math.floor(65 * 25100 * 0.0005 + 0.5)))
        self.assertEqual(fut["stamp_duty"], float(math.floor(65 * 25000 * 0.00002 + 0.5)))

    def test_charges_never_nan(self):
        ch = calculate_charges([], [], rates=RATES)
        self.assertEqual(ch["total_charges"], 0.0)
        self.assertTrue(all(not (isinstance(v, float) and np.isnan(v)) for v in ch.values()))


if __name__ == "__main__":
    unittest.main()
