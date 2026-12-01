"""Parsers and transport behaviour of the external clients, using anonymised real-shaped fixtures."""
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

import tests  # path setup + network guard
from clients import nse_client as nse
from clients.bse_client import BseClient, parse_bse_option_chain
from clients.custom_client_exception import CustomClientException
from clients.dhan_client import DhanClient, _arrays_to_df, _dhan_leg, mask_value
from clients.yahoo_client import YahooClient

assert tests.ROOT

ALL_INDICES = {"timestamp": "01-Dec-2026 15:30", "data": [
    {"index": "NIFTY 50", "last": 25893.25, "variation": -257.3, "percentChange": -0.98, "open": 26032.95, "high": 26077.15,
     "low": 25864.35, "previousClose": 26150.55, "pe": "21.09", "dy": "1.32", "advances": "16", "declines": "33"},
    {"index": "INDIA VIX", "last": 15.88, "previousClose": 16.16, "percentChange": -1.71}]}

CHAIN = {"records": {"timestamp": "01-Dec-2026 15:40:00", "underlyingValue": 25893.25, "expiryDates": ["08-Dec-2026", "15-Dec-2026"],
                     "data": [{"expiryDates": "08-Dec-2026", "strikePrice": 25400,
                               "CE": {"lastPrice": 634.6, "buyPrice1": 627.35, "sellPrice1": 635.55, "buyQuantity1": 65, "sellQuantity1": 65,
                                      "openInterest": 3413, "changeinOpenInterest": 1284, "totalTradedVolume": 3704, "impliedVolatility": 21.4, "change": -68.05},
                               "PE": {"lastPrice": 37.25, "buyPrice1": 37, "sellPrice1": 37.7, "openInterest": 40522, "changeinOpenInterest": 22552,
                                      "totalTradedVolume": 176074, "impliedVolatility": 14, "change": -9.25}},
                              {"expiryDates": "15-Dec-2026", "strikePrice": 25400, "CE": {"lastPrice": 700}, "PE": {"lastPrice": 80}}]}}

PARTICIPANT_CSV = '''""Participant wise Open Interest (no. of contracts) in Equity Derivatives as on Dec 01, 2026"",,,,,,,,,,,,,,
Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short       ,Option Index Call Long,Option Index Put Long,Option Index Call Short,Option Index Put Short,Option Stock Call Long,Option Stock Put Long,Option Stock Call Short,Option Stock Put Short,Total Long Contracts      ,Total Short Contracts
Client,153379,81334,3087169,243110,2217099,1928561,2187213,2329371,1640330,672649,924675,803709,9699187,6569412
FII,39078,124195,3442841,2550372,436149,662702,500292,395362,192562,220958,241262,185089,4994290,3996572
'''


