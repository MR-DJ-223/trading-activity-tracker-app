/* Paper trading: ticket, chain, portfolio, orders, ledger, performance. */
(() => {
    'use strict';
    const A = window.AAP;
    const C = window.QPCharts;
    const { esc, fmtNum, fmtPct, fmtSigned, fmtInr, fmtInt, fmtCompact, qs, qsa, api } = A;
    const cfg = A.config;
    const st = { symbol: new URLSearchParams(location.search).get('symbol') || 'NIFTY', segment: 'OPTIDX', opt: 'CE', side: 'BUY', mode: 'live', chain: null, ordFilter: 'OPEN,TRIGGER_PENDING' };
    if ((cfg.tradable || []).indexOf(st.symbol) < 0) st.symbol = 'NIFTY';

    function segInit(id, key, cb) {
        qsa('#' + id + ' button').forEach((b) => b.addEventListener('click', () => {
            qsa('#' + id + ' button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
            st[key] = b.dataset.v;
            if (cb) cb();
        }));
    }
    function segSet(id, value) { qsa('#' + id + ' button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.v === value))); }

    function contractLabel(o) {
        if (o.segment === 'FUTIDX') return o.symbol + ' ' + A.fmtDay(o.expiry) + ' FUT';
        return o.symbol + ' ' + A.fmtDay(o.expiry) + ' ' + fmtInt(o.strike) + ' ' + (o.option_type || '');
    }

    // ---------------------------------------------------------------- ticket
    function lot() { return (cfg.lotSizes || {})[st.symbol] || 1; }
    function selectedRow() {
        if (!st.chain || !st.chain.available) return null;
        const k = parseFloat(qs('#tk-strike').value);
        return st.chain.strikes.find((r) => r.strike === k) || null;
    }
    function selectedLeg() {
        const r = selectedRow();
        return r ? r[st.opt === 'CE' ? 'ce' : 'pe'] : null;
    }
    function refPrice() {
        if (st.mode === 'manual') return parseFloat(qs('#tk-manual').value) || null;
        const t = qs('#tk-type').value;
        if (t === 'LIMIT' || t === 'SL') return parseFloat(qs('#tk-limit').value) || null;
        if (st.segment === 'FUTIDX') return st.chain && st.chain.forward ? st.chain.forward : null;
        const leg = selectedLeg();
        if (!leg) return null;
        return st.side === 'BUY' ? (leg.ask || leg.ltp) : (leg.bid || leg.ltp);
    }
    function updateTicketUi() {
        qsa('.opt-only').forEach((e) => e.classList.toggle('hidden', st.segment !== 'OPTIDX'));
        const t = qs('#tk-type').value;
        qs('#f-limit').classList.toggle('hidden', !(t === 'LIMIT' || t === 'SL'));
        qs('#f-trigger').classList.toggle('hidden', !(t === 'SL-M' || t === 'SL'));
        qs('#f-manual').classList.toggle('hidden', !(st.mode === 'manual' && t === 'MARKET'));
        qs('#tk-lot').textContent = 'lot ' + lot() + ' · qty ' + (lot() * (parseInt(qs('#tk-lots').value, 10) || 0));
        const btn = qs('#tk-submit');
        btn.className = 'btn w-full ' + (st.side === 'BUY' ? 'btn-buy' : 'btn-sell');
        const lots = parseInt(qs('#tk-lots').value, 10) || 0;
        const strike = qs('#tk-strike').value;
        btn.textContent = st.side + ' ' + lots + ' × ' + st.symbol + ' ' + (st.segment === 'FUTIDX' ? 'FUT' : (fmtInt(strike) + ' ' + st.opt)) + ' · ' + t;
        const leg = selectedLeg();
        const q = qs('#tk-quote');
        if (st.segment === 'FUTIDX') {
            q.innerHTML = st.chain && st.chain.forward ? 'Synthetic future (put-call parity forward): <b>' + fmtNum(st.chain.forward, 2) + '</b>' : 'Forward price unavailable - use manual mode.';
        } else if (leg) {
            q.innerHTML = 'Bid <b>' + fmtNum(leg.bid) + '</b> × ' + fmtInt(leg.bid_qty) + ' &nbsp;·&nbsp; Ask <b>' + fmtNum(leg.ask) + '</b> × ' + fmtInt(leg.ask_qty) +
                ' &nbsp;·&nbsp; LTP <b>' + fmtNum(leg.ltp) + '</b> &nbsp;·&nbsp; IV ' + fmtNum(leg.iv, 1) + '% <span class="faint">(' + esc(st.chain.timestamp || '') + ')</span>';
        } else {
            q.textContent = st.chain && !st.chain.available ? (st.chain.note || 'Chain unavailable - use manual mode.') : 'Select a contract to see its live quote.';
        }
        previewCost();
    }
    const previewCost = A.debounce(async () => {
        const px = refPrice();
        const box = qs('#tk-cost');
        const lots = parseInt(qs('#tk-lots').value, 10) || 0;
        if (!px || lots < 1) { box.textContent = 'Enter a price to preview charges and breakeven.'; return; }
        try {
            const r = await api('/api/v1/paper/charges', { method: 'POST', quiet: true, body: { symbol: st.symbol, segment: st.segment, lots, entry_price: px, side: st.side } });
            const be = r.breakeven || {};
            const ch = be.charges || {};
            box.innerHTML = 'Qty <b>' + fmtInt(r.qty) + '</b> · value <b>' + fmtInr(px * r.qty) + '</b> @ ' + fmtNum(px) +
                '<br>Round-trip charges <b>' + fmtInr(ch.total_charges, 2) + '</b> (brokerage ' + fmtInr(ch.brokerage) + ', STT ' + fmtInr(ch.stt) + ', exch ' + fmtInr(ch.exchange_txn, 2) + ', GST ' + fmtInr(ch.gst, 2) + ', stamp ' + fmtInr(ch.stamp_duty) + ')' +
                '<br>Breakeven exit: <b>' + fmtNum(be.breakeven) + '</b> (' + (st.side === 'BUY' ? '+' : '−') + fmtNum(be.points) + ' pts)';
        } catch (e) { box.textContent = e.message; }
    }, 250);

    function fillStrikes() {
        const sel = qs('#tk-strike');
        const prev = parseFloat(sel.value);
        const ch = st.chain;
        if (!ch || !ch.available) { sel.innerHTML = ''; return; }
        sel.innerHTML = ch.strikes.map((r) => '<option value="' + r.strike + '"' + (r.strike === ch.atm_strike ? ' selected' : '') + '>' + fmtInt(r.strike) + (r.strike === ch.atm_strike ? ' (ATM)' : '') + '</option>').join('');
        if (prev && ch.strikes.some((r) => r.strike === prev)) sel.value = String(prev);
    }
    function renderChain() {
        const ch = st.chain;
        const tb = qs('#ch-table tbody');
        if (!ch || !ch.available) {
            tb.innerHTML = '<tr><td colspan="13" class="empty">' + esc((ch && ch.note) || 'Option chain unavailable') + '</td></tr>';
            qs('#ch-sub').textContent = 'live chain unavailable - manual price mode still works';
            return;
        }
        qs('#ch-sub').textContent = st.symbol + ' · spot ' + fmtNum(ch.spot) + ' · expiry ' + A.fmtDay(ch.expiry) + ' · ' + (ch.source || '') + ' · ' + (ch.timestamp || '') + (ch.is_cached ? ' · CACHED' : '');
        qs('#ch-pcr').innerHTML = A.pill('PCR ' + fmtNum(ch.pcr, 2), ch.pcr >= 1.15 ? 'up' : ch.pcr <= 0.85 ? 'down' : 'neutral') + ' ' + A.pill('Max pain ' + fmtInt(ch.max_pain), 'neutral');
        tb.innerHTML = ch.strikes.map((r) => {
            const c = r.ce || {}, p = r.pe || {};
            const itmC = r.strike < ch.spot, itmP = r.strike > ch.spot;
            return '<tr class="' + (r.strike === ch.atm_strike ? 'atm' : '') + '">' +
                '<td class="right' + (itmC ? ' faint' : '') + '">' + fmtCompact(c.oi) + '</td><td class="right ' + A.cls(c.oi_chg) + '">' + fmtCompact(c.oi_chg) + '</td><td class="right">' + fmtNum(c.iv, 1) + '</td>' +
                '<td class="right">' + fmtNum(c.bid) + '</td><td class="right">' + fmtNum(c.ask) + '</td>' +
                '<td class="right"><button type="button" class="btn btn-sm" data-k="' + r.strike + '" data-o="CE">' + fmtNum(c.ltp) + '</button></td>' +
                '<td class="center"><b>' + fmtInt(r.strike) + '</b></td>' +
                '<td class="right"><button type="button" class="btn btn-sm" data-k="' + r.strike + '" data-o="PE">' + fmtNum(p.ltp) + '</button></td>' +
                '<td class="right">' + fmtNum(p.bid) + '</td><td class="right">' + fmtNum(p.ask) + '</td><td class="right">' + fmtNum(p.iv, 1) + '</td>' +
                '<td class="right ' + A.cls(p.oi_chg) + '">' + fmtCompact(p.oi_chg) + '</td><td class="right' + (itmP ? ' faint' : '') + '">' + fmtCompact(p.oi) + '</td></tr>';
        }).join('');
        const atmRow = qs('#ch-table tr.atm');
        const wrap = atmRow ? atmRow.closest('.table-wrap') : null;
        if (atmRow && wrap && !st.chainScrolled) {
            wrap.scrollTop = Math.max(0, atmRow.offsetTop - wrap.clientHeight / 2 + atmRow.offsetHeight / 2);
            st.chainScrolled = true;
        }
        qsa('#ch-table button[data-k]').forEach((b) => b.addEventListener('click', () => {
            st.segment = 'OPTIDX';
            segSet('tk-seg', 'OPTIDX');
            st.opt = b.dataset.o;
            segSet('tk-opt', st.opt);
            qs('#tk-strike').value = b.dataset.k;
            updateTicketUi();
            qs('#ticket').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }));
    }
    async function loadChain(expiry) {
        const url = '/api/v1/market/chain/' + encodeURIComponent(st.symbol) + (expiry ? '?expiry=' + encodeURIComponent(expiry) : '');
        try { st.chain = await api(url, { quiet: true }); } catch (e) { st.chain = { available: false, note: e.message }; }
        const ex = qs('#tk-expiry');
        const exps = (st.chain && st.chain.expiries) || [];
        if (exps.length) {
            const keep = expiry || st.chain.expiry;
            ex.innerHTML = exps.slice(0, 12).map((d) => '<option value="' + esc(d) + '"' + (d === keep ? ' selected' : '') + '>' + esc(A.fmtDay(d)) + '</option>').join('');
        } else if (!ex.options.length) {
            ex.innerHTML = '<option value="">—</option>';
        }
        fillStrikes();
        renderChain();
        updateTicketUi();
    }

    async function submit(e) {
        e.preventDefault();
        const t = qs('#tk-type').value;
        const body = { symbol: st.symbol, segment: st.segment, side: st.side, order_type: t, lots: parseInt(qs('#tk-lots').value, 10),
            expiry: qs('#tk-expiry').value, price_mode: st.mode };
        if (st.segment === 'OPTIDX') { body.strike = parseFloat(qs('#tk-strike').value); body.option_type = st.opt; }
        if (t === 'LIMIT' || t === 'SL') body.limit_price = parseFloat(qs('#tk-limit').value);
        if (t === 'SL-M' || t === 'SL') body.trigger_price = parseFloat(qs('#tk-trigger').value);
        if (st.mode === 'manual') body.manual_price = parseFloat(qs('#tk-manual').value);
        const btn = qs('#tk-submit');
        btn.disabled = true;
        try {
            const r = await api('/api/v1/paper/orders', { method: 'POST', body });
            if (r.filled) A.toast('Filled: ' + contractLabel(r.order) + ' ' + r.order.side + ' ' + r.order.qty + ' @ ' + fmtNum(r.order.fill_price) + ' (charges ' + fmtInr(r.trade.charges_total, 2) + ')', 'success');
            else A.toast('Order accepted: ' + contractLabel(r.order) + ' · ' + r.order.status.replace('_', ' '), 'info');
            refreshAll();
        } catch (err) { /* toasted */ } finally { btn.disabled = !(A.has('paper.trade')); }
    }

    // ---------------------------------------------------------------- portfolio & tables
    function tile(label, value, sub, cls) {
        return '<div class="tile"><div class="tile-label"><span>' + esc(label) + '</span></div><div class="tile-value ' + (cls || '') + '">' + value + '</div>' + (sub ? '<div class="tile-meta"><span>' + sub + '</span></div>' : '') + '</div>';
    }
    async function loadPortfolio() {
        const p = await api('/api/v1/paper/portfolio', { quiet: true });
        const a = p.account;
        qs('#pf-tiles').innerHTML = [
            tile('Equity', fmtInr(p.equity), 'start ' + fmtInr(a.starting_capital)),
            tile('Return', fmtPct(p.return_pct, 2), 'since ' + A.fmtDateIST(a.reset_at || a.created_at), A.cls(p.return_pct)),
            tile('Realized P&L (net)', fmtInr(p.realized_net), 'charges paid ' + fmtInr(a.charges_paid, 2), A.cls(p.realized_net)),
            tile('Unrealized MTM (net)', fmtInr(p.unrealized_net), 'gross ' + fmtInr(p.unrealized_gross), A.cls(p.unrealized_net)),
            tile('Free cash', fmtInr(p.free_cash), 'cash ' + fmtInr(a.cash)),
            tile('Margin blocked (approx.)', fmtInr(p.margin_blocked), 'shorts / futures at ~13% notional'),
        ].join('');
        qs('#pf-age').textContent = 'marked ' + A.fmtTimeIST(new Date(), true) + ' IST';
        qs('#pos-table tbody').innerHTML = p.positions.map((x) => '<tr><td><b>' + esc(contractLabel(x)) + '</b><div class="tiny faint">' + esc(x.mark_basis || '') + '</div></td>' +
            '<td class="right ' + A.cls(x.net_qty) + '">' + fmtInt(x.net_qty) + '</td><td class="right">' + fmtNum(x.avg_price) + '</td><td class="right">' + fmtNum(x.mark_price) + '</td>' +
            '<td class="right ' + A.cls(x.unrealized_gross) + '">' + fmtInr(x.unrealized_gross) + '</td><td class="right">' + fmtInr(x.est_exit_charges, 2) + '</td>' +
            '<td class="right ' + A.cls(x.unrealized_net) + '"><b>' + fmtInr(x.unrealized_net) + '</b></td><td class="right">' + fmtInr(x.charges_total, 2) + '</td>' +
            '<td class="right"><button type="button" class="btn btn-sm" data-close="' + x.id + '">Square off</button></td></tr>').join('') ||
            '<tr><td colspan="9" class="empty">No open positions</td></tr>';
        qsa('#pos-table button[data-close]').forEach((b) => b.addEventListener('click', () => closePos(parseInt(b.dataset.close, 10))));
    }
    async function closePos(id) {
        try {
            const r = await api('/api/v1/paper/positions/' + id + '/close', { method: 'POST', body: { price_mode: 'live' }, quiet: true });
            A.toast('Squared off @ ' + fmtNum(r.order.fill_price), 'success');
            refreshAll();
        } catch (e) {
            A.modal('<h2>Square off at a manual price</h2><p class="muted small">' + esc(e.message) + '</p><div class="field"><label for="m-px">Exit price</label><input id="m-px" type="number" step="0.05" min="0"></div>' +
                '<div class="modal-actions"><button class="btn" data-close type="button">Cancel</button><button class="btn btn-primary" id="m-go" type="button">Square off</button></div>', (root, close) => {
                qs('#m-go', root).addEventListener('click', async () => {
                    try {
                        await api('/api/v1/paper/positions/' + id + '/close', { method: 'POST', body: { price_mode: 'manual', manual_price: parseFloat(qs('#m-px', root).value) } });
                        close();
                        refreshAll();
                    } catch (err) { /* toasted */ }
                });
            });
        }
    }
    async function loadOrders() {
        const r = await api('/api/v1/paper/orders?limit=60' + (st.ordFilter ? '&status=' + st.ordFilter : ''), { quiet: true });
        qs('#ord-table tbody').innerHTML = r.items.map((o) => {
            const px = o.fill_price || o.limit_price || o.trigger_price;
            const live = o.status === 'OPEN' || o.status === 'TRIGGER_PENDING';
            return '<tr><td class="nowrap">' + esc(A.fmtTimeIST(o.created_at)) + '<div class="tiny faint">' + esc(A.fmtDateIST(o.created_at)) + '</div></td><td>' + esc(contractLabel(o)) + (o.tag ? ' <span class="chip">' + esc(o.tag) + '</span>' : '') + '</td>' +
                '<td class="' + (o.side === 'BUY' ? 'up' : 'down') + '">' + o.side + '</td><td>' + esc(o.order_type) + (o.price_mode === 'manual' ? ' <span class="chip">manual</span>' : '') + '</td>' +
                '<td class="right">' + o.lots + '</td><td class="right">' + fmtNum(px) + (o.slippage ? '<div class="tiny faint">slip ' + fmtNum(o.slippage) + '</div>' : '') + '</td><td>' + A.statusPill(o.status) + '</td>' +
                '<td class="right nowrap">' + (live ? '<button type="button" class="btn btn-sm" data-mod="' + o.id + '">Modify</button> <button type="button" class="btn btn-sm btn-danger" data-cancel="' + o.id + '">Cancel</button>' : '') + '</td></tr>';
        }).join('') || '<tr><td colspan="8" class="empty">No orders</td></tr>';
        qsa('#ord-table button[data-cancel]').forEach((b) => b.addEventListener('click', async () => {
            try { await api('/api/v1/paper/orders/' + b.dataset.cancel, { method: 'DELETE' }); A.toast('Order cancelled', 'info'); refreshAll(); } catch (e) { /* toasted */ }
        }));
        qsa('#ord-table button[data-mod]').forEach((b) => b.addEventListener('click', () => {
            A.modal('<h2>Modify order #' + esc(b.dataset.mod) + '</h2><div class="form-grid"><div class="field"><label for="m-lim">New limit price</label><input id="m-lim" type="number" step="0.05" min="0"></div>' +
                '<div class="field"><label for="m-trg">New trigger price</label><input id="m-trg" type="number" step="0.05" min="0"></div></div>' +
                '<div class="modal-actions"><button class="btn" data-close type="button">Cancel</button><button class="btn btn-primary" id="m-save" type="button">Save</button></div>', (root, close) => {
                qs('#m-save', root).addEventListener('click', async () => {
                    try {
                        await api('/api/v1/paper/orders/' + b.dataset.mod, { method: 'PATCH', body: { limit_price: qs('#m-lim', root).value, trigger_price: qs('#m-trg', root).value } });
                        close();
                        refreshAll();
                    } catch (e) { /* toasted */ }
                });
            });
        }));
    }
    async function loadTrades() {
        const r = await api('/api/v1/paper/trades?limit=100', { quiet: true });
        qs('#trd-table tbody').innerHTML = r.items.map((t) => '<tr><td class="nowrap">' + esc(A.fmtTimeIST(t.executed_at)) + '<div class="tiny faint">' + esc(A.fmtDateIST(t.executed_at)) + '</div></td><td class="small">' + esc(t.contract_key.replace(/\|/g, ' ')) + '</td>' +
            '<td class="' + (t.side === 'BUY' ? 'up' : 'down') + '">' + t.side + '</td><td class="right">' + fmtInt(t.qty) + '</td><td class="right">' + fmtNum(t.price) + '</td><td class="right">' + fmtInr(t.value) + '</td>' +
            '<td class="right" title="' + esc(Object.entries(t.charges || {}).map(([k, v]) => k + ' ' + fmtNum(v, 2)).join(', ')) + '">' + fmtInr(t.charges_total, 2) + '</td><td class="right ' + A.cls(t.realized_gross) + '">' + (t.realized_gross ? fmtInr(t.realized_gross) : '—') + '</td></tr>').join('') ||
            '<tr><td colspan="8" class="empty">No trades yet</td></tr>';
    }
    async function loadPerformance() {
        const p = await api('/api/v1/paper/performance', { quiet: true });
        qs('#perf-tiles').innerHTML = [
            tile('Trades', fmtInt(p.trades), 'closed positions'),
            tile('Win rate', p.win_rate !== null ? fmtPct(p.win_rate * 100, 1, false) : '—', 'avg win ' + fmtInr(p.avg_win) + ' / loss ' + fmtInr(p.avg_loss)),
            tile('Profit factor', p.profit_factor !== null ? fmtNum(p.profit_factor, 2) : (p.trades ? '∞' : '—'), 'payoff ' + (p.payoff_ratio !== null ? fmtNum(p.payoff_ratio, 2) : '—')),
            tile('Expectancy / trade', fmtInr(p.expectancy), 'net of charges', A.cls(p.expectancy)),
            tile('Max drawdown', fmtInr(p.max_drawdown), p.max_drawdown_pct !== null ? fmtPct(p.max_drawdown_pct, 2) : '', 'down'),
            tile('Sharpe (daily)', p.sharpe !== null ? fmtNum(p.sharpe, 2) : '—', 'needs ≥ 5 trading days'),
            tile('Total charges', fmtInr(p.total_charges, 2), p.charges_pct_of_gross !== null && p.charges_pct_of_gross !== undefined ? fmtNum(p.charges_pct_of_gross, 1) + '% of gross' : ''),
            tile('Net P&L', fmtInr(p.total_net), 'gross ' + fmtInr(p.gross), A.cls(p.total_net)),
        ].join('');
        const pts = (p.equity_curve || []).map((e, i) => [i + 1, e.equity]);
        C.line(qs('#eq-chart'), [{ name: 'Equity', color: C.css('--series-1'), points: pts }], { height: 200, area: true, xLabel: 'Trade #', xFmt: (v) => fmtInt(v), yFmt: (v) => A.fmtCompactInr(v), empty: 'Equity curve appears after the first closed trade', ariaLabel: 'Paper account equity curve' });
        const cl = await api('/api/v1/paper/positions?status=CLOSED', { quiet: true });
        qs('#closed-table tbody').innerHTML = cl.items.map((x) => '<tr><td class="nowrap">' + esc(A.fmtDateIST(x.closed_at)) + '</td><td>' + esc(contractLabel(x)) + '</td>' +
            '<td class="right">' + fmtNum(x.buy_qty ? x.buy_value / x.buy_qty : 0) + ' × ' + fmtInt(x.buy_qty) + '</td><td class="right">' + fmtNum(x.sell_qty ? x.sell_value / x.sell_qty : 0) + ' × ' + fmtInt(x.sell_qty) + '</td>' +
            '<td class="right ' + A.cls(x.realized_gross) + '">' + fmtInr(x.realized_gross, 2) + '</td><td class="right">' + fmtInr(x.charges_total, 2) + '</td><td class="right ' + A.cls(x.realized_net) + '"><b>' + fmtInr(x.realized_net, 2) + '</b></td></tr>').join('') ||
            '<tr><td colspan="7" class="empty">No closed positions yet</td></tr>';
    }
    function refreshAll() {
        loadPortfolio().catch(() => {});
        loadOrders().catch(() => {});
        loadTrades().catch(() => {});
        loadPerformance().catch(() => {});
    }

    function resetAccount() {
        A.modal('<h2>Reset paper account</h2><p class="muted small">Deletes every paper order, position and trade for your account.</p>' +
            '<div class="form-grid"><div class="field"><label for="m-cap">Starting capital (Rs)</label><input id="m-cap" type="number" min="10000" step="10000" value="500000"></div>' +
            '<div class="field"><label for="m-conf">Type RESET to confirm</label><input id="m-conf" type="text"></div></div>' +
            '<div class="modal-actions"><button class="btn" data-close type="button">Cancel</button><button class="btn btn-danger" id="m-reset" type="button">Reset</button></div>', (root, close) => {
            qs('#m-reset', root).addEventListener('click', async () => {
                try {
                    await api('/api/v1/paper/reset', { method: 'POST', body: { confirm: qs('#m-conf', root).value, starting_capital: qs('#m-cap', root).value } });
                    close();
                    A.toast('Paper account reset', 'success');
                    refreshAll();
                } catch (e) { /* toasted */ }
            });
        });
    }

    // ---------------------------------------------------------------- init
    qs('#tk-symbol').innerHTML = (cfg.tradable || []).map((s) => '<option' + (s === st.symbol ? ' selected' : '') + '>' + esc(s) + '</option>').join('');
    qs('#tk-symbol').addEventListener('change', (e) => { st.symbol = e.target.value; st.chainScrolled = false; history.replaceState(null, '', '?symbol=' + st.symbol); loadChain(); });
    qs('#tk-expiry').addEventListener('change', (e) => { st.chainScrolled = false; loadChain(e.target.value); });
    ['#tk-strike', '#tk-type', '#tk-lots', '#tk-limit', '#tk-trigger', '#tk-manual'].forEach((id) => qs(id).addEventListener('input', updateTicketUi));
    qs('#tk-strike').addEventListener('change', updateTicketUi);
    qs('#tk-type').addEventListener('change', updateTicketUi);
    segInit('tk-seg', 'segment', updateTicketUi);
    segInit('tk-opt', 'opt', updateTicketUi);
    segInit('tk-side', 'side', updateTicketUi);
    segInit('tk-mode', 'mode', updateTicketUi);
    segInit('ord-filter', 'ordFilter', () => loadOrders().catch(() => {}));
    qs('#tk-form').addEventListener('submit', submit);
    qs('#reset-btn').addEventListener('click', resetAccount);
    loadChain();
    refreshAll();
    A.poll(async () => {
        const open = (cfg.session || {}).status === 'OPEN';
        await loadPortfolio();
        if (open) { await loadOrders(); await loadChain(qs('#tk-expiry').value || undefined); }
    }, { interval: 12000, immediate: false });
    document.addEventListener('qp:live', (e) => { if (e.detail && e.detail.session) cfg.session = e.detail.session; });
})();
