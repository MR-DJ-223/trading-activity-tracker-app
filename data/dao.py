"""All database queries. Always session_scope(), always plain dicts out (never ORM objects)."""
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import delete, func, select, update

from data.db import get_engine, session_scope
from data.models import (ActivityLog, AnalysisResult, Candle, JobRun, MarketSnapshot, PaperAccount, PaperOrder,
                         PaperPosition, PaperTrade, Prediction, Setting, User, UserPermission)
from util.json_util import dumps, loads
from util.time_util import utcnow

# ----------------------------------------------------------------------------- users


def count_users() -> int:
    with session_scope() as s:
        return int(s.scalar(select(func.count(User.id))) or 0)


def get_user_by_username(username: str, with_hash: bool = False) -> Optional[dict]:
    with session_scope() as s:
        u = s.execute(select(User).where(func.lower(User.username) == (username or "").lower())).scalar_one_or_none()
        if not u:
            return None
        d = u.to_dict()
        if with_hash:
            d["password_hash"] = u.password_hash
        return d


def get_user_by_id(user_id: int) -> Optional[dict]:
    with session_scope() as s:
        u = s.get(User, user_id)
        return u.to_dict() if u else None


def list_users() -> List[dict]:
    with session_scope() as s:
        users = s.execute(select(User).order_by(User.username)).scalars().all()
        perms = s.execute(select(UserPermission)).scalars().all()
        by_user: Dict[int, List[str]] = {}
        for p in perms:
            by_user.setdefault(p.user_id, []).append(p.permission)
        out = []
        for u in users:
            d = u.to_dict()
            d["permissions"] = sorted(by_user.get(u.id, []))
            out.append(d)
        return out


def create_user(username: str, password_hash: str, role: str, permissions: Iterable[str]) -> dict:
    with session_scope() as s:
        u = User(username=username, password_hash=password_hash, role=role, is_active=True)
        s.add(u)
        s.flush()
        for p in sorted(set(permissions)):
            s.add(UserPermission(user_id=u.id, permission=p))
        return u.to_dict()


def update_user(user_id: int, role: Optional[str] = None, is_active: Optional[bool] = None) -> Optional[dict]:
    with session_scope() as s:
        u = s.get(User, user_id)
        if not u:
            return None
        if role is not None:
            u.role = role
        if is_active is not None:
            u.is_active = bool(is_active)
        return u.to_dict()


def set_user_password(user_id: int, password_hash: str) -> bool:
    with session_scope() as s:
        u = s.get(User, user_id)
        if not u:
            return False
        u.password_hash = password_hash
        return True


def delete_user(user_id: int) -> bool:
    with session_scope() as s:
        u = s.get(User, user_id)
        if not u:
            return False
        s.execute(delete(UserPermission).where(UserPermission.user_id == user_id))
        s.delete(u)
        return True


def get_user_permissions(user_id: int) -> List[str]:
    with session_scope() as s:
        return sorted(s.execute(select(UserPermission.permission).where(UserPermission.user_id == user_id)).scalars().all())


def set_user_permissions(user_id: int, permissions: Iterable[str]) -> List[str]:
    perms = sorted(set(permissions))
    with session_scope() as s:
        s.execute(delete(UserPermission).where(UserPermission.user_id == user_id))
        for p in perms:
            s.add(UserPermission(user_id=user_id, permission=p))
    return perms


def touch_last_login(user_id: int) -> None:
    with session_scope() as s:
        s.execute(update(User).where(User.id == user_id).values(last_login_at=utcnow()))


# ----------------------------------------------------------------------------- activity


def add_activity(username: str, action: str, target: Optional[str], status: str, http_status: Optional[int],
                 ip: Optional[str], details: Optional[dict]) -> None:
    with session_scope() as s:
        s.add(ActivityLog(username=(username or "anonymous")[:80], action=action[:80],
                          target=(target or None) and str(target)[:255], status=status[:20], http_status=http_status,
                          ip=(ip or "")[:64], details_json=dumps(details or {})[:20000]))


