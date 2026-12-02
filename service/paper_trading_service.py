"""Institutional-grade paper trading: realistic fills, exact Indian statutory charges, multi-leg
averaging, full ledger and performance analytics. Nothing here ever touches a real broker."""
import logging
import math
import threading
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
from sqlalchemy.exc import IntegrityError

from common import constants
from data import dao
from service import config_service, market_calendar, market_data_service
from service.quant.core import finite, safe_div
from util.json_util import dumps
from util.time_util import parse_date, utcnow

log = logging.getLogger("app")
_lock = threading.RLock()
TICK = constants.TICK_SIZE


def _half_up(x: float) -> float:
    return float(math.floor(x + 0.5))


def round_tick(price: float) -> float:
    return round(round(price / TICK) * TICK, 2)


# ---------------------------------------------------------------------- charges

def calculate_charges(buy_legs: List[Tuple[float, float]], sell_legs: List[Tuple[float, float]], exchange: str = "NSE",
                      segment: str = constants.SEGMENT_OPTIONS, brokerage_per_order: Optional[float] = None,
                      orders_count: Optional[int] = None, rates: Optional[dict] = None) -> dict:
    """Exact Indian F&O cost model.
    buy_value = sum(q*p); sell_value = total sell q*p; turnover = buy + sell
    brokerage = per_order x executed orders;  STT = round(sell_value x STT%) (sell side)
    exchange txn = turnover x rate (NSE/BSE);  stamp = round(buy_value x stamp%) (buy side)
    SEBI = turnover x Rs10/crore;  GST = 18% x (brokerage + exchange txn + SEBI)"""
    rt = rates or config_service.charge_rates()
    per_order = rt["brokerage_per_order"] if brokerage_per_order is None else float(brokerage_per_order)
    buy_value = float(sum(q * p for q, p in buy_legs))
    sell_value = float(sum(q * p for q, p in sell_legs))
    buy_qty = float(sum(q for q, _ in buy_legs))
    sell_qty = float(sum(q for q, _ in sell_legs))
    turnover = buy_value + sell_value
    orders = int(orders_count if orders_count is not None else (len(buy_legs) + len(sell_legs)))
    bse = (exchange or "NSE").upper() == "BSE"
    if segment == constants.SEGMENT_FUTURES:
        stt = _half_up(sell_value * rt["stt_futures_sell"])
        exch_rate = rt["exch_bse_futures"] if bse else rt["exch_nse_futures"]
        stamp = _half_up(buy_value * rt["stamp_futures_buy"])
    else:
        stt = _half_up(sell_value * rt["stt_options_sell"])
        exch_rate = rt["exch_bse_options"] if bse else rt["exch_nse_options"]
        stamp = _half_up(buy_value * rt["stamp_options_buy"])
    brokerage = per_order * orders
    exchange_txn = turnover * exch_rate
    sebi = turnover * rt["sebi_per_crore"] / 1e7
    gst = rt["gst"] * (brokerage + exchange_txn + sebi)
    total = brokerage + stt + exchange_txn + stamp + sebi + gst
    gross = sell_value - buy_value
    return {
        "buy_value": round(buy_value, 2), "sell_value": round(sell_value, 2), "turnover": round(turnover, 2),
        "buy_qty": buy_qty, "sell_qty": sell_qty, "avg_buy": round(safe_div(buy_value, buy_qty, 0.0), 4),
        "avg_sell": round(safe_div(sell_value, sell_qty, 0.0), 4), "orders": orders,
        "brokerage": round(brokerage, 2), "stt": round(stt, 2), "exchange_txn": round(exchange_txn, 4),
        "stamp_duty": round(stamp, 2), "sebi_fee": round(sebi, 4), "gst": round(gst, 4),
        "total_charges": round(total, 2), "total_charges_raw": total, "gross_pnl": round(gross, 2),
        "net_pnl": round(gross - total, 2), "exchange": "BSE" if bse else "NSE", "segment": segment,
    }


