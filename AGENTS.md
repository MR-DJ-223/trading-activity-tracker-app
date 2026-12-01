# AGENTS.md - QuantPulse India

Rules for any AI assistant or developer working in this repository. The generic architecture guide is
[app_blueprint.md](app_blueprint.md); this file fills in its section 1 and records the project-specific
rules. Read [.github/AGENT_HANDOFF.md](.github/AGENT_HANDOFF.md) and
[.github/PROJECT_STATE.md](.github/PROJECT_STATE.md) before changing code.

## 1. App definition

```yaml
app_name:        QuantPulse India                 # common/constants.py APP_NAME
app_slug:        quantpulse-india
table_prefix:    qp_                              # every table starts with qp_
port:            8600
purpose:         Quant analytics for NIFTY / SENSEX / BANKNIFTY / FINNIFTY - opening-gap probabilities,
                 confluence levels, 7-algo consensus, options analytics - plus realistic paper trading.
python:          3.10+ (developed and tested on 3.12; scripts/check_py_compat.py enforces the 3.10 syntax floor)
services:
  - name: market_data       purpose: quotes/candles/chains with Dhan -> free -> snapshot failover   writes_external: no
  - name: sentiment         purpose: GIFT Nifty, NSE futures, FII/DII, participant OI, global cues   writes_external: no
  - name: quant_engine      purpose: levels, volatility, regime, options analytics, 4-step, 7 algos writes_external: no
  - name: opening_bias      purpose: walk-forward gap regression + GIFT fusion + journal            writes_external: no
  - name: paper_trading     purpose: simulated fills, exact charges, ledger, performance             writes_external: no
integrations:    NSE public JSON, BSE public API, Yahoo Finance chart API (+ yfinance), DhanHQ v2 (read-only)
permissions:     market.view, market.refresh, paper.trade, paper.manage, config.view, config.manage,
                 admin.users, admin.activity
roles:           admin (all), operator (view + refresh + paper trade/manage + config view), viewer (view)
runtime:         laptop / VM (.env + SQLite in data/)  |  pod (RUNTIME_MODE=pod, Vault files, PostgreSQL)
database:        SQLite locally (data/quantpulse.db), PostgreSQL via DATABASE_URL
```

## 2. Layer map

```
entrypoint.py -> agent/agent.py (background loop: paper matcher, auto square-off, optional auto-refresh,
                 housekeeping; then waitress/werkzeug serving Flask)
controllers/  market_api, paper_api, config_api, admin_users_api, activity_api, auth_ui, dashboard_ui, health
service/      market_data_service, sentiment_service, refresh_service (single-flight job), quant_engine,
              analysis_4step_service, algo_predictor_service, opening_bias_service, prediction_journal_service,
              paper_trading_service, config_service, market_calendar, auth/user/bootstrap services
service/quant pure maths: core, indicators, levels, options_math, probability, volatility, regime, stats_models
clients/      nse_client, bse_client, yahoo_client, free_market_client, dhan_client, global_sentiment_client
data/         db.py (engine, session_scope, additive migrations), models.py (qp_* tables), dao.py (dicts only)
```

Dependency rule: `controllers -> service -> (clients | dao)`; `service/quant` is pure (no I/O); nothing
imports from `controllers`.

## 3. Project rules

1. **No hardcoded paths.** Use `util/paths.py` (`project_root()`, `data_dir()`, `env_file()`). The app must
   run from any clone location on Windows, macOS and Linux.
2. **Secrets** (`DHAN_ACCESS_TOKEN`, `SECRET_KEY`, `API_KEY`, DB URL) are read only through
   `read_vault_secret_or_environment_variable`. They are never logged, never stored in the DB, and never
   returned unmasked. The Config page writes Dhan credentials to the git-ignored `.env`.
3. **Read-only broker integration.** `DhanClient` must never gain order placement, modification or
   cancellation methods. Paper trading is fully internal.
4. **No look-ahead in models.** Any new feature in the gap model must be known before 09:15 IST on the
   target day. Add an alignment test like `tests/test_opening_bias.py::TestTimezoneAlignment`.
5. **Honest numbers.** Every predictive model shows its out-of-sample metrics. Unvalidated components
   keep small, capped weights. Do not present a heuristic as a probability without calibration.
6. **Freshness is visible.** Anything fetched stores `collected_at`, and the UI shows the source and age.
   Failed refreshes never delete previous results.
7. **Frontend.** Jinja templates extend `base.html`. All styling lives in `static/css/portal.css` (dark and
   light themes). Page JS is one IIFE using `window.AAP`. Charts use `window.QPCharts`. No CDN, no build
   step, no inline scripts (strict CSP). Interpolated data always goes through `AAP.esc` or `textContent`.
8. **Static MIME types are pinned** in `util/flask_util.py`, because the Windows registry often maps `.js`
   to `text/plain`, which breaks every page under `nosniff`. Keep it.

## 4. Verify before "done"

```bash
python -B -m unittest discover -s tests       # 128 tests, offline (network blocked in tests)
python scripts/check_py_compat.py             # syntax valid on Python 3.10
python scripts/check_js.py                    # node --check + tokenizer
python -m pyflakes agent clients common controllers data security service threads util tests
python scripts/smoke_live.py                  # optional, needs internet
```
Then start `python run.py`, press Refresh, and check the pages in both themes. Report anything not verified.
