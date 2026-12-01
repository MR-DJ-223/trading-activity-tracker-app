/* Opening bias page: fused gap forecast, validation and live track record. */
(() => {
    'use strict';
    const A = window.AAP;
    const C = window.QPCharts;
    const { esc, fmtNum, fmtPct, fmtSigned, fmtProb, fmtInt, qs, qsa } = A;
    const tabs = qs('#o-tabs');
    let sym = tabs.dataset.current || 'NIFTY';
    let payload = null;
    let gaugeApi = null;

    function tile(label, value, sub, cls) {
        return '<div class="tile"><div class="tile-label"><span>' + esc(label) + '</span></div><div class="tile-value ' + (cls || '') + '">' + value + '</div>' + (sub ? '<div class="tile-meta"><span>' + sub + '</span></div>' : '') + '</div>';
    }

    function renderTabs(items) {
        const syms = Object.keys(items || {});
        if (syms.length && syms.indexOf(sym) < 0) sym = syms[0];
        tabs.innerHTML = syms.map((s) => '<button type="button" data-s="' + esc(s) + '" aria-pressed="' + (s === sym) + '">' + esc(s) + '</button>').join('');
        qsa('button', tabs).forEach((b) => b.addEventListener('click', () => {
            sym = b.dataset.s;
            history.replaceState(null, '', '?symbol=' + encodeURIComponent(sym));
            renderTabs(payload.items);
            render();
        }));
    }

    function render() {
        const o = (payload.items || {})[sym];
        if (!o) return;
        if (!o.available) {
            qs('#o-note').classList.remove('hidden');
            qs('#o-note').textContent = o.reason || 'Opening model unavailable for ' + sym;
            return;
        }
        const c = o.combined;
        const kind = A.verdictKind(o.label);
        qs('#o-note').classList.toggle('hidden', !o.status_note);
        qs('#o-note').textContent = o.status_note || '';
        qs('#o-title').textContent = sym + ' · ' + A.fmtDay(o.target_session) + ' 09:15 IST';
        qs('#o-dir').innerHTML = A.pill(o.direction === 'UP' ? 'Gap-up' : o.direction === 'DOWN' ? 'Gap-down' : 'Flat', kind === 'warn' ? 'neutral' : kind);
        if (!gaugeApi) gaugeApi = C.gauge(qs('#o-gauge'), o.overall_score, { label: 'Overall bias score' });
        else gaugeApi.set(o.overall_score);
        const lab = qs('#o-label');
        lab.textContent = o.label;
        lab.className = 'center verdict ' + kind;
        qs('#o-kv').innerHTML = '<dt>Base close (' + esc(A.fmtDay(o.base.date)) + ')</dt><dd>' + fmtNum(o.base.close, 2) + '</dd>' +
            '<dt>Expected open</dt><dd>' + fmtNum(c.expected_open, 1) + '</dd>' +
            '<dt>Expected gap</dt><dd class="' + A.cls(c.mu_pct) + '">' + fmtSigned(c.expected_gap_pts, 0) + ' pts (' + fmtPct(c.mu_pct, 2) + ')</dd>' +
            '<dt>Gap model score (80%)</dt><dd>' + fmtSigned(c.bias_score, 0) + '</dd><dt>Sentiment score (20%)</dt><dd>' + fmtSigned(o.sentiment.score, 0) + '</dd>';
        C.segbar(qs('#o-seg'), [{ label: 'Gap-down', value: c.p_down, cls: 's-down' }, { label: 'Flat', value: c.p_flat, cls: 's-flat' }, { label: 'Gap-up', value: c.p_up, cls: 's-up' }]);
        qs('#dist-sub').textContent = 'Normal(μ = ' + fmtPct(c.mu_pct, 2) + ', σ = ' + fmtNum(c.sigma_pct, 2) + '%) · flat band ±' + fmtNum(c.flat_threshold_pct, 2) + '%';
        C.dist(qs('#o-dist'), { mu: c.mu_pct, sigma: c.sigma_pct, flat: c.flat_threshold_pct }, { height: 220 });
        qs('#o-tiles').innerHTML = [
            tile('P(gap-up)', fmtProb(c.p_up, 1), '&gt; +' + fmtNum(c.flat_threshold_pct, 2) + '%', 'up'),
            tile('P(flat)', fmtProb(c.p_flat, 1), 'within ±' + fmtNum(c.flat_threshold_pct, 2) + '%'),
            tile('P(gap-down)', fmtProb(c.p_down, 1), '&lt; −' + fmtNum(c.flat_threshold_pct, 2) + '%', 'down'),
            tile('68% open range', fmtNum(c.range68[0], 0) + ' – ' + fmtNum(c.range68[1], 0), '95%: ' + fmtNum(c.range95[0], 0) + ' – ' + fmtNum(c.range95[1], 0)),
            tile('P(big gap)', '<span class="up">' + fmtProb(c.p_big_up) + '</span> / <span class="down">' + fmtProb(c.p_big_down) + '</span>', 'beyond ±' + fmtNum(c.big_threshold_pct, 1) + '%'),
        ].join('');
        qs('#fusion-table tbody').innerHTML = (o.fusion_weights || []).map((w) => '<tr><td><b>' + esc(w.source) + '</b></td><td class="right ' + A.cls(w.mu_pct) + '">' + fmtPct(w.mu_pct, 3) + '</td><td class="right">' + fmtNum(w.sigma_pct, 3) + '%</td>' +
            '<td><div class="row"><div class="meter flex-1"><span data-w="' + w.weight + '"></span></div><span class="tiny">' + fmtProb(w.weight) + '</span></div></td></tr>').join('');
        qsa('#fusion-table .meter').forEach((m) => A.setMeter(m, parseFloat(m.querySelector('span').dataset.w)));
        const infl = o.disagreement_inflation || 1;
        qs('#fusion-note').innerHTML = 'Fused gap <b>' + fmtPct(c.mu_pct, 3) + '</b> ± <b>' + fmtNum(c.sigma_pct, 3) + '%</b>.' +
            (infl > 1.01 ? ' The sources disagree beyond their stated errors, so the uncertainty was widened ×' + fmtNum(infl, 2) + ' (Birge ratio) - treat this forecast with extra caution.' : ' Sources are mutually consistent.');
        const g = o.gift || {};
        qs('#gift-kv').innerHTML = g.available ?
            '<dt>GIFT Nifty last</dt><dd>' + fmtNum(g.last, 1) + '</dd><dt>Reference (' + esc(g.method || '') + ')</dt><dd>' + fmtNum(g.forward_ref, 1) + '</dd>' +
            '<dt>Premium vs reference</dt><dd class="' + A.cls(g.premium_pts) + '">' + fmtSigned(g.premium_pts, 1) + ' pts</dd>' +
            '<dt>Implied gap · open</dt><dd class="' + A.cls(g.implied_gap) + '">' + fmtPct(g.implied_gap * 100, 3) + ' · ' + fmtNum(g.implied_open, 1) + '</dd>' +
            '<dt>GIFT quote time</dt><dd>' + esc(g.timestamp || '—') + (g.age_min !== null && g.age_min !== undefined ? ' (' + fmtInt(g.age_min) + ' min old)' : '') + '</dd>' +
            (g.beta ? '<dt>Gap beta to NIFTY</dt><dd>' + fmtNum(g.beta, 3) + '</dd>' : '')
            : '<dt>Status</dt><dd class="muted">' + esc(g.reason || 'not available') + '</dd>';
        const r = o.regression || {};
        const oos = r.oos || {};
        qs('#reg-sub').textContent = r.available ? ('ridge (λ=' + r.lambda + '), refit every 21 sessions, trained since ' + (r.since || '') + ' on ' + fmtInt(r.train_rows) + ' sessions') : (r.reason || 'unavailable');
        qs('#reg-tiles').innerHTML = r.available ? [
            tile('Out-of-sample R²', fmtNum(oos.r2_oos, 3), 'vs a zero-gap forecast'),
            tile('Direction hit-rate', fmtProb(oos.hit_rate, 1), 'on ' + fmtInt(oos.n_moving) + ' non-flat opens'),
            tile('MAE', fmtNum((oos.mae || 0) * 10000, 1) + ' bp', 'RMSE ' + fmtNum((oos.rmse || 0) * 10000, 1) + ' bp'),
            tile('Brier (P up)', fmtNum(oos.brier, 3), '0.25 = coin flip'),
        ].join('') : '';
        C.hbars(qs('#reg-bars'), (r.features || []).slice(0, 10).map((f) => ({
            label: f.label + ' (' + (f.unit === 'ratio' ? fmtSigned(f.value_pct / 100, 2) : fmtPct(f.value_pct, 2)) + ')', value: f.contribution_pct })),
            { fmt: (v) => fmtSigned(v, 3) + '%', valueLabel: 'Contribution', ariaLabel: 'Regression feature contributions' });
        const s = o.sentiment || {};
        qs('#sent-score').innerHTML = A.pill('score ' + fmtSigned(s.score, 0), A.cls(s.score) || 'neutral');
        C.hbars(qs('#sent-bars'), (s.factors || []).map((f) => ({ label: f.name, value: f.signal, note: f.note })),
            { fmt: (v) => fmtSigned(v, 2), valueLabel: 'Signal', ariaLabel: 'Sentiment factor signals' });
        const cues = ((payload.sentiment || {}).global || []);
        qs('#cue-table tbody').innerHTML = cues.map((q) => '<tr><td>' + esc(q.name) + ' <span class="faint tiny">' + esc(q.symbol) + '</span></td><td class="right">' + (q.available ? fmtNum(q.last, q.last > 1000 ? 1 : 3) : '—') + '</td>' +
            '<td class="right ' + A.cls(q.key === 'US10Y' ? q.change_bp : q.change_pct) + '">' + (q.available ? (q.key === 'US10Y' ? fmtSigned(q.change_bp, 1) + ' bp' : fmtPct(q.change_pct, 2)) : '—') + '</td><td class="small muted">' + esc(q.session_date || '') + '</td></tr>').join('');
        const tr = (payload.track_record || {})[sym] || { items: [], summary: {} };
        const sm = tr.summary || {};
        qs('#tr-tiles').innerHTML = [
            tile('Graded forecasts', fmtInt(sm.n || 0), 'journal since first run'),
            tile('Direction hit-rate', sm.hit_rate !== null && sm.hit_rate !== undefined ? fmtProb(sm.hit_rate, 1) : 'n/a', 'up / flat / down'),
            tile('Mean abs. error', sm.mae_pct !== null && sm.mae_pct !== undefined ? fmtNum(sm.mae_pct, 3) + '%' : 'n/a', 'RMSE ' + (sm.rmse_pct !== null && sm.rmse_pct !== undefined ? fmtNum(sm.rmse_pct, 3) + '%' : 'n/a')),
            tile('Brier score', sm.brier !== null && sm.brier !== undefined ? fmtNum(sm.brier, 3) : 'n/a', 'lower is better'),
            tile('Inside 1σ', sm.within_1sigma !== null && sm.within_1sigma !== undefined ? fmtProb(sm.within_1sigma) : 'n/a', 'ideal ≈ 68%'),
        ].join('');
        qs('#tr-table tbody').innerHTML = (tr.items || []).map((p) => '<tr><td>' + esc(A.fmtDay(p.target_date)) + '</td><td class="right">' + fmtNum(p.base_close, 1) + '</td>' +
            '<td class="right ' + A.cls(p.predicted_gap_pct) + '">' + fmtPct(p.predicted_gap_pct, 2) + '</td><td class="right">' + fmtNum(p.predicted_open, 1) + '</td>' +
            '<td class="right">' + (p.actual_open ? fmtNum(p.actual_open, 1) : '<span class="faint">pending</span>') + '</td><td class="right ' + A.cls(p.actual_gap_pct) + '">' + (p.actual_gap_pct !== null && p.actual_gap_pct !== undefined ? fmtPct(p.actual_gap_pct, 2) : '—') + '</td>' +
            '<td class="right">' + (p.abs_error_pct !== null && p.abs_error_pct !== undefined ? fmtNum(p.abs_error_pct, 3) + '%' : '—') + '</td>' +
            '<td>' + (p.direction_hit === null || p.direction_hit === undefined ? A.pill('open', 'info') : p.direction_hit ? A.pill('hit', 'up') : A.pill('miss', 'down')) + '</td><td>' + (p.used_gift ? 'yes' : 'no') + '</td></tr>').join('') ||
            '<tr><td colspan="9" class="empty">No journaled forecasts yet. Forecasts made before 09:15 IST are recorded automatically on Refresh.</td></tr>';
    }

    async function load() {
        let d;
        try { d = await A.api('/api/v1/market/opening'); } catch (e) { return; }
        payload = d;
        qs('#o-empty').classList.toggle('hidden', !d.empty);
        qs('#o-body').classList.toggle('hidden', !!d.empty);
        if (d.empty) return;
        qs('#o-sub').textContent = 'Generated ' + A.ago(d.generated_at) + '. Refresh again just before 09:15 IST for the sharpest forecast.';
        renderTabs(d.items);
        render();
    }
    document.addEventListener('qp:refreshed', load);
    load();
})();