def breakeven_exit(entry: float, qty: int, exchange: str, segment: str = constants.SEGMENT_OPTIONS, side: str = "BUY") -> dict:
    """Exit price at which net P&L = 0 for a round trip of one entry + one exit order."""
    if entry <= 0 or qty <= 0:
        return {"breakeven": None, "points": None, "charges": None}
    x = entry
    for _ in range(8):
        if side == "BUY":
            ch = calculate_charges([(qty, entry)], [(qty, x)], exchange, segment)
            x_new = entry + ch["total_charges_raw"] / qty
        else:
            ch = calculate_charges([(qty, x)], [(qty, entry)], exchange, segment)
            x_new = entry - ch["total_charges_raw"] / qty
        if abs(x_new - x) < 1e-6:
            break
        x = x_new
    return {"breakeven": round(x, 2), "points": round(abs(x - entry), 2), "charges": ch}


# ---------------------------------------------------------------------- helpers

def contract_key(symbol: str, segment: str, expiry: Optional[str], strike: Optional[float], option_type: Optional[str]) -> str:
    if segment == constants.SEGMENT_FUTURES:
        return "%s|FUT|%s" % (symbol, expiry or "")
    return "%s|%s|%s|%s" % (symbol, expiry or "", ("%g" % float(strike)) if strike is not None else "", (option_type or "").upper())


def account(username: str) -> dict:
    acct = dao.get_paper_account(username)
    if acct is None:
        try:
            acct = dao.create_paper_account(username, float(config_service.get("paper_starting_capital")))
        except IntegrityError:
            # Another first-use request may have created the unique account after our read.
            acct = dao.get_paper_account(username)
            if acct is None:
                raise
    return acct


def _margin_estimate(pos: dict, spot: Optional[float]) -> float:
    qty = abs(int(pos.get("net_qty") or 0))
    if qty == 0:
        return 0.0
    if pos["segment"] == constants.SEGMENT_FUTURES:
        return 0.13 * float(pos.get("last_price") or pos.get("avg_price") or 0.0) * qty
    if pos["net_qty"] < 0 and spot:
        return 0.13 * spot * qty
    return 0.0


def _spot_for(symbol: str) -> Optional[float]:
    try:
        q = market_data_service.get_quote(symbol)
        return finite((q or {}).get("ltp"), None)
    except Exception:
        return None


def _quote_for(order: dict) -> dict:
    return market_data_service.get_contract_quote(order["symbol"], order.get("expiry"), order.get("strike"),
                                                  order.get("option_type"), order["segment"])


def _slippage(base: float, side: str, qty: int, quote: dict) -> float:
    s = config_service.get_settings()
    slip = int(s["slippage_ticks"]) * TICK + float(s["slippage_bps"]) * base / 1e4
    top = finite(quote.get("ask_qty") if side == "BUY" else quote.get("bid_qty"), 0.0)
    bid, ask = finite(quote.get("bid"), 0.0), finite(quote.get("ask"), 0.0)
    if top and qty > top:
        spread = max(ask - bid, TICK) if (bid > 0 and ask > 0) else TICK * 2
        slip += spread * min(3.0, math.sqrt(qty / top) - 1.0)
    return slip


def _market_fill(side: str, qty: int, quote: dict) -> Tuple[Optional[float], float]:
    bid, ask, ltp = finite(quote.get("bid"), 0.0), finite(quote.get("ask"), 0.0), finite(quote.get("ltp"), 0.0)
    base = (ask if ask > 0 else ltp) if side == "BUY" else (bid if bid > 0 else ltp)
    if base <= 0:
        return None, 0.0
    slip = _slippage(base, side, qty, quote)
    price = base + slip if side == "BUY" else max(TICK, base - slip)
    return round_tick(price), round(slip, 2)


# ---------------------------------------------------------------------- order entry

