"""SQLAlchemy models. Every table starts with constants.TABLE_PREFIX (qp_)."""
from datetime import datetime
from typing import Optional

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from data.db import Base
from util.json_util import loads
from util.time_util import iso_utc, utcnow

P = "qp_"


class User(Base):
    __tablename__ = P + "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="viewer")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "username": self.username, "role": self.role, "is_active": self.is_active,
                "created_at": iso_utc(self.created_at), "last_login_at": iso_utc(self.last_login_at)}


class UserPermission(Base):
    __tablename__ = P + "user_permissions"
    __table_args__ = (UniqueConstraint("user_id", "permission", name="uq_qp_user_perm"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey(P + "users.id", ondelete="CASCADE"), nullable=False, index=True)
    permission: Mapped[str] = mapped_column(String(64), nullable=False)


class ActivityLog(Base):
    __tablename__ = P + "activity_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False, default="anonymous", index=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    target: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="success")
    http_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "ts": iso_utc(self.ts), "username": self.username, "action": self.action,
                "target": self.target, "status": self.status, "http_status": self.http_status, "ip": self.ip,
                "details": loads(self.details_json, {})}


class JobRun(Base):
    __tablename__ = P + "job_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_uuid: Mapped[str] = mapped_column(String(36), nullable=False, unique=True, index=True)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="RUNNING", index=True)
    triggered_by: Mapped[str] = mapped_column(String(80), nullable=False, default="system")
    params_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    result_summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def to_dict(self) -> dict:
        return {"job_uuid": self.job_uuid, "job_type": self.job_type, "status": self.status,
                "triggered_by": self.triggered_by, "params": loads(self.params_json, {}),
                "result_summary": loads(self.result_summary_json, {}), "started_at": iso_utc(self.started_at),
                "finished_at": iso_utc(self.finished_at)}


class Setting(Base):
    __tablename__ = P + "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False, default="system")