class TestNseParsers(unittest.TestCase):
    def test_all_indices(self):
        out = nse.parse_all_indices(ALL_INDICES)
        n = out["NIFTY 50"]
        self.assertEqual(n["ltp"], 25893.25)
        self.assertEqual(n["prev_close"], 26150.55)
        self.assertEqual(n["dy"], 1.32)
        self.assertEqual(n["advances"], 16.0)
        self.assertEqual(n["timestamp"], "01-Dec-2026 15:30")

    def test_option_chain_v3_filters_expiry(self):
        ch = nse.parse_option_chain(CHAIN, "NIFTY", "08-Dec-2026")
        self.assertTrue(ch["available"])
        self.assertEqual(len(ch["strikes"]), 1)
        leg = ch["strikes"][0]["ce"]
        self.assertEqual((leg["ltp"], leg["bid"], leg["ask"], leg["oi"], leg["oi_chg"], leg["iv"]), (634.6, 627.35, 635.55, 3413, 1284, 21.4))
        self.assertEqual(ch["expiry"], "2026-12-08")
        self.assertEqual(ch["expiries"], ["2026-12-08", "2026-12-15"])
        self.assertEqual(ch["oi_unit"], "contracts")

    def test_participant_oi(self):
        rows = nse.parse_participant_oi(PARTICIPANT_CSV)
        self.assertEqual(rows["FII"]["fut_idx_long"], 39078.0)
        self.assertEqual(rows["FII"]["fut_idx_short"], 124195.0)
        self.assertEqual(rows["CLIENT"]["opt_idx_put_short"], 2329371.0)

    def test_fii_dii_gift_futures_holidays(self):
        fd = nse.parse_fii_dii([{"category": "DII", "date": "01-Dec-2026", "buyValue": "16116.61", "sellValue": "16235.97", "netValue": "-119.36"},
                                {"category": "FII/FPI", "date": "01-Dec-2026", "buyValue": "18270.23", "sellValue": "17666.17", "netValue": "604.06"}])
        self.assertEqual(fd["fii"]["net"], 604.06)
        self.assertEqual(fd["dii"]["net"], -119.36)
        g = nse.parse_gift_nifty({"giftnifty": {"LASTPRICE": 25870.5, "DAYCHANGE": -186.5, "PERCHANGE": -0.72, "EXPIRYDATE": "29-Dec-2026",
                                                "TIMESTMP": "02-Dec-2026 00:28"}})
        self.assertEqual((g["last"], g["expiry"], g["timestamp"]), (25870.5, "2026-12-29", "02-Dec-2026 00:28"))
        futs = nse.parse_index_futures({"timestamp": "01-Dec-2026 15:30", "data": [
            {"underlying": "NIFTY", "expiryDate": "25-Jan-2027", "lastPrice": 26240.2}, {"underlying": "NIFTY", "expiryDate": "29-Dec-2026", "lastPrice": 26066}]})
        self.assertEqual([f["expiry"] for f in futs], ["2026-12-29", "2027-01-25"])
        hol = nse.parse_holidays({"FO": [{"tradingDate": "25-Dec-2026"}, {"tradingDate": "26-Jan-2026"}]})
        self.assertEqual(hol, ["2026-01-26", "2026-12-25"])

    def test_transport_retries_once_on_403_then_raises(self):
        c = nse.NseClient(base_url="https://nse.test")
        sess = MagicMock()
        sess.get.return_value = MagicMock(status_code=403)
        with patch.object(nse.NseClient, "_ensure_session", return_value=sess), patch.object(nse.NseClient._limiter, "wait"):
            with self.assertRaises(CustomClientException) as ctx:
                c.market_status()
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(sess.get.call_count, 2)


class TestBse(unittest.TestCase):
    def test_sensex_quote(self):
        c = BseClient()
        row = [{"ltp": "84,483.08", "chg": "-537.94", "perchg": "-0.63", "dttm": "01 Dec 26 | 16:00", "Prev_Close": "85,021.02",
                "I_open": "84,897.32", "High": "84,982.23", "Low": "84,231.87"}]
        with patch.object(BseClient, "_get_json", return_value=row):
            q = c.sensex_quote()
        self.assertEqual((q["ltp"], q["prev_close"], q["high"]), (84483.08, 85021.02, 84982.23))

    def test_tolerant_chain_parser(self):
        raw = {"Table": [{"Strike_Price1": "84,500.00", "C_Open_Interest": "1,200", "Open_Interest": "3,400", "C_Last_Trd_Price": "250.5",
                          "Last_Trd_Price": "180.25", "C_Vol_Traded": "900", "Vol_Traded": "1,100", "C_BIdPrice": "250", "C_OfferPrice": "251"}],
               "ASON": {"DT_TM": "01 Dec 2026 | 15:30"}}
        ch = parse_bse_option_chain(raw, "2026-12-03")
        self.assertTrue(ch["available"])
        s = ch["strikes"][0]
        self.assertEqual(s["strike"], 84500.0)
        self.assertEqual((s["ce"]["oi"], s["pe"]["oi"], s["ce"]["ltp"], s["pe"]["ltp"]), (1200.0, 3400.0, 250.5, 180.25))
        self.assertEqual((s["ce"]["bid"], s["ce"]["ask"]), (250.0, 251.0))
        self.assertFalse(parse_bse_option_chain({"Table": []}, "2026-12-03")["available"])