def _validate(payload: dict) -> dict:
    symbol = str(payload.get("symbol") or "").upper()
    if symbol not in constants.TRADABLE_SYMBOLS:
        raise ValueError("symbol must be one of %s" % ", ".join(constants.TRADABLE_SYMBOLS))
    segment = str(payload.get("segment") or constants.SEGMENT_OPTIONS).upper()
    if segment not in constants.SEGMENTS:
        raise ValueError("segment must be OPTIDX or FUTIDX")
    side = str(payload.get("side") or "").upper()
    if side not in constants.SIDES:
        raise ValueError("side must be BUY or SELL")
    order_type = str(payload.get("order_type") or "MARKET").upper()
    if order_type not in constants.ORDER_TYPES:
        raise ValueError("order_type must be one of %s" % ", ".join(constants.ORDER_TYPES))
    try:
        lots = int(payload.get("lots") or 0)
    except (TypeError, ValueError):
        raise ValueError("lots must be a whole number")
    max_lots = int(config_service.get("max_order_lots"))
    if lots < 1 or lots > max_lots:
        raise ValueError("lots must be between 1 and %d" % max_lots)
    expiry_d = parse_date(str(payload.get("expiry") or ""))
    if expiry_d is None:
        raise ValueError("expiry (YYYY-MM-DD) is required")
    option_type, strike = None, None
    if segment == constants.SEGMENT_OPTIONS:
        option_type = str(payload.get("option_type") or "").upper()
        if option_type not in ("CE", "PE"):
            raise ValueError("option_type must be CE or PE")
        strike = finite(payload.get("strike"), None)
        step = constants.SYMBOLS[symbol]["strike_step"]
        if not strike or strike <= 0 or (step and abs(strike / step - round(strike / step)) > 1e-9):
            raise ValueError("strike must be a multiple of %s" % step)
    price_mode = str(payload.get("price_mode") or "live").lower()
    if price_mode not in ("live", "manual"):
        raise ValueError("price_mode must be live or manual")
    limit_price = finite(payload.get("limit_price"), None)
    trigger_price = finite(payload.get("trigger_price"), None)
    manual_price = finite(payload.get("manual_price"), None)
    if order_type in ("LIMIT", "SL") and (not limit_price or limit_price <= 0):
        raise ValueError("limit_price is required for %s orders" % order_type)
    if order_type in ("SL-M", "SL") and (not trigger_price or trigger_price <= 0):
        raise ValueError("trigger_price is required for %s orders" % order_type)
    if price_mode == "manual" and order_type != "MARKET":
        raise ValueError("Manual mode records an executed fill - use order type MARKET with your broker's fill price")
    if price_mode == "manual" and (not manual_price or manual_price <= 0):
        raise ValueError("manual_price is required for manual fills")
    lot_size = config_service.lot_size(symbol)
    return {"symbol": symbol, "segment": segment, "side": side, "order_type": order_type, "lots": lots,
            "lot_size": lot_size, "qty": lots * lot_size, "expiry": expiry_d.isoformat(), "option_type": option_type,
            "strike": strike, "price_mode": price_mode,
            "limit_price": round_tick(limit_price) if limit_price else None,
            "trigger_price": round_tick(trigger_price) if trigger_price else None,
            "manual_price": round_tick(manual_price) if manual_price else None,
            "exchange": constants.SYMBOLS[symbol].get("fo_exchange", "NSE"), "tag": str(payload.get("tag") or "")[:64] or None}


def place_order(username: str, payload: dict) -> dict:
    o = _validate(payload)
    with _lock:
        acct = account(username)
        key = contract_key(o["symbol"], o["segment"], o["expiry"], o["strike"], o["option_type"])
        quote = {"available": False}
        market_open = market_calendar.session_status()["is_open"]
        if o["price_mode"] == "live" and o["order_type"] == "MARKET" and not market_open:
            raise ValueError("Market is closed - live market fills happen only 09:15-15:30 IST. Place a LIMIT/SL order "
                             "(it rests until the open) or use Manual price mode to journal a trade.")
        if o["price_mode"] == "live":
            quote = _quote_for(o)
            if not quote.get("available"):
                raise ValueError("No live quote for this contract (%s). Use manual price mode with the price your broker shows."
                                 % quote.get("reason", "unavailable"))
        ltp = finite(quote.get("ltp"), None)
        if o["order_type"] == "SL-M" and ltp:
            if o["side"] == "BUY" and o["trigger_price"] <= ltp:
                raise ValueError("Buy SL-M trigger must be above the current price %.2f" % ltp)
            if o["side"] == "SELL" and o["trigger_price"] >= ltp:
                raise ValueError("Sell SL-M trigger must be below the current price %.2f" % ltp)
        _check_margin(acct, o, quote)
        status = "TRIGGER_PENDING" if o["order_type"] in ("SL-M", "SL") else "OPEN"
        row = dao.create_paper_order({
            "account_id": acct["id"], "symbol": o["symbol"], "segment": o["segment"], "option_type": o["option_type"],
            "strike": o["strike"], "expiry": o["expiry"], "contract_key": key, "exchange": o["exchange"], "side": o["side"],
            "order_type": o["order_type"], "lots": o["lots"], "lot_size": o["lot_size"], "qty": o["qty"],
            "limit_price": o["limit_price"], "trigger_price": o["trigger_price"], "price_mode": o["price_mode"],
            "status": status, "ref_ltp": ltp, "ref_bid": finite(quote.get("bid"), None), "ref_ask": finite(quote.get("ask"), None),
            "tag": o["tag"]})
        if o["price_mode"] == "manual" and o["order_type"] == "MARKET":
            return _fill(row, o["manual_price"], 0.0, "manual fill at user price")
        if o["order_type"] == "MARKET":
            price, slip = _market_fill(o["side"], o["qty"], quote)
            if price is None:
                dao.update_paper_order(row["id"], {"status": "REJECTED", "reason": "no executable price"})
                raise ValueError("No executable price right now")
            return _fill(row, price, slip, "market fill vs %s" % ("ask" if o["side"] == "BUY" else "bid"))
        if o["order_type"] == "LIMIT" and o["price_mode"] == "live" and market_open:
            res = _try_limit(row, quote)
            if res:
                return res
        return {"order": dao.get_paper_order(row["id"]), "filled": False}


