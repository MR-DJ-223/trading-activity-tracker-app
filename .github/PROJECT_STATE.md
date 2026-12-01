# Project state

| Feature | Status | Notes |
|---|---|---|
| Free data provider (NSE/BSE/Yahoo) | Done | Failover Dhan -> free -> snapshot; TTL cache with single-flight |
| DhanHQ provider (read-only) | Done, untested live | Quotes, intraday/daily candles, expiries, option chain, profile; masked errors |
| Provider switch (topbar + Config) | Done | Latency badge, LIVE source pill, fallback indicator |
| Opening-gap model + GIFT fusion | Done | Walk-forward OOS metrics, Birge widening, sentiment overlay |
| Prediction journal / track record | Done | Pre-open forecasts graded at the 09:15 open |
| Confluence S/R + touch probabilities | Done | Pivots (D/W/M), CPR, profile, KDE, OI walls, max pain, gamma flip |
| 4-step pipeline | Done | Exact breakeven via calculate_charges |
| 7 algos + consensus + calibration | Done | Manual or adaptive weights |
| Options analytics | Done | Greeks, IV smile, GEX, parity forward, OI build-up |
| Volatility / regime / next-session models | Done | GARCH, 5 RV estimators, Hurst, VR, Kalman, HMM, logistic |
| Paper trading | Done | MARKET/LIMIT/SL-M/SL, slippage + depth impact, exact charges, MTM, analytics |
| Auth, roles, permissions, audit log | Done | Localhost first-run setup, CSRF on all session writes, API key |
| Cross-platform launch | Done | run.py / setup_env.py / run_local.ps1 / run_local.sh / Dockerfile |

## API (all JSON, `/api/v1`)

| Method & path | Permission |
|---|---|
| GET `market/status`, `market/live`, `market/overview`, `market/analysis/<sym>`, `market/opening`, `market/sentiment`, `market/chain/<sym>` | market.view |
| POST `market/refresh`; GET `market/jobs/<uuid>` | market.refresh / market.view |
| GET/PUT `config`; GET/POST `config/provider`; POST/DELETE `config/dhan`; POST `config/dhan/test`; GET `config/health` | config.view / config.manage |
| GET `paper/portfolio`, `paper/performance`, `paper/orders`, `paper/trades`, `paper/positions`, `paper/quote`; POST `paper/charges` | market.view |
| POST `paper/orders`; PATCH/DELETE `paper/orders/<id>`; POST `paper/positions/<id>/close` | paper.trade |
| POST `paper/reset` (body `confirm: "RESET"`) | paper.manage |
| `admin/users` CRUD, `admin/users/<id>/permissions`, `admin/users/<id>/password`; POST `account/password` | admin.users / logged in |
| GET `activity` (`format=csv`) | admin.activity |

## Tables (`qp_`)
users, user_permissions, activity_log, job_runs, settings, market_snapshots, candles, analysis_results,
predictions, paper_accounts, paper_orders, paper_positions, paper_trades.

## Ideas / next steps
- Dhan WebSocket live feed for tick-level MTM and order matching.
- SENSEX options from an alternative free source when BSE blocks.
- Walk-forward calibration of the next-session ensemble on a few years of stored predictions.