class TestDhan(unittest.TestCase):
    def test_never_exposes_token(self):
        c = DhanClient(client_id="1100012345", access_token="eyJhbGciOiJIUzUxMiJ9.secretpayload.signature")
        self.assertNotIn("secretpayload", repr(c))
        self.assertEqual(mask_value("1100012345"), "******2345")
        resp = MagicMock(status_code=401)
        resp.json.return_value = {"errorType": "Invalid_Authentication", "errorCode": "DH-901", "errorMessage": "Client ID or user generated access token is invalid or expired."}
        with patch.object(c.session, "request", return_value=resp), patch.object(DhanClient._limits["misc"], "wait"):
            with self.assertRaises(CustomClientException) as ctx:
                c.profile()
        self.assertIn("DH-901", str(ctx.exception))
        self.assertNotIn("secretpayload", str(ctx.exception))

    def test_unconfigured_refuses_to_call(self):
        c = DhanClient(client_id="", access_token="")
        with self.assertRaises(CustomClientException):
            c.get_quotes(["NIFTY"])

    def test_quote_parsing(self):
        c = DhanClient(client_id="1", access_token="x" * 30)
        payload = {"status": "success", "data": {"IDX_I": {"13": {"last_price": 25893.25, "net_change": -257.3,
                                                                  "ohlc": {"open": 26032.95, "high": 26077.15, "low": 25864.35, "close": 26150.55}}}}}
        with patch.object(DhanClient, "_request", return_value=payload):
            q = c.get_quotes(["NIFTY"])["NIFTY"]
        self.assertAlmostEqual(q["prev_close"], 26150.55)
        self.assertAlmostEqual(q["pct_change"], -257.3 / 26150.55 * 100)

    def test_leg_and_candle_parsing_with_ist_shift_detection(self):
        leg = _dhan_leg({"last_price": 134, "previous_close_price": 244.85, "oi": 3786445, "previous_oi": 402220, "top_bid_price": 133.55,
                         "top_ask_price": 134, "implied_volatility": 9.79, "greeks": {"delta": 0.53, "gamma": 0.0013}})
        self.assertEqual(leg["oi_chg"], 3786445 - 402220)
        self.assertAlmostEqual(leg["change"], 134 - 244.85)
        base = pd.Timestamp("2026-12-01 03:45", tz="UTC")       # 09:15 IST
        good = [int((base + pd.Timedelta(minutes=5 * i)).timestamp()) for i in range(30)]
        df = _arrays_to_df({"timestamp": good, "open": [1] * 30, "high": [1] * 30, "low": [1] * 30, "close": [1] * 30, "volume": [0] * 30}, True)
        self.assertEqual(df["timestamp"].iloc[0], base)
        shifted = [t + 19800 for t in good]                       # IST wall clock encoded as UTC epoch
        df2 = _arrays_to_df({"timestamp": shifted, "open": [1] * 30, "high": [1] * 30, "low": [1] * 30, "close": [1] * 30, "volume": [0] * 30}, True)
        self.assertEqual(df2["timestamp"].iloc[0], base)


class TestYahoo(unittest.TestCase):
    def test_chart_rest_parsing_drops_null_rows(self):
        payload = {"chart": {"result": [{"meta": {"regularMarketPrice": 25893.25, "gmtoffset": 19800},
                                         "timestamp": [1796097300, 1796097600, 1796097900],
                                         "indicators": {"quote": [{"open": [1.0, None, 3.0], "high": [1.5, None, 3.5], "low": [0.5, None, 2.5],
                                                                   "close": [1.2, None, 3.2], "volume": [10, None, None]}]}}]}}
        resp = MagicMock(status_code=200)
        resp.json.return_value = payload
        y = YahooClient(base_url="https://query1.finance.yahoo.com/v8/finance/chart", allow_yfinance=False)
        sess = MagicMock()
        sess.get.return_value = resp
        with patch.object(YahooClient, "_session", return_value=sess):
            df, meta = y.chart("^NSEI", "5m", "1d")
        self.assertEqual(len(df), 2)
        self.assertEqual(list(df["volume"]), [10.0, 0.0])
        self.assertEqual(meta["gmtoffset"], 19800)

    def test_falls_back_to_query2_then_raises(self):
        resp = MagicMock(status_code=429)
        y = YahooClient(base_url="https://query1.finance.yahoo.com/v8/finance/chart", allow_yfinance=False)
        sess = MagicMock()
        sess.get.return_value = resp
        with patch.object(YahooClient, "_session", return_value=sess):
            with self.assertRaises(CustomClientException):
                y.chart("^NSEI")
        hosts = [call.args[0] for call in sess.get.call_args_list]
        self.assertTrue(any("query2." in h for h in hosts))


if __name__ == "__main__":
    unittest.main()