def list_activity(offset: int = 0, limit: int = 100, username: Optional[str] = None,
                  action: Optional[str] = None) -> dict:
    with session_scope() as s:
        q = select(ActivityLog)
        cq = select(func.count(ActivityLog.id))
        if username:
            q = q.where(ActivityLog.username == username)
            cq = cq.where(ActivityLog.username == username)
        if action:
            q = q.where(ActivityLog.action.like(action + "%"))
            cq = cq.where(ActivityLog.action.like(action + "%"))
        total = int(s.scalar(cq) or 0)
        rows = s.execute(q.order_by(ActivityLog.id.desc()).offset(offset).limit(limit)).scalars().all()
        return {"total": total, "offset": offset, "items": [r.to_dict() for r in rows]}


# ----------------------------------------------------------------------------- jobs


def create_job(job_uuid: str, job_type: str, triggered_by: str, params: Optional[dict] = None) -> dict:
    with session_scope() as s:
        j = JobRun(job_uuid=job_uuid, job_type=job_type, status="RUNNING", triggered_by=triggered_by,
                   params_json=dumps(params or {}))
        s.add(j)
        s.flush()
        return j.to_dict()


def update_job(job_uuid: str, status: str, result_summary: Optional[dict] = None) -> None:
    with session_scope() as s:
        j = s.execute(select(JobRun).where(JobRun.job_uuid == job_uuid)).scalar_one_or_none()
        if not j:
            return
        j.status = status
        if result_summary is not None:
            j.result_summary_json = dumps(result_summary)[:200000]
        if status != "RUNNING":
            j.finished_at = utcnow()


def get_job(job_uuid: str) -> Optional[dict]:
    with session_scope() as s:
        j = s.execute(select(JobRun).where(JobRun.job_uuid == job_uuid)).scalar_one_or_none()
        return j.to_dict() if j else None


def list_jobs(job_type: Optional[str] = None, limit: int = 20) -> List[dict]:
    with session_scope() as s:
        q = select(JobRun)
        if job_type:
            q = q.where(JobRun.job_type == job_type)
        return [j.to_dict() for j in s.execute(q.order_by(JobRun.id.desc()).limit(limit)).scalars().all()]


def mark_running_jobs_interrupted() -> int:
    with session_scope() as s:
        res = s.execute(update(JobRun).where(JobRun.status == "RUNNING")
                        .values(status="INTERRUPTED", finished_at=utcnow()))
        return int(res.rowcount or 0)


# ----------------------------------------------------------------------------- settings


def get_all_settings() -> Dict[str, Any]:
    with session_scope() as s:
        return {r.key: loads(r.value_json) for r in s.execute(select(Setting)).scalars().all()}


def upsert_settings(values: Dict[str, Any], updated_by: str) -> None:
    with session_scope() as s:
        for key, value in values.items():
            row = s.get(Setting, key)
            if row is None:
                s.add(Setting(key=key, value_json=dumps(value), updated_by=updated_by[:80]))
            else:
                row.value_json = dumps(value)
                row.updated_by = updated_by[:80]
                row.updated_at = utcnow()


def settings_version() -> Optional[str]:
    with session_scope() as s:
        ts = s.scalar(select(func.max(Setting.updated_at)))
        n = s.scalar(select(func.count(Setting.key)))
        return "%s|%s" % (ts, n)


# ----------------------------------------------------------------------------- snapshots


def add_snapshot(symbol: str, kind: str, provider: str, payload: dict, fallback_used: bool = False,
                 fetched_by: str = "system") -> None:
    with session_scope() as s:
        s.add(MarketSnapshot(symbol=symbol, kind=kind, provider=provider, fallback_used=bool(fallback_used),
                             payload_json=dumps(payload), fetched_by=fetched_by[:80]))


def latest_snapshot(symbol: str, kind: str) -> Optional[dict]:
    with session_scope() as s:
        r = s.execute(select(MarketSnapshot).where(MarketSnapshot.symbol == symbol, MarketSnapshot.kind == kind)
                      .order_by(MarketSnapshot.collected_at.desc()).limit(1)).scalar_one_or_none()
        return r.to_dict() if r else None