class MarketSnapshot(Base):
    __tablename__ = P + "market_snapshots"
    __table_args__ = (Index("ix_qp_snap_sym_kind_ts", "symbol", "kind", "collected_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    fetched_by: Mapped[str] = mapped_column(String(80), nullable=False, default="system")

    def to_dict(self) -> dict:
        return {"symbol": self.symbol, "kind": self.kind, "provider": self.provider,
                "fallback_used": self.fallback_used, "payload": loads(self.payload_json, {}),
                "collected_at": iso_utc(self.collected_at), "fetched_by": self.fetched_by}


class Candle(Base):
    __tablename__ = P + "candles"
    __table_args__ = (UniqueConstraint("symbol", "interval", "ts", name="uq_qp_candle"),
                      Index("ix_qp_candle_sym_int_ts", "symbol", "interval", "ts"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="free")
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class AnalysisResult(Base):
    __tablename__ = P + "analysis_results"
    __table_args__ = (Index("ix_qp_analysis_sym_kind_ts", "symbol", "kind", "computed_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="free")
    job_uuid: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {"symbol": self.symbol, "kind": self.kind, "provider": self.provider, "job_uuid": self.job_uuid,
                "payload": loads(self.payload_json, {}), "computed_at": iso_utc(self.computed_at)}


class Prediction(Base):
    __tablename__ = P + "predictions"
    __table_args__ = (UniqueConstraint("symbol", "target_date", "model", name="uq_qp_prediction"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_date: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(32), nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    base_close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    predicted_gap_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    predicted_open: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sigma_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    p_up: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    p_flat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    p_down: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    label: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    used_gift: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    actual_open: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    actual_gap_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    abs_error_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    direction_hit: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "symbol": self.symbol, "target_date": self.target_date, "model": self.model,
                "predicted_at": iso_utc(self.predicted_at), "base_close": self.base_close,
                "predicted_gap_pct": self.predicted_gap_pct, "predicted_open": self.predicted_open,
                "sigma_pct": self.sigma_pct, "p_up": self.p_up, "p_flat": self.p_flat, "p_down": self.p_down,
                "label": self.label, "used_gift": self.used_gift, "actual_open": self.actual_open,
                "actual_gap_pct": self.actual_gap_pct, "abs_error_pct": self.abs_error_pct,
                "direction_hit": self.direction_hit, "resolved_at": iso_utc(self.resolved_at),
                "details": loads(self.details_json, {})}


class PaperAccount(Base):
    __tablename__ = P + "paper_accounts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    starting_capital: Mapped[float] = mapped_column(Float, nullable=False)
    cash: Mapped[float] = mapped_column(Float, nullable=False)
    realized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    charges_paid: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    reset_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "username": self.username, "starting_capital": self.starting_capital,
                "cash": self.cash, "realized_pnl": self.realized_pnl, "charges_paid": self.charges_paid,
                "created_at": iso_utc(self.created_at), "reset_at": iso_utc(self.reset_at)}


class PaperOrder(Base):
    __tablename__ = P + "paper_orders"
    __table_args__ = (Index("ix_qp_porder_acct_status", "account_id", "status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey(P + "paper_accounts.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    segment: Mapped[str] = mapped_column(String(10), nullable=False)
    option_type: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    strike: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    expiry: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    contract_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    exchange: Mapped[str] = mapped_column(String(8), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    order_type: Mapped[str] = mapped_column(String(8), nullable=False)
    lots: Mapped[int] = mapped_column(Integer, nullable=False)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    limit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    trigger_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price_mode: Mapped[str] = mapped_column(String(8), nullable=False, default="live")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")
    fill_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ref_ltp: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ref_bid: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ref_ask: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    slippage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    tag: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    position_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    triggered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    filled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "account_id": self.account_id, "symbol": self.symbol, "segment": self.segment,
                "option_type": self.option_type, "strike": self.strike, "expiry": self.expiry,
                "contract_key": self.contract_key, "exchange": self.exchange, "side": self.side,
                "order_type": self.order_type, "lots": self.lots, "lot_size": self.lot_size, "qty": self.qty,
                "limit_price": self.limit_price, "trigger_price": self.trigger_price, "price_mode": self.price_mode,
                "status": self.status, "fill_price": self.fill_price, "ref_ltp": self.ref_ltp,
                "ref_bid": self.ref_bid, "ref_ask": self.ref_ask, "slippage": self.slippage, "reason": self.reason,
                "tag": self.tag, "position_id": self.position_id, "created_at": iso_utc(self.created_at),
                "triggered_at": iso_utc(self.triggered_at), "filled_at": iso_utc(self.filled_at),
                "cancelled_at": iso_utc(self.cancelled_at)}


class PaperPosition(Base):
    __tablename__ = P + "paper_positions"
    __table_args__ = (Index("ix_qp_ppos_acct_status", "account_id", "status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey(P + "paper_accounts.id", ondelete="CASCADE"), nullable=False)
    contract_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    segment: Mapped[str] = mapped_column(String(10), nullable=False)
    option_type: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    strike: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    expiry: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    exchange: Mapped[str] = mapped_column(String(8), nullable=False)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False)
    net_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    buy_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    buy_value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sell_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sell_value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    orders_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    realized_gross: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    charges_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    realized_net: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="OPEN")
    last_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_price_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "account_id": self.account_id, "contract_key": self.contract_key,
                "symbol": self.symbol, "segment": self.segment, "option_type": self.option_type,
                "strike": self.strike, "expiry": self.expiry, "exchange": self.exchange, "lot_size": self.lot_size,
                "net_qty": self.net_qty, "avg_price": self.avg_price, "buy_qty": self.buy_qty,
                "buy_value": self.buy_value, "sell_qty": self.sell_qty, "sell_value": self.sell_value,
                "orders_count": self.orders_count, "realized_gross": self.realized_gross,
                "charges_total": self.charges_total, "realized_net": self.realized_net, "status": self.status,
                "last_price": self.last_price, "last_price_at": iso_utc(self.last_price_at),
                "opened_at": iso_utc(self.opened_at), "closed_at": iso_utc(self.closed_at)}


class PaperTrade(Base):
    __tablename__ = P + "paper_trades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey(P + "paper_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    position_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    contract_key: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    charges_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    charges_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    realized_gross: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    executed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "account_id": self.account_id, "order_id": self.order_id,
                "position_id": self.position_id, "contract_key": self.contract_key, "side": self.side,
                "qty": self.qty, "price": self.price, "value": self.value, "charges_total": self.charges_total,
                "charges": loads(self.charges_json, {}), "realized_gross": self.realized_gross,
                "executed_at": iso_utc(self.executed_at)}