def _check_margin(acct: dict, o: dict, quote: dict) -> None:
    positions = dao.list_paper_positions(acct["id"], "OPEN")
    spot = _spot_for(o["symbol"])
    blocked = sum(_margin_estimate(p, _spot_for(p["symbol"]) if p["symbol"] != o["symbol"] else spot) for p in positions)
    open_keys = {p["contract_key"]: p["net_qty"] for p in positions}
    pend_res = dao.list_paper_orders(acct["id"], ["OPEN", "TRIGGER_PENDING"], 0, 200)
    pend_items = pend_res.get("items", []) if isinstance(pend_res, dict) else pend_res
    for pend in pend_items:
        net_q = open_keys.get(pend["contract_key"], 0)
        if (pend["side"] == "BUY" and net_q < 0) or (pend["side"] == "SELL" and net_q > 0):
            continue
        ppx = finite(pend.get("limit_price") or pend.get("trigger_price") or pend.get("ref_ltp"), 0.0) or 0.0
        if pend["side"] == "BUY" and pend["segment"] == constants.SEGMENT_OPTIONS:
            blocked += ppx * int(pend["qty"])
        else:
            pspot = spot if pend["symbol"] == o["symbol"] else _spot_for(pend["symbol"])
            blocked += 0.13 * (ppx if pend["segment"] == constants.SEGMENT_FUTURES else (pspot or 0.0)) * int(pend["qty"])
    free_cash = float(acct["cash"]) - blocked
    px = finite(quote.get("ask") or quote.get("ltp"), None) or o.get("manual_price") or o.get("limit_price") or 0.0
    if o["side"] == "BUY" and o["segment"] == constants.SEGMENT_OPTIONS:
        existing = next((p for p in positions if p["contract_key"] == contract_key(o["symbol"], o["segment"], o["expiry"], o["strike"], o["option_type"])), None)
        if existing and existing["net_qty"] < 0:
            return
        need = px * o["qty"]
    elif o["segment"] == constants.SEGMENT_FUTURES:
        need = 0.13 * (px or spot or 0.0) * o["qty"]
    else:
        existing = next((p for p in positions if p["contract_key"] == contract_key(o["symbol"], o["segment"], o["expiry"], o["strike"], o["option_type"])), None)
        if existing and existing["net_qty"] > 0:
            return
        need = 0.13 * (spot or 0.0) * o["qty"]
    if need > free_cash + 1e-6:
        raise ValueError("Insufficient paper funds: need ~Rs %s, available Rs %s (approximate margin model)" % (
            "{:,.0f}".format(need), "{:,.0f}".format(max(free_cash, 0))))