def prune_snapshots(older_than_days: int = 7) -> int:
    cutoff = utcnow() - timedelta(days=older_than_days)
    with session_scope() as s:
        res = s.execute(delete(MarketSnapshot).where(MarketSnapshot.collected_at < cutoff))
        return int(res.rowcount or 0)


# ----------------------------------------------------------------------------- candles


def upsert_candles(symbol: str, interval: str, rows: List[dict], provider: str) -> int:
    """rows: {ts (naive UTC datetime), open, high, low, close, volume}. Scoped: never deletes."""
    if not rows:
        return 0
    engine = get_engine()
    dialect = engine.dialect.name
    now = utcnow()
    payload = [{"symbol": symbol, "interval": interval, "ts": r["ts"], "open": float(r["open"]),
                "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]),
                "volume": float(r.get("volume") or 0.0), "provider": provider, "updated_at": now} for r in rows]
    if dialect in ("sqlite", "postgresql"):
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as dialect_insert
        else:
            from sqlalchemy.dialects.postgresql import insert as dialect_insert
        with session_scope() as s:
            for i in range(0, len(payload), 80):
                chunk = payload[i:i + 80]
                stmt = dialect_insert(Candle).values(chunk)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["symbol", "interval", "ts"],
                    set_={k: getattr(stmt.excluded, k) for k in ("open", "high", "low", "close", "volume", "provider", "updated_at")})
                s.execute(stmt)
        return len(payload)
    with session_scope() as s:  # generic fallback
        for r in payload:
            existing = s.execute(select(Candle).where(Candle.symbol == symbol, Candle.interval == interval,
                                                      Candle.ts == r["ts"])).scalar_one_or_none()
            if existing:
                for k in ("open", "high", "low", "close", "volume", "provider", "updated_at"):
                    setattr(existing, k, r[k])
            else:
                s.add(Candle(**r))
    return len(payload)


def load_candles(symbol: str, interval: str, since: Optional[datetime] = None, limit: Optional[int] = None) -> List[dict]:
    with session_scope() as s:
        q = select(Candle.ts, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume).where(
            Candle.symbol == symbol, Candle.interval == interval)
        if since is not None:
            q = q.where(Candle.ts >= since)
        if limit:
            q = q.order_by(Candle.ts.desc()).limit(limit)
            rows = list(reversed(s.execute(q).all()))
        else:
            rows = s.execute(q.order_by(Candle.ts)).all()
        return [{"ts": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5]} for r in rows]


def last_candle_ts(symbol: str, interval: str) -> Optional[datetime]:
    with session_scope() as s:
        return s.scalar(select(func.max(Candle.ts)).where(Candle.symbol == symbol, Candle.interval == interval))


def prune_candles(interval: str, older_than_days: int) -> int:
    cutoff = utcnow() - timedelta(days=older_than_days)
    with session_scope() as s:
        res = s.execute(delete(Candle).where(Candle.interval == interval, Candle.ts < cutoff))
        return int(res.rowcount or 0)


# ----------------------------------------------------------------------------- analysis


def save_analysis(symbol: str, kind: str, payload: dict, provider: str, job_uuid: Optional[str]) -> None:
    with session_scope() as s:
        s.add(AnalysisResult(symbol=symbol, kind=kind, provider=provider, job_uuid=job_uuid, payload_json=dumps(payload)))


def latest_analysis(symbol: str, kind: str) -> Optional[dict]:
    with session_scope() as s:
        r = s.execute(select(AnalysisResult).where(AnalysisResult.symbol == symbol, AnalysisResult.kind == kind)
                      .order_by(AnalysisResult.computed_at.desc(), AnalysisResult.id.desc()).limit(1)).scalar_one_or_none()
        return r.to_dict() if r else None


def prune_analysis(keep_per_key: int = 20) -> int:
    removed = 0
    with session_scope() as s:
        keys = s.execute(select(AnalysisResult.symbol, AnalysisResult.kind).distinct()).all()
        for sym, kind in keys:
            ids = s.execute(select(AnalysisResult.id).where(AnalysisResult.symbol == sym, AnalysisResult.kind == kind)
                            .order_by(AnalysisResult.id.desc()).offset(keep_per_key)).scalars().all()
            if ids:
                res = s.execute(delete(AnalysisResult).where(AnalysisResult.id.in_(ids[:900])))
                removed += int(res.rowcount or 0)
    return removed


