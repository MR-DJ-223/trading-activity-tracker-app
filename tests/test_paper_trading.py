import unittest
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError

from tests.helpers import fresh_db
from data import dao
from service import paper_trading_service as pts

OPEN = {"is_open": True, "status": "OPEN"}
CLOSED = {"is_open": False, "status": "CLOSED"}


class PaperBase(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self.quote = {"available": True, "ltp": 100.0, "bid": 99.9, "ask": 100.1, "bid_qty": 650, "ask_qty": 650}
        self.patches = [patch.object(pts.market_data_service, "get_contract_quote", side_effect=lambda *a, **k: dict(self.quote)),
                        patch.object(pts, "_spot_for", return_value=25000.0),
                        patch.object(pts.market_calendar, "session_status", return_value=OPEN)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def order(self, **kw):
        base = {"symbol": "NIFTY", "segment": "OPTIDX", "expiry": "2026-12-08", "strike": 25000, "option_type": "CE",
                "side": "BUY", "order_type": "MARKET", "lots": 1, "price_mode": "live"}
        base.update(kw)
        return pts.place_order("trader", base)


class TestFillsAndAccounting(PaperBase):
    def test_market_buy_fills_at_ask_plus_slippage(self):
        r = self.order()
        # ask 100.10 + 1 tick (0.05) + 2 bps (0.02) = 100.17 -> rounded to the 0.05 tick grid
        self.assertEqual(r["order"]["fill_price"], 100.15)
        self.assertEqual(r["position"]["net_qty"], 65)
        self.assertAlmostEqual(r["account"]["cash"], 500000 - 65 * 100.15 - r["trade"]["charges_total"])

    def test_depth_impact_when_order_exceeds_top_of_book(self):
        self.quote.update(ask_qty=65)
        r = self.order(lots=4)          # 260 > 65 at the top of the book
        self.assertGreater(r["order"]["fill_price"], 100.15)

    def test_multi_leg_average_and_partial_close(self):
        self.order(lots=3)              # 195 @ 100.15
        self.quote.update(ask=90.1, bid=89.9, ltp=90.0)
        r = self.order(lots=1)          # 65 @ 90.15
        self.assertEqual(r["position"]["net_qty"], 260)
        self.assertAlmostEqual(r["position"]["avg_price"], (195 * 100.15 + 65 * 90.15) / 260)
        self.quote.update(bid=120.0, ask=120.2, ltp=120.1)
        avg = r["position"]["avg_price"]
        r2 = self.order(side="SELL", lots=2)
        self.assertEqual(r2["position"]["net_qty"], 130)
        self.assertAlmostEqual(r2["trade"]["realized_gross"], 130 * (r2["order"]["fill_price"] - avg))

    def test_incremental_charges_sum_to_lifecycle_total(self):
        self.order(lots=2)
        self.quote.update(bid=110.0, ask=110.2)
        self.order(lots=1)
        r = self.order(side="SELL", lots=3)
        pos = r["position"]
        trades = dao.list_paper_trades(r["account"]["id"])["items"]
        self.assertAlmostEqual(sum(t["charges_total"] for t in trades), pos["charges_total"], places=6)
        ch = pts.calculate_charges([(pos["buy_qty"], pos["buy_value"] / pos["buy_qty"])], [(pos["sell_qty"], pos["sell_value"] / pos["sell_qty"])],
                                   "NSE", "OPTIDX", orders_count=3)
        self.assertAlmostEqual(pos["charges_total"], ch["total_charges_raw"], places=6)
        self.assertEqual(pos["status"], "CLOSED")
        self.assertAlmostEqual(pos["realized_net"], pos["realized_gross"] - pos["charges_total"])

    def test_short_then_cover(self):
        r = self.order(side="SELL", lots=1)
        self.assertEqual(r["position"]["net_qty"], -65)
        self.quote.update(bid=79.9, ask=80.1, ltp=80.0)
        r2 = self.order(side="BUY", lots=1)
        self.assertEqual(r2["position"]["status"], "CLOSED")
        self.assertGreater(r2["position"]["realized_gross"], 0)

    def test_spec_benchmark_through_the_ledger(self):
        common = {"symbol": "SENSEX", "expiry": "2026-12-03", "strike": 84500, "price_mode": "manual"}
        self.order(lots=15, manual_price=268, **common)
        self.order(lots=5, manual_price=230, **common)
        r = self.order(side="SELL", lots=20, manual_price=300, **common)
        p = r["position"]
        self.assertEqual(round(p["realized_gross"], 2), 16600.00)
        self.assertEqual(round(p["charges_total"], 2), 339.74)
        self.assertEqual(round(p["realized_net"], 2), 16260.26)


class TestOrderTypesAndGuards(PaperBase):
    def test_account_creation_recovers_from_concurrent_creator(self):
        created_account = {"id": 1, "username": "trader"}
        with patch.object(pts.dao, "get_paper_account", side_effect=[None, created_account]):
            with patch.object(pts.dao, "create_paper_account",
                              side_effect=IntegrityError("insert", {}, Exception("duplicate"))):
                self.assertEqual(pts.account("trader"), created_account)

    def test_limit_rests_then_matcher_fills(self):
        r = self.order(order_type="LIMIT", limit_price=95.0)
        self.assertFalse(r["filled"])
        self.assertEqual(r["order"]["status"], "OPEN")
        self.assertEqual(pts.match_pending_orders(), 0)
        self.quote.update(ask=94.9, bid=94.7, ltp=94.8)
        self.assertEqual(pts.match_pending_orders(), 1)
        o = dao.get_paper_order(r["order"]["id"])
        self.assertEqual(o["status"], "FILLED")
        self.assertLessEqual(o["fill_price"], 95.0)

    def test_sl_m_sell_triggers_and_fills(self):
        self.order(lots=1)
        r = self.order(side="SELL", order_type="SL-M", trigger_price=90.0)
        self.assertEqual(r["order"]["status"], "TRIGGER_PENDING")
        self.quote.update(ltp=89.5, bid=89.4, ask=89.6)
        self.assertEqual(pts.match_pending_orders(), 1)
        self.assertEqual(dao.get_paper_order(r["order"]["id"])["status"], "FILLED")

    def test_sl_m_trigger_must_be_on_the_right_side(self):
        with self.assertRaises(ValueError):
            self.order(side="SELL", order_type="SL-M", trigger_price=105.0)

    def test_live_market_order_rejected_when_closed(self):
        with patch.object(pts.market_calendar, "session_status", return_value=CLOSED):
            with self.assertRaises(ValueError) as ctx:
                self.order()
            self.assertIn("Market is closed", str(ctx.exception))
            r = self.order(order_type="LIMIT", limit_price=101.0)   # rests like an AMO, no fill while closed
            self.assertFalse(r["filled"])

    def test_validation(self):
        for bad in ({"lots": 0}, {"strike": 25025}, {"option_type": "XX"}, {"side": "HOLD"}, {"expiry": "soon"},
                    {"price_mode": "manual"}, {"price_mode": "manual", "order_type": "LIMIT", "limit_price": 5, "manual_price": 5}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.order(**bad)

    def test_insufficient_margin_for_short(self):
        pts.reset_account("trader", 10000)
        with self.assertRaises(ValueError) as ctx:
            self.order(side="SELL", lots=1)
        self.assertIn("Insufficient paper funds", str(ctx.exception))

    def test_cancel_modify_and_reset(self):
        r = self.order(order_type="LIMIT", limit_price=90.0)
        self.assertEqual(pts.modify_order("trader", r["order"]["id"], {"limit_price": 91})["limit_price"], 91.0)
        self.assertEqual(pts.cancel_order("trader", r["order"]["id"])["status"], "CANCELLED")
        with self.assertRaises(ValueError):
            pts.cancel_order("trader", r["order"]["id"])
        with self.assertRaises(LookupError):
            pts.cancel_order("someone-else", r["order"]["id"])
        acct = pts.reset_account("trader", 750000)
        self.assertEqual(acct["cash"], 750000)
        self.assertEqual(dao.list_paper_orders(acct["id"])["total"], 0)


class TestPerformance(PaperBase):
    def test_metrics_from_closed_positions(self):
        common = {"price_mode": "manual"}
        self.order(manual_price=100, **common)
        self.order(side="SELL", manual_price=110, **common)             # winner
        self.order(strike=25100, manual_price=100, **common)
        self.order(strike=25100, side="SELL", manual_price=95, **common)  # loser
        perf = pts.performance("trader")
        self.assertEqual(perf["trades"], 2)
        self.assertAlmostEqual(perf["win_rate"], 0.5)
        closed = dao.list_paper_positions(pts.account("trader")["id"], "CLOSED")
        nets = sorted(p["realized_net"] for p in closed)
        self.assertAlmostEqual(perf["profit_factor"], nets[1] / abs(nets[0]))
        self.assertLess(perf["max_drawdown"], 0)
        self.assertEqual(len(perf["equity_curve"]), 2)

    def test_portfolio_marks_at_exit_side(self):
        self.order(lots=1)
        self.quote.update(bid=104.0, ask=104.2, ltp=104.1)
        pf = pts.portfolio("trader")
        pos = pf["positions"][0]
        self.assertEqual(pos["mark_price"], 104.0)
        self.assertGreater(pos["unrealized_gross"], 0)
        self.assertLess(pos["unrealized_net"], pos["unrealized_gross"])

    def test_breakeven(self):
        be = pts.breakeven_exit(266.75, 65, "NSE")
        ch = pts.calculate_charges([(65, 266.75)], [(65, be["breakeven"])], "NSE")
        self.assertAlmostEqual(ch["gross_pnl"] - ch["total_charges"], 0.0, delta=0.75)


if __name__ == "__main__":
    unittest.main()