def _try_limit(order: dict, quote: dict) -> Optional[dict]:
    bid, ask, ltp = finite(quote.get("bid"), 0.0), finite(quote.get("ask"), 0.0), finite(quote.get("ltp"), 0.0)
    lim = float(order["limit_price"])
    if order["side"] == "BUY":
        ref = ask if ask > 0 else ltp
        if 0 < ref <= lim:
            return _fill(order, round_tick(min(lim, ref)), 0.0, "limit filled (marketable)")
    else:
        ref = bid if bid > 0 else ltp
        if ref >= lim > 0:
            return _fill(order, round_tick(max(lim, ref)), 0.0, "limit filled (marketable)")
    return None


def _fill(order: dict, price: float, slippage: float, reason: str) -> dict:
    """Apply a fill: weighted-average position accounting + incremental lifecycle charges, atomically."""
    with _lock:
        pos = dao.get_open_position(order["account_id"], order["contract_key"])
        qty = int(order["qty"])
        side = order["side"]
        if pos is None:
            state = {"net_qty": 0, "avg_price": 0.0, "buy_qty": 0, "buy_value": 0.0, "sell_qty": 0, "sell_value": 0.0,
                     "orders_count": 0, "realized_gross": 0.0, "charges_total": 0.0}
        else:
            state = {k: pos[k] for k in ("net_qty", "avg_price", "buy_qty", "buy_value", "sell_qty", "sell_value",
                                         "orders_count", "realized_gross", "charges_total")}
        net, avg = int(state["net_qty"]), float(state["avg_price"])
        realized = 0.0
        if side == "BUY":
            if net >= 0:
                avg = (net * avg + qty * price) / (net + qty)
                net += qty
            else:
                closing = min(qty, -net)
                realized = closing * (avg - price)
                net += closing
                rem = qty - closing
                if rem > 0:
                    net, avg = rem, price
                elif net == 0:
                    avg = 0.0
            state["buy_qty"] += qty
            state["buy_value"] += qty * price
        else:
            if net <= 0:
                avg = (abs(net) * avg + qty * price) / (abs(net) + qty)
                net -= qty
            else:
                closing = min(qty, net)
                realized = closing * (price - avg)
                net -= closing
                rem = qty - closing
                if rem > 0:
                    net, avg = -rem, price
                elif net == 0:
                    avg = 0.0
            state["sell_qty"] += qty
            state["sell_value"] += qty * price
        state["orders_count"] += 1
        buys = [(state["buy_qty"], safe_div(state["buy_value"], state["buy_qty"], 0.0))] if state["buy_qty"] else []
        sells = [(state["sell_qty"], safe_div(state["sell_value"], state["sell_qty"], 0.0))] if state["sell_qty"] else []
        ch = calculate_charges(buys, sells, order["exchange"], order["segment"], orders_count=state["orders_count"])
        new_total = ch["total_charges_raw"]
        incr = new_total - float(state["charges_total"])
        state["realized_gross"] = float(state["realized_gross"]) + realized
        state["charges_total"] = new_total
        now = utcnow()
        pos_values = dict(state, net_qty=net, avg_price=avg, realized_net=state["realized_gross"] - new_total,
                          status="CLOSED" if net == 0 else "OPEN", closed_at=now if net == 0 else None,
                          last_price=price, last_price_at=now)
        if pos is None:
            pos_values.update(contract_key=order["contract_key"], symbol=order["symbol"], segment=order["segment"],
                              option_type=order.get("option_type"), strike=order.get("strike"), expiry=order.get("expiry"),
                              exchange=order["exchange"], lot_size=order["lot_size"], opened_at=now)
        cash_delta = (-qty * price if side == "BUY" else qty * price) - incr
        res = dao.commit_paper_fill(
            order["id"], {"status": "FILLED", "fill_price": price, "slippage": slippage, "filled_at": now, "reason": reason},
            None if pos is None else pos["id"], pos_values,
            {"contract_key": order["contract_key"], "side": side, "qty": qty, "price": price, "value": qty * price,
             "charges_total": incr, "charges_json": dumps({k: ch[k] for k in ("brokerage", "stt", "exchange_txn", "stamp_duty", "sebi_fee", "gst", "total_charges")}),
             "realized_gross": realized, "executed_at": now},
            order["account_id"], cash_delta, realized, incr)
        res["filled"] = True
        return res