# ----------------------------------------------------------------------------- predictions


def upsert_prediction(symbol: str, target_date: str, model: str, values: dict) -> dict:
    with session_scope() as s:
        p = s.execute(select(Prediction).where(Prediction.symbol == symbol, Prediction.target_date == target_date,
                                               Prediction.model == model)).scalar_one_or_none()
        if p is None:
            p = Prediction(symbol=symbol, target_date=target_date, model=model)
            s.add(p)
        if p.resolved_at is not None:  # never rewrite a graded prediction
            return p.to_dict()
        for k, v in values.items():
            if k == "details":
                p.details_json = dumps(v)
            elif hasattr(p, k):
                setattr(p, k, v)
        p.predicted_at = utcnow()
        s.flush()
        return p.to_dict()


def unresolved_predictions(max_target_date: str) -> List[dict]:
    with session_scope() as s:
        rows = s.execute(select(Prediction).where(Prediction.resolved_at.is_(None),
                                                  Prediction.target_date <= max_target_date)).scalars().all()
        return [r.to_dict() for r in rows]


def resolve_prediction(pred_id: int, actual_open: float, actual_gap_pct: float, abs_error_pct: float,
                       direction_hit: Optional[bool]) -> None:
    with session_scope() as s:
        p = s.get(Prediction, pred_id)
        if p is None or p.resolved_at is not None:
            return
        p.actual_open, p.actual_gap_pct, p.abs_error_pct = actual_open, actual_gap_pct, abs_error_pct
        p.direction_hit = direction_hit
        p.resolved_at = utcnow()


def list_predictions(symbol: Optional[str] = None, model: Optional[str] = None, limit: int = 60) -> List[dict]:
    with session_scope() as s:
        q = select(Prediction)
        if symbol:
            q = q.where(Prediction.symbol == symbol)
        if model:
            q = q.where(Prediction.model == model)
        return [r.to_dict() for r in s.execute(q.order_by(Prediction.target_date.desc()).limit(limit)).scalars().all()]


# ----------------------------------------------------------------------------- paper trading


def get_paper_account(username: str) -> Optional[dict]:
    with session_scope() as s:
        a = s.execute(select(PaperAccount).where(PaperAccount.username == username)).scalar_one_or_none()
        return a.to_dict() if a else None


def create_paper_account(username: str, starting_capital: float) -> dict:
    with session_scope() as s:
        a = PaperAccount(username=username, starting_capital=starting_capital, cash=starting_capital)
        s.add(a)
        s.flush()
        return a.to_dict()


def reset_paper_account(account_id: int, starting_capital: float) -> None:
    with session_scope() as s:
        s.execute(delete(PaperTrade).where(PaperTrade.account_id == account_id))
        s.execute(delete(PaperOrder).where(PaperOrder.account_id == account_id))
        s.execute(delete(PaperPosition).where(PaperPosition.account_id == account_id))
        a = s.get(PaperAccount, account_id)
        if a:
            a.starting_capital = starting_capital
            a.cash = starting_capital
            a.realized_pnl = 0.0
            a.charges_paid = 0.0
            a.reset_at = utcnow()


def create_paper_order(values: dict) -> dict:
    with session_scope() as s:
        o = PaperOrder(**values)
        s.add(o)
        s.flush()
        return o.to_dict()


def update_paper_order(order_id: int, values: dict) -> Optional[dict]:
    with session_scope() as s:
        o = s.get(PaperOrder, order_id)
        if not o:
            return None
        for k, v in values.items():
            setattr(o, k, v)
        return o.to_dict()


def get_paper_order(order_id: int) -> Optional[dict]:
    with session_scope() as s:
        o = s.get(PaperOrder, order_id)
        return o.to_dict() if o else None


