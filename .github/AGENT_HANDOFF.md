# Agent handoff log

## 2026-12-02 - v1.0.0 initial build

Built QuantPulse India end-to-end, following app_blueprint.md and the requirements in main_task.md,
ai_instructions.md and service_details_intructions.md.

**Research done before coding (live-probed from Windows 11, 2 Dec 2026):**
- NSE: `allIndices`, `marketStatus` (includes GIFT Nifty), `option-chain-contract-info` and `option-chain-v3`
  (the old `option-chain-indices` returns 404), `liveEquity-derivatives?index=nse50_fut` (NIFTY futures,
  used as the GIFT reference), `fiidiiTradeReact`, `holiday-master`, and the archives participant-OI CSV.
  NSE needs a cookie warm-up; calls are serialised and spaced 0.35 s apart.
- BSE: `GetSensexData` works. `DerivOptionChain_IV` returns empty or 403 to bots, so it is best effort;
  Dhan is the reliable SENSEX options source.
- Yahoo chart API works for indices and global cues. **Its daily series lagged one session**, so
  `reconcile_daily` patches the last bar from the exchange quote.
- Budget 2026 STT (effective 1 Apr 2026): options 0.15% of sell premium, futures 0.05%. These match the
  spec benchmark.
- Parity forward (26,070) matched NSE NIFTY Dec futures (26,066), so the futures premium was real carry,
  not an artefact.

**Decisions:**
- Name and prefix follow ai_instructions.md (QuantPulse India, `qp_`). The service details
  (4-step, 7 algos, charges) follow service_details_intructions.md.
- Python 3.10+ with requirement ranges (laptops have different Pythons). The blueprint's `check_py39.py`
  became `check_py_compat.py` with a 3.10 floor, per the user's "latest suitable Python" request.
- First admin via a localhost-only setup page (or `BOOTSTRAP_ADMIN_*`), so a fresh laptop needs no env editing.
- `setup_env.py` and `run.py` give a one-command start on any OS. Named `setup_env.py` instead of
  `config.py` to avoid confusion with app configuration.
- The blueprint's block-rules / Tier-0 / execution-switch section does not apply: nothing writes to an
  external system.

**Bugs found during verification and fixed:**
- Windows served `.js` as `text/plain`, so browsers blocked every script. The MIME types are now pinned.
- The gap model's GIFT reference was upgraded to the same-expiry NSE future, and Birge-ratio widening
  was added when the sources disagree.
- Confluence single-linkage chaining produced one giant zone. Zone width is now capped and strength uses
  an absolute scale.
- The Kalman trend dominated the next-session ensemble. Its influence is now capped and the labels are stricter.

**Numbers seen (2 Dec 2026, 01:30 IST):** first full refresh 23.6 s, 0 errors. Gap regression
out-of-sample R² 0.357, direction hit-rate 76.3% (754 non-flat opens), Brier 0.183. GIFT vs NSE futures
was -203.5 pts, so the fused NIFTY forecast was -0.53% ± 0.45% (Birge 2.54). 7-algo calibration over
60 sessions: SELL bucket 56.6% (n = 1,158) against a 50.1% base rate.

**Not verified:** a live session during market hours (built and tested after the close, so intraday
order matching was exercised with mocks only); Dhan endpoints against a real account (no credentials
available, parsing tested with documented response shapes); macOS and Linux runs (code is path-portable
and stdlib-based, but only Windows was executed).