def cancel_order(username: str, order_id: int) -> dict:
    with _lock:
        acct = account(username)
        o = dao.get_paper_order(order_id)
        if not o or o["account_id"] != acct["id"]:
            raise LookupError("order not found")
        if o["status"] not in ("OPEN", "TRIGGER_PENDING"):
            raise ValueError("only open orders can be cancelled (status %s)" % o["status"])
        return dao.update_paper_order(order_id, {"status": "CANCELLED", "cancelled_at": utcnow(), "reason": "cancelled by user"})


def modify_order(username: str, order_id: int, payload: dict) -> dict:
    with _lock:
        acct = account(username)
        o = dao.get_paper_order(order_id)
        if not o or o["account_id"] != acct["id"]:
            raise LookupError("order not found")
        if o["status"] not in ("OPEN", "TRIGGER_PENDING"):
            raise ValueError("only open orders can be modified")
        changes = {}
        for f in ("limit_price", "trigger_price"):
            if payload.get(f) not in (None, ""):
                v = finite(payload.get(f), None)
                if not v or v <= 0:
                    raise ValueError("%s must be positive" % f)
                changes[f] = round_tick(v)
        if not changes:
            raise ValueError("nothing to modify")
        return dao.update_paper_order(order_id, changes)


def close_position(username: str, position_id: int, price_mode: str = "live", manual_price: Optional[float] = None) -> dict:
    acct = account(username)
    pos = dao.get_paper_position(position_id)
    if not pos or pos["account_id"] != acct["id"] or pos["status"] != "OPEN" or pos["net_qty"] == 0:
        raise LookupError("open position not found")
    lots = abs(int(pos["net_qty"])) // max(1, int(pos["lot_size"]))
    payload = {"symbol": pos["symbol"], "segment": pos["segment"], "side": "SELL" if pos["net_qty"] > 0 else "BUY",
               "order_type": "MARKET", "lots": max(1, lots), "expiry": pos["expiry"], "option_type": pos["option_type"],
               "strike": pos["strike"], "price_mode": price_mode, "manual_price": manual_price, "tag": "square-off"}
    return place_order(username, payload)


def match_pending_orders() -> int:
    """Background matcher (Agent loop): triggers SL / SL-M and fills resting LIMIT orders."""
    pending = dao.pending_paper_orders()
    if not pending or not market_calendar.session_status()["is_open"]:
        return 0
    filled = 0
    for o in pending:
        if o["price_mode"] != "live":
            continue
        try:
            q = _quote_for(o)
            if not q.get("available"):
                continue
            ltp = finite(q.get("ltp"), 0.0)
            with _lock:
                fresh = dao.get_paper_order(o["id"])
                if not fresh or fresh["status"] not in ("OPEN", "TRIGGER_PENDING"):
                    continue
                o = fresh
                if o["status"] == "TRIGGER_PENDING":
                    trig = float(o["trigger_price"])
                    hit = (o["side"] == "BUY" and ltp >= trig) or (o["side"] == "SELL" and 0 < ltp <= trig)
                    if not hit:
                        continue
                    if o["order_type"] == "SL-M":
                        price, slip = _market_fill(o["side"], int(o["qty"]), q)
                        if price is not None:
                            dao.update_paper_order(o["id"], {"triggered_at": utcnow()})
                            _fill(o, price, slip, "SL-M triggered at %.2f" % ltp)
                            filled += 1
                        continue
                    o = dao.update_paper_order(o["id"], {"status": "OPEN", "order_type": "SL", "triggered_at": utcnow()})
                if o["status"] == "OPEN" and o["limit_price"]:
                    if _try_limit(o, q):
                        filled += 1
        except Exception as exc:
            log.warning("paper matcher skipped order %s: %s", o.get("id"), exc)
    return filled


def auto_square_off() -> int:
    """Closes every open live-priced paper position at market (when enabled in Config)."""
    if not config_service.get("auto_square_off"):
        return 0
    n = 0
    for pos in dao.all_open_paper_positions():
        acct = dao.get_paper_account_by_id(pos["account_id"])
        if not acct:
            continue
        try:
            close_position(acct["username"], pos["id"], "live")
            n += 1
        except Exception as exc:
            log.warning("auto square-off skipped position %s: %s", pos["id"], exc)
    return n


# ---------------------------------------------------------------------- portfolio & analytics