def list_paper_orders(account_id: int, statuses: Optional[List[str]] = None, offset: int = 0, limit: int = 100) -> dict:
    with session_scope() as s:
        q = select(PaperOrder).where(PaperOrder.account_id == account_id)
        cq = select(func.count(PaperOrder.id)).where(PaperOrder.account_id == account_id)
        if statuses:
            q = q.where(PaperOrder.status.in_(statuses))
            cq = cq.where(PaperOrder.status.in_(statuses))
        total = int(s.scalar(cq) or 0)
        rows = s.execute(q.order_by(PaperOrder.id.desc()).offset(offset).limit(limit)).scalars().all()
        return {"total": total, "offset": offset, "items": [r.to_dict() for r in rows]}


def pending_paper_orders() -> List[dict]:
    with session_scope() as s:
        rows = s.execute(select(PaperOrder).where(PaperOrder.status.in_(["OPEN", "TRIGGER_PENDING"]))
                         .order_by(PaperOrder.id)).scalars().all()
        return [r.to_dict() for r in rows]


def get_open_position(account_id: int, contract_key: str) -> Optional[dict]:
    with session_scope() as s:
        p = s.execute(select(PaperPosition).where(PaperPosition.account_id == account_id,
                                                  PaperPosition.contract_key == contract_key,
                                                  PaperPosition.status == "OPEN")).scalar_one_or_none()
        return p.to_dict() if p else None


def get_paper_position(position_id: int) -> Optional[dict]:
    with session_scope() as s:
        p = s.get(PaperPosition, position_id)
        return p.to_dict() if p else None


def list_paper_positions(account_id: int, status: Optional[str] = None, limit: int = 500) -> List[dict]:
    with session_scope() as s:
        q = select(PaperPosition).where(PaperPosition.account_id == account_id)
        if status:
            q = q.where(PaperPosition.status == status)
        return [r.to_dict() for r in s.execute(q.order_by(PaperPosition.id.desc()).limit(limit)).scalars().all()]


def update_position_marks(marks: Dict[int, float]) -> None:
    if not marks:
        return
    now = utcnow()
    with session_scope() as s:
        for pid, price in marks.items():
            s.execute(update(PaperPosition).where(PaperPosition.id == pid).values(last_price=price, last_price_at=now))


def commit_paper_fill(order_id: int, order_values: dict, position_id: Optional[int], position_values: dict,
                      trade_values: dict, account_id: int, cash_delta: float, realized_delta: float,
                      charges_delta: float) -> dict:
    """One transaction: position upsert + order fill + trade ledger row + account cash."""
    with session_scope() as s:
        if position_id is None:
            pos = PaperPosition(account_id=account_id, **position_values)
            s.add(pos)
            s.flush()
        else:
            pos = s.get(PaperPosition, position_id)
            for k, v in position_values.items():
                setattr(pos, k, v)
        o = s.get(PaperOrder, order_id)
        for k, v in order_values.items():
            setattr(o, k, v)
        o.position_id = pos.id
        t = PaperTrade(account_id=account_id, order_id=order_id, position_id=pos.id, **trade_values)
        s.add(t)
        a = s.get(PaperAccount, account_id)
        a.cash = float(a.cash) + cash_delta
        a.realized_pnl = float(a.realized_pnl) + realized_delta
        a.charges_paid = float(a.charges_paid) + charges_delta
        s.flush()
        return {"order": o.to_dict(), "position": pos.to_dict(), "trade": t.to_dict(), "account": a.to_dict()}


def all_open_paper_positions() -> List[dict]:
    with session_scope() as s:
        rows = s.execute(select(PaperPosition).where(PaperPosition.status == "OPEN")).scalars().all()
        return [r.to_dict() for r in rows]


def get_paper_account_by_id(account_id: int) -> Optional[dict]:
    with session_scope() as s:
        a = s.get(PaperAccount, account_id)
        return a.to_dict() if a else None


def list_paper_trades(account_id: int, offset: int = 0, limit: int = 200) -> dict:
    with session_scope() as s:
        total = int(s.scalar(select(func.count(PaperTrade.id)).where(PaperTrade.account_id == account_id)) or 0)
        rows = s.execute(select(PaperTrade).where(PaperTrade.account_id == account_id)
                         .order_by(PaperTrade.id.desc()).offset(offset).limit(limit)).scalars().all()
        return {"total": total, "offset": offset, "items": [r.to_dict() for r in rows]}
