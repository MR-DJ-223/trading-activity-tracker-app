/* Dashboard: live tiles (flash on change), opening bias gauges, consensus, levels, cues, flows. */
(() => {
    'use strict';
    const A = window.AAP;
    const C = window.QPCharts;
    const { esc, fmtNum, fmtPct, fmtSigned, fmtProb, fmtInt, qs } = A;
    const NAMES = { NIFTY: 'NIFTY 50', SENSEX: 'SENSEX', BANKNIFTY: 'NIFTY BANK', FINNIFTY: 'FIN NIFTY', INDIAVIX: 'INDIA VIX' };
    const SYMS = A.config.symbols || ['NIFTY', 'SENSEX', 'BANKNIFTY', 'FINNIFTY', 'INDIAVIX'];
    let overview = null;
    let lvlSym = null;
    const gauges = {};
    let autoStarted = false;

    function buildTiles() {
        const root = qs('#quote-tiles');
        root.innerHTML = SYMS.map((s) => (
            '<article class="tile" id="tile-' + esc(s) + '">' +
            '<div class="tile-label"><span>' + esc(NAMES[s] || s) + '</span><span class="tiny faint" data-f="date"></span></div>' +
            '<div class="tile-value skeleton" data-f="ltp">00,000.00</div>' +
            '<div class="tile-delta" data-f="chg">&nbsp;</div>' +
            '<div class="tile-spark" data-f="spark"></div>' +
            '<div class="range-bar" title="Day range"><span class="dot" data-f="dot"></span></div>' +
            '<div class="tile-meta"><span data-f="low">L —</span><span data-f="src"></span><span data-f="high">H —</span></div>' +
            '</article>')).join('');
    }

    function renderQuotes(quotes) {
        if (!quotes) return;
        SYMS.forEach((s) => {
            const q = quotes[s];
            const t = qs('#tile-' + s);
            if (!q || !t) return;
            const f = (k) => t.querySelector('[data-f="' + k + '"]');
            A.setNum(f('ltp'), q.ltp, (v) => fmtNum(v, 2));
            const chg = f('chg');
            chg.className = 'tile-delta ' + A.cls(q.change);
            chg.textContent = (q.change > 0 ? '▲ ' : q.change < 0 ? '▼ ' : '') + fmtSigned(q.change, 2) + '  (' + fmtPct(q.pct_change, 2) + ')';
            f('date').textContent = q.session_date ? A.fmtDay(q.session_date) : '';
            f('low').textContent = 'L ' + fmtNum(q.low, 0);
            f('high').textContent = 'H ' + fmtNum(q.high, 0);
            f('src').textContent = (q.source || '').replace('NSE ', '').replace('BSE ', '') + (q.is_cached ? ' (cached)' : '');
            if (q.high > q.low) {
                const pos = Math.max(0, Math.min(1, (q.ltp - q.low) / (q.high - q.low)));
                f('dot').style.left = (pos * 100) + '%';
            }
        });
    }

    function openCard(sym, card) {
        const o = card.opening || {};
        const c = card.opening_combined || {};
        const id = 'g-' + sym;
        if (!o.available) {
            return '<div class="step-card"><div class="step-n">' + esc(NAMES[sym] || sym) + '</div><p class="muted small">' + esc(o.reason || 'Opening model unavailable') + '</p></div>';
        }
        const kind = A.verdictKind(o.label);
        return '<div class="step-card ' + (kind === 'up' ? 'BULLISH' : kind === 'down' ? 'BEARISH' : '') + '">' +
            '<div class="row between"><div class="step-n">' + esc(NAMES[sym] || sym) + ' &middot; ' + esc(A.fmtDay(o.target_session)) + (o.provisional ? ' &middot; provisional' : '') + '</div>' +
            A.pill(o.direction === 'UP' ? 'Gap-up' : o.direction === 'DOWN' ? 'Gap-down' : 'Flat', kind === 'warn' ? 'neutral' : kind) + '</div>' +
            '<div id="' + id + '"></div>' +
            '<div class="center verdict ' + kind + '">' + esc(o.label) + '</div>' +
            '<dl class="kv mt-sm">' +
            '<dt>Expected open</dt><dd>' + fmtNum(c.expected_open, 1) + ' <span class="' + A.cls(c.expected_gap_pts) + '">(' + fmtSigned(c.expected_gap_pts, 0) + ' pts, ' + fmtPct(c.mu_pct, 2) + ')</span></dd>' +
            '<dt>68% range</dt><dd>' + fmtNum((c.range68 || [])[0], 0) + ' – ' + fmtNum((c.range68 || [])[1], 0) + '</dd>' +
            '<dt>P(big gap &gt; ' + fmtNum(c.big_threshold_pct, 1) + '%)</dt><dd><span class="up">' + fmtProb(c.p_big_up) + '</span> / <span class="down">' + fmtProb(c.p_big_down) + '</span></dd>' +
            '</dl><div class="segbar mt-sm" id="sb-' + sym + '"></div>' +
            '<div class="legend mt-sm"><span><i class="s-down"></i>down</span><span><i class="s-flat"></i>flat ±' + fmtNum(c.flat_threshold_pct, 2) + '%</span><span><i class="s-up"></i>up</span></div>' +
            '</div>';
    }

    function renderOpening(ov) {
        const root = qs('#open-cards');
        const syms = ['NIFTY', 'SENSEX'].filter((s) => ov.cards[s]).concat(Object.keys(ov.cards).filter((s) => s !== 'NIFTY' && s !== 'SENSEX')).slice(0, 2);
        if (!syms.length) { root.innerHTML = '<div class="empty">Run a refresh to compute the opening model.</div>'; return; }
        root.innerHTML = syms.map((s) => openCard(s, ov.cards[s])).join('');
        const first = ov.cards[syms[0]].opening || {};
        qs('#open-sub').textContent = first.target_session ? 'for ' + A.fmtDay(first.target_session) + ' 09:15 IST' + (first.provisional ? ' (provisional - market open)' : '') : '';
        syms.forEach((s) => {
            const card = ov.cards[s];
            const g = qs('#g-' + s);
            if (g && card.opening && card.opening.available) gauges[s] = C.gauge(g, card.opening.overall_score, { label: 'Bias score' });
            const sb = qs('#sb-' + s);
            const cc = card.opening_combined;
            if (sb && cc) C.segbar(sb, [{ label: 'Down', value: cc.p_down, cls: 's-down' }, { label: 'Flat', value: cc.p_flat, cls: 's-flat' }, { label: 'Up', value: cc.p_up, cls: 's-up' }]);
        });
    }

    function renderGift(ov) {
        const s = ov.sentiment || {};
        const g = s.gift || {};
        const fd = s.fii_dii || {};
        const part = s.participant || {};
        let html = '';
        if (g.available) {
            const fut = (g.nse_futures || []).find((f) => f.expiry === g.expiry);
            const prem = fut ? g.last - fut.last : null;
            html += '<div class="muted small">GIFT Nifty (' + esc(A.fmtDay(g.expiry)) + ' fut)</div>' +
                '<div class="big">' + fmtNum(g.last, 1) + ' <span class="small ' + A.cls(g.day_change) + '">' + fmtSigned(g.day_change, 1) + ' (' + fmtPct(g.pct_change) + ')</span></div>';
            if (fut) {
                html += '<div class="small mt-sm">vs NSE NIFTY fut <b>' + fmtNum(fut.last, 1) + '</b>: <b class="' + A.cls(prem) + '">' + fmtSigned(prem, 1) + ' pts (' + fmtPct(prem / fut.last * 100) + ')</b></div>';
            }
            html += '<div class="tiny faint">' + esc(g.timestamp || '') + ' IST</div>';
        } else {
            html += '<div class="muted small">GIFT Nifty unavailable ' + esc(g.error || '') + '</div>';
        }
        html += '<div class="divider"></div><dl class="kv">';
        if (fd.available) {
            html += '<dt>FII/FPI cash (' + esc(fd.date || '') + ')</dt><dd class="' + A.cls(fd.fii && fd.fii.net) + '">' + A.fmtInr(fd.fii && fd.fii.net, 0) + ' Cr</dd>';
            html += '<dt>DII cash</dt><dd class="' + A.cls(fd.dii && fd.dii.net) + '">' + A.fmtInr(fd.dii && fd.dii.net, 0) + ' Cr</dd>';
        }
        const fii = part.available ? (part.positions || {}).FII : null;
        if (fii) {
            html += '<dt>FII index-fut long ratio</dt><dd>' + fmtNum(fii.fut_long_ratio * 100, 1) + '%</dd>';
            if (fii.fut_net_change !== undefined) html += '<dt>FII fut. net change</dt><dd class="' + A.cls(fii.fut_net_change) + '">' + fmtSigned(fii.fut_net_change, 0) + '</dd>';
        }
        html += '</dl>';
        if (fii) html += '<div class="meter mt-sm ' + (fii.fut_long_ratio >= 0.5 ? 'up' : 'down') + '" id="fii-meter" title="FII long share of index futures"><span></span></div>';
        qs('#gift-block').innerHTML = html;
        if (fii) A.setMeter(qs('#fii-meter'), fii.fut_long_ratio);
        qs('#gift-age').textContent = g.collected_at ? A.ago(g.collected_at) : '';
    }

    function renderConsensus(ov) {
        const rows = Object.values(ov.cards).map((c) => {
            const cons = c.consensus || {};
            const kind = A.verdictKind(cons.verdict);
            const pos = Math.max(0, Math.min(100, 50 + (cons.scaled_score || 0) / 7 * 50));
            const dots = (c.algo_signals || []).map((s) => '<span class="s' + (s > 0 ? '1' : s < 0 ? '-1' : '0') + '"></span>').join('');
            const ns = c.next_session || {};
            const four = c.four_step || {};
            return '<div class="step-card mb-sm ' + (kind === 'up' ? 'BULLISH' : kind === 'down' ? 'BEARISH' : '') + '">' +
                '<div class="row between"><b>' + esc(c.name) + '</b>' + A.pill(cons.verdict || '—', kind) + '</div>' +
                '<div class="scorebar" title="Weighted score ' + fmtSigned(cons.scaled_score, 1) + ' / 7"><span class="mid"></span><span class="mark" data-pos="' + pos + '"></span></div>' +
                '<div class="row between small"><span class="algo-dots" title="7 algorithm signals">' + dots + '</span>' +
                '<span class="muted">measured P(up 30m): <b>' + (c.measured !== null && c.measured !== undefined ? fmtProb(c.measured) : 'n/a') + '</b></span></div>' +
                '<div class="row between small mt-sm"><span>4-step: <b class="' + (four.tone || '') + '">' + esc(four.verdict || '—') + '</b></span></div>' +
                '<div class="row between small"><span class="muted">Regime: ' + esc(c.regime || '—') + '</span><span class="muted">Next session: <b>' + esc(ns.label || '—') + '</b> (' + fmtProb(ns.p_up) + ' up)</span></div>' +
                '</div>';
        });
        qs('#consensus-rows').innerHTML = rows.join('') || '<div class="empty">No analysis yet</div>';
        A.qsa('#consensus-rows .scorebar .mark').forEach((m) => {
            m.style.left = '50%';
            requestAnimationFrame(() => requestAnimationFrame(() => { m.style.left = m.dataset.pos + '%'; }));
        });
    }

    function renderLevels(ov) {
        const syms = Object.keys(ov.cards);
        if (!syms.length) return;
        if (!lvlSym || !ov.cards[lvlSym]) lvlSym = syms[0];
        qs('#lvl-tabs').innerHTML = syms.map((s) => '<button type="button" role="tab" data-s="' + esc(s) + '" aria-pressed="' + (s === lvlSym) + '">' + esc(s) + '</button>').join('');
        A.qsa('#lvl-tabs button').forEach((b) => b.addEventListener('click', () => { lvlSym = b.dataset.s; renderLevels(overview); }));
        const c = ov.cards[lvlSym];
        const p = c.pivots || {};
        const ltp = (ov.quotes && ov.quotes[lvlSym] && ov.quotes[lvlSym].ltp) || c.ltp;
        const order = ['S3', 'S2', 'S1', 'PP', 'R1', 'R2', 'R3'];
        let hereIdx = -1;
        order.forEach((k, i) => { if (p[k] !== undefined && ltp >= p[k]) hereIdx = i; });
        qs('#lvl-ladder').innerHTML = order.map((k, i) => '<div class="' + (k[0] === 'S' ? 's' : k[0] === 'R' ? 'r' : 'p') + (i === hereIdx ? ' here' : '') + '" title="' + (i === hereIdx ? 'Price is above this level' : '') + '"><div class="lab">' + k + '</div><div class="val">' + fmtNum(p[k], 0) + '</div></div>').join('');
        const zones = (c.zones || []).slice().sort((a, b) => Math.abs(a.distance_pts) - Math.abs(b.distance_pts)).slice(0, 8).sort((a, b) => b.mid - a.mid);
        qs('#lvl-table tbody').innerHTML = zones.map((z) => (
            '<tr title="' + esc((z.sources || []).join(', ')) + '"><td class="nowrap">' + fmtNum(z.low, 0) + ' – ' + fmtNum(z.high, 0) + '</td>' +
            '<td>' + A.pill(z.kind === 'at_price' ? 'at price' : z.kind, z.kind === 'support' ? 'up' : z.kind === 'resistance' ? 'down' : 'info') + '</td>' +
            '<td class="right"><div class="row"><div class="meter flex-1"><span data-w="' + (z.strength / 100) + '"></span></div><span class="tiny">' + fmtInt(z.strength) + '</span></div></td>' +
            '<td class="right ' + A.cls(z.distance_pts) + '">' + fmtSigned(z.distance_pts, 0) + ' (' + fmtPct(z.distance_pct, 2) + ')</td>' +
            '<td class="right">' + fmtProb(z.touch_prob) + '</td></tr>')).join('') || '<tr><td colspan="5" class="empty">No zones</td></tr>';
        A.qsa('#lvl-table .meter').forEach((m) => A.setMeter(m, parseFloat(m.querySelector('span').dataset.w)));
    }

    function renderCues(ov) {
        const cues = ((ov.sentiment || {}).global || []);
        qs('#cue-grid').innerHTML = cues.map((c) => {
            if (!c.available) return '<div class="cue"><div class="cue-name"><span>' + esc(c.name) + '</span></div><div class="cue-val faint">n/a</div></div>';
            const chg = c.key === 'US10Y' ? c.change_bp : c.change_pct;
            const txt = c.key === 'US10Y' ? fmtSigned(c.change_bp, 1) + ' bp' : fmtPct(c.change_pct, 2);
            const good = c.key === 'VIXUS' || c.key === 'USDINR' || c.key === 'US10Y' || c.key === 'DXY' ? -chg : chg;
            return '<div class="cue ' + (good > 0 ? 'pos' : good < 0 ? 'neg' : '') + '" title="' + esc(c.symbol + ' · session ' + (c.session_date || '')) + '">' +
                '<div class="cue-name"><span>' + esc(c.name) + '</span><span class="faint">' + esc(c.region) + '</span></div>' +
                '<div class="cue-val">' + fmtNum(c.last, c.last > 1000 ? 0 : 2) + ' <span class="small ' + A.cls(chg) + '">' + txt + '</span></div></div>';
        }).join('');
    }

    function renderParticipants(ov) {
        const part = (ov.sentiment || {}).participant || {};
        const tb = qs('#part-table tbody');
        if (!part.available) { tb.innerHTML = '<tr><td colspan="5" class="empty">' + esc(part.error || 'unavailable') + '</td></tr>'; return; }
        qs('#part-date').textContent = 'as of ' + A.fmtDay(part.date);
        tb.innerHTML = ['FII', 'DII', 'PRO', 'CLIENT'].filter((w) => part.positions[w]).map((w) => {
            const p = part.positions[w];
            return '<tr><td><b>' + w + '</b></td><td><div class="row"><div class="meter flex-1 ' + (p.fut_long_ratio >= 0.5 ? 'up' : 'down') + '"><span data-w="' + p.fut_long_ratio + '"></span></div><span class="tiny">' + fmtNum(p.fut_long_ratio * 100, 1) + '%</span></div></td>' +
                '<td class="right ' + A.cls(p.fut_net) + '">' + fmtSigned(p.fut_net, 0) + '</td>' +
                '<td class="right ' + A.cls(p.fut_net_change) + '">' + (p.fut_net_change !== undefined ? fmtSigned(p.fut_net_change, 0) : '—') + '</td>' +
                '<td class="right ' + A.cls(p.options_net_delta_proxy) + '">' + fmtSigned(p.options_net_delta_proxy, 0) + '</td></tr>';
        }).join('');
        A.qsa('#part-table .meter').forEach((m) => A.setMeter(m, parseFloat(m.querySelector('span').dataset.w)));
    }

    function renderQuality(ov) {
        const items = [];
        Object.values(ov.cards).forEach((c) => (c.warnings || []).forEach((w) => items.push(c.symbol + ': ' + w)));
        const errs = ((ov.sentiment || {}).errors) || {};
        Object.keys(errs).forEach((k) => items.push(k + ': ' + errs[k]));
        let html = '<div class="note"><b>Source:</b> ' + esc(String(ov.provider || '').toUpperCase()) + (ov.fallback_used ? ' (fallback active)' : '') +
            ' &middot; analysis generated ' + esc(A.ago(ov.generated_at)) + ' (' + esc(A.fmtDate(ov.generated_at)) + ')</div>';
        html += items.length ? '<div class="note warn"><b>Warnings</b><ul>' + items.slice(0, 12).map((w) => '<li>' + esc(w) + '</li>').join('') + '</ul></div>'
            : '<div class="note">No data-quality warnings in the last run.</div>';
        qs('#dq-block').innerHTML = html;
    }

    function render(ov) {
        overview = ov;
        qs('#empty-state').classList.add('hidden');
        renderQuotes(ov.quotes);
        Object.values(ov.cards).forEach((c) => {
            const t = qs('#tile-' + c.symbol + ' [data-f="spark"]');
            if (t) C.sparkline(t, c.spark || []);
        });
        renderOpening(ov);
        renderGift(ov);
        renderConsensus(ov);
        renderLevels(ov);
        renderCues(ov);
        renderParticipants(ov);
        renderQuality(ov);
        qs('#dash-age').textContent = 'analysis ' + A.ago(ov.generated_at);
        qs('#dash-source').textContent = 'source: ' + String(ov.provider || '—').toUpperCase();
    }

    async function load() {
        let ov;
        try { ov = await A.api('/api/v1/market/overview'); } catch (e) { return; }
        if (ov.empty) {
            qs('#empty-state').classList.remove('hidden');
            if (ov.running_job && A.attachJob) A.attachJob(ov.running_job);
            else if (!autoStarted && A.has('market.refresh') && A.startRefresh) { autoStarted = true; A.startRefresh(); }
            return;
        }
        render(ov);
    }

    buildTiles();
    document.addEventListener('qp:live', (e) => { if (e.detail && e.detail.quotes) renderQuotes(e.detail.quotes); });
    document.addEventListener('qp:refreshed', () => load());
    document.addEventListener('qp:theme', () => { if (overview) render(overview); });
    setInterval(() => { if (overview) qs('#dash-age').textContent = 'analysis ' + A.ago(overview.generated_at); }, 15000);
    load();
})();