def _mark(pos: dict) -> Tuple[Optional[float], Optional[str]]:
    try:
        q = market_data_service.get_contract_quote(pos["symbol"], pos.get("expiry"), pos.get("strike"), pos.get("option_type"), pos["segment"])
    except Exception:
        q = {"available": False}
    if not q.get("available"):
        return finite(pos.get("last_price"), None), "last fill"
    bid, ask, ltp = finite(q.get("bid"), 0.0), finite(q.get("ask"), 0.0), finite(q.get("ltp"), 0.0)
    if bid > 0 and ask > 0 and ask >= bid:
        exit_px = bid if pos["net_qty"] > 0 else ask
        return exit_px, "exit side (%s)" % ("bid" if pos["net_qty"] > 0 else "ask")
    return ltp or None, "ltp"


def portfolio(username: str, mark: bool = True) -> dict:
    acct = account(username)
    open_pos = dao.list_paper_positions(acct["id"], "OPEN")
    marks: Dict[int, float] = {}
    unreal_gross = unreal_net = margin = 0.0
    out_pos = []
    for p in open_pos:
        px, basis = _mark(p) if mark else (finite(p.get("last_price"), None), "last")
        d = dict(p, mark_price=px, mark_basis=basis)
        if px:
            marks[p["id"]] = px
            q = abs(int(p["net_qty"]))
            gross = (px - p["avg_price"]) * p["net_qty"]
            buys = [(p["buy_qty"], safe_div(p["buy_value"], p["buy_qty"], 0.0))] if p["buy_qty"] else []
            sells = [(p["sell_qty"], safe_div(p["sell_value"], p["sell_qty"], 0.0))] if p["sell_qty"] else []
            if p["net_qty"] > 0:
                sells = sells + [(q, px)]
            else:
                buys = buys + [(q, px)]
            ch_exit = calculate_charges(buys, sells, p["exchange"], p["segment"], orders_count=p["orders_count"] + 1)
            exit_cost = ch_exit["total_charges_raw"] - p["charges_total"]
            d.update(unrealized_gross=gross, est_exit_charges=exit_cost, unrealized_net=gross - exit_cost)
            unreal_gross += gross
            unreal_net += gross - exit_cost
        margin += _margin_estimate(dict(p, last_price=px or p.get("last_price")), _spot_for(p["symbol"]) if p["net_qty"] < 0 else None)
        out_pos.append(d)
    if marks:
        try:
            dao.update_position_marks(marks)
        except Exception:
            pass
    realized_net = float(acct["realized_pnl"]) - float(acct["charges_paid"])
    equity = float(acct["starting_capital"]) + realized_net + unreal_net
    return {"account": acct, "positions": out_pos, "unrealized_gross": unreal_gross, "unrealized_net": unreal_net,
            "realized_net": realized_net, "equity": equity, "margin_blocked": margin,
            "free_cash": float(acct["cash"]) - margin, "return_pct": safe_div(equity - acct["starting_capital"], acct["starting_capital"], 0.0) * 100}


def performance(username: str) -> dict:
    acct = account(username)
    closed = [p for p in dao.list_paper_positions(acct["id"], "CLOSED", limit=5000)]
    closed.sort(key=lambda p: p.get("closed_at") or "")
    nets = np.array([float(p["realized_net"]) for p in closed], dtype=float)
    n = int(len(nets))
    out = {"trades": n, "win_rate": None, "avg_win": None, "avg_loss": None, "profit_factor": None, "expectancy": None,
           "payoff_ratio": None, "max_drawdown": None, "max_drawdown_pct": None, "sharpe": None, "total_net": float(nets.sum()) if n else 0.0,
           "total_charges": float(sum(p["charges_total"] for p in closed)), "gross": float(sum(p["realized_gross"] for p in closed)),
           "largest_win": None, "largest_loss": None, "max_consecutive_losses": 0, "equity_curve": [], "avg_hold_min": None}
    if n == 0:
        return out
    wins, losses = nets[nets > 0], nets[nets < 0]
    out.update(win_rate=float(len(wins) / n), avg_win=float(wins.mean()) if len(wins) else 0.0,
               avg_loss=float(losses.mean()) if len(losses) else 0.0,
               profit_factor=float(wins.sum() / abs(losses.sum())) if len(losses) and abs(losses.sum()) > 0 else None,
               expectancy=float(nets.mean()), largest_win=float(nets.max()), largest_loss=float(nets.min()))
    if len(wins) and len(losses):
        out["payoff_ratio"] = float(wins.mean() / abs(losses.mean()))
    equity = float(acct["starting_capital"]) + np.cumsum(nets)
    peaks = np.maximum.accumulate(np.concatenate([[float(acct["starting_capital"])], equity]))[1:]
    dd = equity - peaks
    out["max_drawdown"] = float(dd.min())
    out["max_drawdown_pct"] = float(np.min(dd / peaks) * 100.0)
    streak = best = 0
    for x in nets:
        streak = streak + 1 if x < 0 else 0
        best = max(best, streak)
    out["max_consecutive_losses"] = best
    out["equity_curve"] = [{"t": p.get("closed_at"), "equity": float(e)} for p, e in zip(closed, equity)]
    by_day: Dict[str, float] = {}
    holds = []
    for p in closed:
        if p.get("closed_at"):
            day = datetime.fromisoformat(p["closed_at"].rstrip("Z")).replace(tzinfo=None)
            by_day[day.date().isoformat()] = by_day.get(day.date().isoformat(), 0.0) + float(p["realized_net"])
            if p.get("opened_at"):
                holds.append((day - datetime.fromisoformat(p["opened_at"].rstrip("Z"))).total_seconds() / 60.0)
    if len(by_day) >= 5:
        sorted_days = sorted(by_day.keys())
        eq_prev = float(acct["starting_capital"])
        daily_rets = []
        d0 = parse_date(sorted_days[0])
        d1 = parse_date(sorted_days[-1])
        if d0 and d1 and d1 >= d0:
            cur = d0
            while cur <= d1:
                if market_calendar.is_trading_day(cur):
                    pnl = by_day.get(cur.isoformat(), 0.0)
                    daily_rets.append(safe_div(pnl, max(eq_prev, 1.0), 0.0))
                    eq_prev += pnl
                cur = cur.fromordinal(cur.toordinal() + 1)
        arr = np.array(daily_rets, dtype=float)
        if len(arr) >= 5 and arr.std(ddof=1) > 0:
            out["sharpe"] = float(arr.mean() / arr.std(ddof=1) * math.sqrt(252))
    out["avg_hold_min"] = float(np.mean(holds)) if holds else None
    out["charges_pct_of_gross"] = safe_div(out["total_charges"], abs(out["gross"]), 0.0) * 100 if out["gross"] else None
    return out


def reset_account(username: str, starting_capital: Optional[float] = None) -> dict:
    with _lock:
        acct = account(username)
        cap = float(starting_capital or config_service.get("paper_starting_capital"))
        if cap < 10000 or cap > 1e9:
            raise ValueError("starting capital must be between Rs 10,000 and Rs 100 crore")
        dao.reset_paper_account(acct["id"], cap)
        return account(username)


def charges_preview(payload: dict) -> dict:
    """Round-trip cost and exact breakeven for a proposed trade (manual or live entry price)."""
    symbol = str(payload.get("symbol") or "NIFTY").upper()
    if symbol not in constants.TRADABLE_SYMBOLS:
        raise ValueError("unknown symbol")
    segment = str(payload.get("segment") or constants.SEGMENT_OPTIONS).upper()
    lots = int(finite(payload.get("lots"), 1) or 1)
    lot = config_service.lot_size(symbol)
    qty = max(1, lots) * lot
    entry = finite(payload.get("entry_price"), None)
    exit_px = finite(payload.get("exit_price"), None)
    exch = constants.SYMBOLS[symbol].get("fo_exchange", "NSE")
    if not entry or entry <= 0:
        raise ValueError("entry_price is required")
    be = breakeven_exit(entry, qty, exch, segment, str(payload.get("side") or "BUY").upper())
    rt = None
    if exit_px and exit_px > 0:
        rt = calculate_charges([(qty, entry)], [(qty, exit_px)], exch, segment) if str(payload.get("side") or "BUY").upper() == "BUY" \
            else calculate_charges([(qty, exit_px)], [(qty, entry)], exch, segment)
    return {"symbol": symbol, "qty": qty, "lot_size": lot, "exchange": exch, "breakeven": be, "round_trip": rt}
