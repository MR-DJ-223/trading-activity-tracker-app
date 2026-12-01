/* Deep analysis page - renders the full quant payload for one symbol. */
(() => {
    'use strict';
    const A = window.AAP;
    const C = window.QPCharts;
    const { esc, fmtNum, fmtPct, fmtSigned, fmtProb, fmtInt, fmtCompact, qs, qsa } = A;
    const tabs = qs('#sym-tabs');
    let sym = tabs.dataset.current || 'NIFTY';
    let data = null;
    let chartApi = null;
    let oiApi = null;
    let pivMode = 'daily';

    function tile(label, value, sub, cls) {
        return '<div class="tile"><div class="tile-label"><span>' + esc(label) + '</span></div><div class="tile-value ' + (cls || '') + '">' + value + '</div>' +
            (sub ? '<div class="tile-meta"><span>' + sub + '</span></div>' : '') + '</div>';
    }

    function renderTabs() {
        const syms = A.config.tradable || ['NIFTY', 'SENSEX', 'BANKNIFTY', 'FINNIFTY'];
        tabs.innerHTML = syms.map((s) => '<button type="button" role="tab" data-s="' + esc(s) + '" aria-pressed="' + (s === sym) + '">' + esc(s) + '</button>').join('');
        qsa('button', tabs).forEach((b) => b.addEventListener('click', () => {
            sym = b.dataset.s;
            history.replaceState(null, '', '?symbol=' + encodeURIComponent(sym));
            renderTabs();
            load();
        }));
    }

    function renderStats(d) {
        const q = d.quote || {};
        const o = d.options || {};
        const cons = (d.algos || {}).consensus || {};
        const four = d.four_step || {};
        qs('#a-stats').innerHTML = [
            tile('LTP', '<span id="a-ltp" data-v="' + d.ltp + '">' + fmtNum(d.ltp, 2) + '</span>', '<span class="' + A.cls(q.change) + '">' + fmtSigned(q.change) + ' (' + fmtPct(q.pct_change) + ')</span>'),
            tile('Regime', esc((d.regime || {}).label || '—'), 'Hurst ' + fmtNum((d.regime || {}).hurst, 2) + ' · ADX ' + fmtNum((d.regime || {}).adx, 1)),
            tile('4-step verdict', '<span class="small">' + esc(four.verdict || '—') + '</span>', 'score ' + fmtSigned(four.score, 0) + ' / 3', four.tone),
            tile('7-algo consensus', esc(cons.verdict || '—'), 'score ' + fmtSigned(cons.scaled_score, 1) + ' / 7 · conf ' + fmtNum(cons.confidence, 0) + '%', A.verdictKind(cons.verdict)),
            tile('ATM IV / India VIX', fmtNum(o.atm_iv, 2) + '%', 'VIX ' + fmtNum(((d.volatility || {}).vix || {}).value, 2)),
            tile('PCR (OI) / Max pain', fmtNum(o.pcr, 2), 'max pain ' + fmtNum(o.max_pain, 0)),
            tile('Expected move (expiry)', o.expected_move ? '±' + fmtNum(o.expected_move.one_sigma, 0) : '—', o.straddle ? 'ATM straddle ' + fmtNum(o.straddle, 1) : ''),
            tile('1σ range (' + ((d.probabilities || {}).horizon || '') + ')', fmtNum(((d.probabilities || {}).range_1sigma || [])[0], 0) + ' – ' + fmtNum(((d.probabilities || {}).range_1sigma || [])[1], 0),
                'σ ' + fmtNum((d.volatility || {}).sigma_used_pct, 1) + '% (' + esc((d.volatility || {}).sigma_source || '') + ')'),
        ].join('');
    }

    function renderChart(d) {
        const piv = ((d.levels || {}).pivots || {}).daily || {};
        const opts = { zones: (d.levels || {}).zones || [], pivots: piv.classic || {}, ltp: d.ltp,
            showZones: qs('#t-zones').checked, showVwap: qs('#t-vwap').checked, showEma: qs('#t-ema').checked, showPivots: qs('#t-piv').checked };
        if (!chartApi) chartApi = C.candles(qs('#a-chart'), d.chart, opts);
        else chartApi.update(d.chart, opts);
        qs('#vwap-lab').textContent = (d.chart || {}).method || 'VWAP';
        qs('#a-chart-foot').textContent = ((d.chart || {}).method === 'TWAP' ? 'Index feed has no reliable volume, so the session line is a typical-price TWAP. ' : '') +
            'Prev session ' + (d.prev_session || {}).date + ': H ' + fmtNum((d.prev_session || {}).high) + ' L ' + fmtNum((d.prev_session || {}).low) + ' C ' + fmtNum((d.prev_session || {}).close) + '.';
    }

    function renderFour(d) {
        const f = d.four_step || {};
        qs('#four-verdict').innerHTML = A.pill(f.verdict || '—', f.tone === 'up' ? 'up' : f.tone === 'down' ? 'down' : f.tone === 'warn' ? 'warn' : 'neutral');
        qs('#four-steps').innerHTML = (f.steps || []).map((s) => {
            const m = s.metrics || {};
            let kv = '';
            if (s.step === 1) kv = ['PP', 'R1', 'S1', 'H3', 'L3', 'TC', 'BC'].map((k) => '<dt>' + k + '</dt><dd>' + fmtNum(m[k], 1) + '</dd>').join('');
            if (s.step === 2) kv = '<dt>PCR (OI)</dt><dd>' + fmtNum(m.pcr_oi, 2) + '</dd>' + (m.max_pain ? '<dt>Max pain</dt><dd>' + fmtNum(m.max_pain, 0) + '</dd><dt>Call wall</dt><dd>' + fmtNum(m.call_wall, 0) + '</dd><dt>Put wall</dt><dd>' + fmtNum(m.put_wall, 0) + '</dd><dt>Writers</dt><dd>' + esc(m.writers_bias || '—') + '</dd>' : '');
            if (s.step === 3) kv = '<dt>ADX</dt><dd>' + fmtNum(m.adx, 1) + '</dd><dt>+DI / -DI</dt><dd>' + fmtNum(m.plus_di, 1) + ' / ' + fmtNum(m.minus_di, 1) + '</dd><dt>ATR(14) 5m</dt><dd>' + fmtNum(m.atr14_5m, 1) + '</dd><dt>ATR(14) daily</dt><dd>' + fmtNum(m.atr14_daily, 1) + '</dd><dt>India VIX</dt><dd>' + fmtNum(m.vix, 2) + '</dd>';
            if (s.step === 4) {
                kv = '<dt>Strike</dt><dd>' + fmtNum(m.atm_strike, 0) + ' ' + esc(m.option || '') + '</dd><dt>Premium</dt><dd>' + fmtNum(m.premium, 2) + '</dd>' +
                    '<dt>Stop / Target</dt><dd>' + fmtNum((m.intraday || {}).stop, 1) + ' / ' + fmtNum((m.intraday || {}).target, 1) + '</dd>' +
                    (m.breakeven_points !== undefined ? '<dt>Breakeven premium</dt><dd>' + fmtNum(m.breakeven_premium, 2) + ' (+' + fmtNum(m.breakeven_points, 2) + ')</dd><dt>Charges / lot RT</dt><dd>' + A.fmtInr(m.round_trip_charges, 2) + '</dd><dt>Spot move to BE</dt><dd>' + fmtNum(m.spot_move_to_breakeven, 1) + ' pts</dd>' : '');
            }
            return '<div class="step-card ' + esc(s.verdict) + '"><div class="step-n">Step ' + s.step + '</div><h3>' + esc(s.title) + '</h3>' +
                '<div class="row between">' + A.pill(s.verdict, A.verdictKind(s.verdict) === 'neutral' && s.verdict === 'PLAN' ? 'info' : A.verdictKind(s.verdict)) + (s.proxy ? A.pill('price proxy', 'warn') : '') + '</div>' +
                '<p class="small muted">' + esc(s.rationale) + '</p><dl class="kv small">' + kv + '</dl></div>';
        }).join('');
    }

    function renderAlgos(d) {
        const al = d.algos || {};
        const cons = al.consensus || {};
        const cal = al.calibration || {};
        qs('#algo-verdict').innerHTML = A.pill(cons.verdict || '—', A.verdictKind(cons.verdict));
        qs('#algo-sub').textContent = 'weights: ' + (al.weight_mode || 'manual') + ' · bulls ' + (cons.bulls || 0) + ' · bears ' + (cons.bears || 0) + ' · neutral ' + (cons.neutral || 0);
        const mark = qs('#algo-score .mark');
        mark.style.left = (50 + (cons.scaled_score || 0) / 7 * 50) + '%';
        qs('#algo-table tbody').innerHTML = (al.items || []).map((a) => {
            const st = (cal.per_algo || {})[a.id] || {};
            return '<tr><td>' + a.id + '</td><td><b>' + esc(a.name) + '</b><div class="tiny faint">' + esc(a.rationale) + '</div></td><td>' + A.signalPill(a.signal) + '</td>' +
                '<td class="small">' + esc(a.metric_value) + '</td><td class="right">' + (st.hit_rate !== null && st.hit_rate !== undefined ? fmtProb(st.hit_rate, 1) + ' <span class="faint">(' + st.n + ')</span>' : '—') + '</td>' +
                '<td class="right">' + (a.enabled ? fmtNum((al.weights_used || {})[a.id] !== undefined ? al.weights_used[a.id] : a.weight, 2) : '<span class="faint">off</span>') + '</td></tr>';
        }).join('');
        const order = ['STRONG BUY (CE)', 'BUY (CE)', 'SIDEWAYS / NO TRADE', 'SELL (PE)', 'STRONG SELL (PE)'];
        qs('#bucket-table tbody').innerHTML = cal.available ? order.map((k) => {
            const b = (cal.buckets || {})[k] || {};
            const isCur = k === cons.verdict;
            return '<tr class="' + (isCur ? 'atm' : '') + '"><td>' + A.pill(k, A.verdictKind(k)) + (isCur ? ' <span class="tiny">← now</span>' : '') + '</td><td class="right">' + fmtInt(b.n) + '</td>' +
                '<td class="right">' + (b.hit_rate !== null && b.hit_rate !== undefined ? fmtProb(b.hit_rate, 1) : (b.p_up !== null && b.p_up !== undefined ? 'up ' + fmtProb(b.p_up, 1) : '—')) + '</td>' +
                '<td class="right ' + A.cls(b.avg_fwd_bps) + '">' + (b.avg_fwd_bps !== null && b.avg_fwd_bps !== undefined ? fmtSigned(b.avg_fwd_bps, 1) + ' bp' : '—') + '</td></tr>';
        }).join('') : '<tr><td colspan="4" class="empty">' + esc(cal.reason || 'Calibration unavailable') + '</td></tr>';
        qs('#calib-foot').textContent = cal.available ? ('Measured over ' + cal.sessions + ' sessions (' + fmtInt(cal.bars) + ' bars), horizon ' + cal.horizon_bars * 5 + ' min. Base rate of an up move: ' + fmtProb(cal.base_rate_up, 1) + '. Edge = hit-rate minus 50%.') : '';
    }

    function renderZones(d) {
        const zones = ((d.levels || {}).zones || []).slice().sort((a, b) => b.mid - a.mid);
        qs('#zones-sub').textContent = 'touch probability over the ' + ((d.probabilities || {}).horizon || 'session') + ' (GBM reflection principle, σ from ' + ((d.volatility || {}).sigma_source || '') + ')';
        qs('#zone-table tbody').innerHTML = zones.map((z) => '<tr><td class="nowrap"><b>' + fmtNum(z.low, 0) + ' – ' + fmtNum(z.high, 0) + '</b></td>' +
            '<td>' + A.pill(z.kind === 'at_price' ? 'at price' : z.kind, z.kind === 'support' ? 'up' : z.kind === 'resistance' ? 'down' : 'info') + '</td>' +
            '<td><div class="row"><div class="meter flex-1"><span data-w="' + z.strength / 100 + '"></span></div><span class="tiny">' + fmtInt(z.strength) + '</span></div></td>' +
            '<td class="right ' + A.cls(z.distance_pts) + '">' + fmtSigned(z.distance_pts, 0) + '<div class="tiny faint">' + fmtPct(z.distance_pct) + (z.distance_atr !== null ? ' · ' + fmtNum(z.distance_atr, 1) + ' ATR' : '') + '</div></td>' +
            '<td class="right">' + fmtProb(z.touch_prob) + '</td><td class="methods" title="' + esc((z.sources || []).join(', ')) + '">' + (z.sources || []).slice(0, 4).map((s) => '<span class="chip">' + esc(s) + '</span>').join('') +
            ((z.sources || []).length > 4 ? '<span class="chip">+' + ((z.sources || []).length - 4) + '</span>' : '') + '</td></tr>').join('');
        qsa('#zone-table .meter').forEach((m) => A.setMeter(m, parseFloat(m.querySelector('span').dataset.w)));
    }

    function renderPivots(d) {
        const P = (d.levels || {}).pivots || {};
        const set = P[pivMode];
        const range = pivMode === 'daily' ? d.prev_session : P[pivMode + '_range'];
        qs('#piv-sub').textContent = range ? 'from ' + (range.date || (range.from + ' → ' + range.to)) + ': H ' + fmtNum(range.high, 1) + ' L ' + fmtNum(range.low, 1) + ' C ' + fmtNum(range.close, 1) : '';
        const thead = qs('#piv-table thead');
        const tbody = qs('#piv-table tbody');
        if (!set) { thead.innerHTML = ''; tbody.innerHTML = '<tr><td class="empty">Not enough history</td></tr>'; return; }
        const cols = ['S3', 'S2', 'S1', 'PP', 'R1', 'R2', 'R3'];
        thead.innerHTML = '<tr><th>Method</th>' + cols.map((c) => '<th class="right">' + c + '</th>').join('') + '</tr>';
        const rowsDef = [['Classic', set.classic], ['Fibonacci', set.fibonacci], ['Woodie', set.woodie], ['DeMark', set.demark],
            ['Camarilla', set.camarilla ? { S3: set.camarilla.L4, S2: set.camarilla.L3, S1: set.camarilla.L2, PP: null, R1: set.camarilla.H2, R2: set.camarilla.H3, R3: set.camarilla.H4 } : null]];
        tbody.innerHTML = rowsDef.filter((r) => r[1]).map(([name, v]) => '<tr><td><b>' + name + '</b>' + (name === 'Camarilla' ? '<div class="tiny faint">L4 L3 L2 · H2 H3 H4</div>' : '') + '</td>' +
            cols.map((c) => '<td class="right ' + (c[0] === 'S' ? 'up' : c[0] === 'R' ? 'down' : '') + '">' + (v[c] !== undefined && v[c] !== null ? fmtNum(v[c], 1) : '—') + '</td>').join('') + '</tr>').join('');
        const cpr = set.cpr || {};
        const ps = (d.levels || {}).profile_session || {};
        const p5 = (d.levels || {}).profile_5d || {};
        qs('#profile-kv').innerHTML = '<dt>CPR (TC / pivot / BC)</dt><dd>' + fmtNum(cpr.tc, 1) + ' / ' + fmtNum(cpr.pivot, 1) + ' / ' + fmtNum(cpr.bc, 1) + ' <span class="faint">(' + fmtNum(cpr.width_pct, 3) + '%)</span></dd>' +
            '<dt>Session profile (' + esc(ps.kind || '') + ') POC · VAH · VAL</dt><dd>' + fmtNum(ps.poc, 0) + ' · ' + fmtNum(ps.vah, 0) + ' · ' + fmtNum(ps.val, 0) + '</dd>' +
            '<dt>5-day profile POC · VAH · VAL</dt><dd>' + fmtNum(p5.poc, 0) + ' · ' + fmtNum(p5.vah, 0) + ' · ' + fmtNum(p5.val, 0) + '</dd>' +
            '<dt>KDE swing clusters (daily)</dt><dd>' + ((d.levels || {}).kde_daily || []).slice(0, 4).map((k) => fmtNum(k.price, 0)).join(' · ') + '</dd>';
    }

    function renderOptions(d) {
        const o = d.options;
        const card = qs('#opt-card');
        if (!o) {
            qs('#opt-sub').textContent = 'Option chain unavailable for this symbol right now (the 4-step pipeline used a price proxy).';
            qs('#opt-stats').innerHTML = '';
            ['#oi-chart', '#gex-chart', '#smile-chart'].forEach((id) => { qs(id).innerHTML = '<div class="empty">Option chain unavailable</div>'; });
            qs('#greeks-table tbody').innerHTML = '';
            qs('#buildup-notes').textContent = '';
            return;
        }
        card.classList.remove('hidden');
        qs('#opt-sub').textContent = 'expiry ' + A.fmtDay(o.expiry) + ' (' + fmtNum(o.days_to_expiry, 1) + ' days) · ' + (o.source || '') + ' · ' + (o.timestamp || '') + (o.is_cached ? ' · CACHED' : '');
        const b = o.buildup || {};
        qs('#opt-bias').innerHTML = A.pill('Writers: ' + (b.bias || '—'), A.verdictKind(b.bias));
        const w = o.walls || {};
        qs('#opt-stats').innerHTML = [
            tile('PCR OI / ΔOI / Vol', fmtNum(o.pcr, 2), 'ΔOI ' + fmtNum(o.pcr_chg_oi, 2) + ' · vol ' + fmtNum(o.pcr_volume, 2)),
            tile('Max pain', fmtNum(o.max_pain, 0), 'spot ' + fmtSigned(d.ltp - (o.max_pain || d.ltp), 0) + ' pts away'),
            tile('Call walls (resistance)', (w.resistance || []).map((x) => fmtInt(x.strike)).join(' · ') || '—', 'top OI above spot'),
            tile('Put walls (support)', (w.support || []).map((x) => fmtInt(x.strike)).join(' · ') || '—', 'top OI below spot'),
            tile('ATM straddle', fmtNum(o.straddle, 1), 'CE ' + fmtNum(o.atm_ce_ltp, 1) + ' + PE ' + fmtNum(o.atm_pe_ltp, 1) + ' @ ' + fmtInt(o.atm_strike)),
            tile('Parity forward', fmtNum(o.forward, 1), 'implied carry ' + fmtPct(o.implied_carry_pct, 2)),
            tile('Net GEX', o.gex && o.gex.total_cr !== null ? fmtNum(o.gex.total_cr, 1) + ' Cr' : '—', 'gamma flip ' + fmtNum(o.gex && o.gex.flip, 0)),
            tile('Total OI C / P', fmtCompact(o.total_ce_oi) + ' / ' + fmtCompact(o.total_pe_oi), 'Δ ' + fmtSigned(o.ce_oi_change, 0) + ' / ' + fmtSigned(o.pe_oi_change, 0)),
        ].join('');
        const mode = (qsa('#oi-mode button').find((x) => x.getAttribute('aria-pressed') === 'true') || {}).dataset;
        const oiOpts = { mode: mode ? mode.m : 'oi', spot: d.ltp, maxPain: o.max_pain, atm: o.atm_strike };
        if (!oiApi) oiApi = C.oiChart(qs('#oi-chart'), o.oi_profile || [], oiOpts);
        else oiApi.update(o.oi_profile || [], oiOpts);
        const g = o.gex || {};
        C.columns(qs('#gex-chart'), (g.by_strike || []).map((r) => ({ label: r.strike, value: r.gex_cr })), { height: 300, valueLabel: 'GEX (Rs cr / 1%)', marker: g.flip ? { value: g.flip, label: 'flip ' + fmtNum(g.flip, 0) } : null, ariaLabel: 'Gamma exposure by strike' });
        C.line(qs('#smile-chart'), [
            { name: 'Call IV', color: C.css('--series-1'), points: (o.smile || []).filter((s) => s.ce_iv).map((s) => [s.strike, s.ce_iv]) },
            { name: 'Put IV', color: C.css('--series-2'), points: (o.smile || []).filter((s) => s.pe_iv).map((s) => [s.strike, s.pe_iv]) },
        ], { height: 220, xLabel: 'Strike', xFmt: (v) => fmtNum(v, 0), yFmt: (v) => fmtNum(v, 1) + '%', markers: [{ x: d.ltp, label: 'spot' }], ariaLabel: 'Implied volatility smile' });
        qs('#buildup-notes').innerHTML = '<b>OI build-up near ATM</b><ul>' + ((b.notes || []).map((n) => '<li>' + esc(n) + '</li>').join('') || '<li>No dominant writer activity</li>') + '</ul>' +
            '<div class="small mt-sm">Put writing ' + fmtCompact(b.put_writing) + ' · Call writing ' + fmtCompact(b.call_writing) + ' · Call covering ' + fmtCompact(b.call_covering) + ' · Put covering ' + fmtCompact(b.put_covering) + '</div>';
        qs('#greeks-table tbody').innerHTML = (o.greeks || []).map((r) => {
            const c = r.ce || {}, p = r.pe || {};
            return '<tr class="' + (r.strike === o.atm_strike ? 'atm' : '') + '"><td class="right">' + fmtNum(c.delta, 3) + '</td><td class="right">' + fmtNum(c.gamma, 5) + '</td><td class="right">' + fmtNum(c.theta, 2) + '</td><td class="right">' + fmtNum(c.vega, 2) + '</td><td class="right">' + fmtNum(c.iv, 1) + '</td><td class="right"><b>' + fmtNum(c.price, 2) + '</b></td>' +
                '<td class="center"><b>' + fmtInt(r.strike) + '</b></td>' +
                '<td class="right"><b>' + fmtNum(p.price, 2) + '</b></td><td class="right">' + fmtNum(p.iv, 1) + '</td><td class="right">' + fmtNum(p.vega, 2) + '</td><td class="right">' + fmtNum(p.theta, 2) + '</td><td class="right">' + fmtNum(p.delta, 3) + '</td></tr>';
        }).join('');
    }

    function renderVolRegime(d) {
        const v = d.volatility || {};
        const rv = v.realized_pct || {};
        const g = v.garch || {};
        qs('#vol-kv').innerHTML = '<dt>ATR(14) daily</dt><dd>' + fmtNum(v.atr14_daily, 1) + ' (' + fmtNum(v.atr_pct_daily, 2) + '%)</dd>' +
            '<dt>Close-to-close 20d</dt><dd>' + fmtNum(rv.cc_20d, 1) + '%</dd><dt>Parkinson 20d</dt><dd>' + fmtNum(rv.parkinson_20d, 1) + '%</dd>' +
            '<dt>Garman-Klass 20d</dt><dd>' + fmtNum(rv.garman_klass_20d, 1) + '%</dd><dt>Rogers-Satchell 20d</dt><dd>' + fmtNum(rv.rogers_satchell_20d, 1) + '%</dd>' +
            '<dt>Yang-Zhang 20d</dt><dd>' + fmtNum(rv.yang_zhang_20d, 1) + '%</dd><dt>Intraday (5m) realized</dt><dd>' + fmtNum(rv.intraday_5m, 1) + '%</dd>' +
            '<dt>' + esc(g.model || 'GARCH') + ' next-day σ</dt><dd>' + fmtNum(g.sigma_next_pct, 2) + '% (≈ ' + fmtNum(v.garch_range_pts, 0) + ' pts)</dd>' +
            '<dt>GARCH α / β / persistence</dt><dd>' + fmtNum(g.alpha, 3) + ' / ' + fmtNum(g.beta, 3) + ' / ' + fmtNum(g.persistence, 3) + '</dd>' +
            '<dt>Long-run vol · half-life</dt><dd>' + fmtNum(g.long_run_ann_vol_pct, 1) + '% · ' + fmtNum(g.half_life_days, 1) + ' d</dd>' +
            (v.vix ? '<dt>India VIX · 1-day move</dt><dd>' + fmtNum(v.vix.value, 2) + ' · ' + (v.vix.implied_1d_move_pts ? '±' + fmtNum(v.vix.implied_1d_move_pts, 0) + ' pts' : 'n/a') + '</dd><dt>Variance risk premium</dt><dd>' + fmtSigned(v.vix.vrp, 1) + ' vol pts</dd>' : '');
        const r = d.regime || {};
        qs('#regime-pill').innerHTML = A.pill(r.label || '—', 'info');
        const vr = r.variance_ratio || {};
        const kd = r.kalman_daily || {}, ki = r.kalman_intraday || {};
        qs('#reg-kv').innerHTML = '<dt>Hurst exponent (R/S)</dt><dd>' + fmtNum(r.hurst, 3) + '</dd><dt>Variance ratio VR(5) · z*</dt><dd>' + fmtNum(vr.vr, 3) + ' · ' + fmtNum(vr.z, 2) + '</dd>' +
            '<dt>Efficiency ratio (10)</dt><dd>' + fmtNum(r.efficiency_ratio, 2) + '</dd><dt>ADX (5m)</dt><dd>' + fmtNum(r.adx, 1) + '</dd>' +
            '<dt>Squeeze</dt><dd>' + (r.squeeze_on ? 'ON (compression)' : 'off') + ' · mom ' + fmtNum(r.squeeze_momentum, 1) + '</dd>' +
            '<dt>Kalman slope t (daily)</dt><dd class="' + A.cls(kd.t) + '">' + fmtNum(kd.t, 2) + ' → P(up) ' + fmtProb(kd.prob_up) + '</dd>' +
            '<dt>Kalman slope t (5m)</dt><dd class="' + A.cls(ki.t) + '">' + fmtNum(ki.t, 2) + ' → P(up) ' + fmtProb(ki.prob_up) + '</dd>';
        const h = r.hmm;
        qs('#hmm-block').innerHTML = h ? '<div class="small muted mb-sm">Hidden Markov regimes (daily, ' + h.n + ' days) - current: <b>' + esc(h.current) + '</b></div>' +
            h.states.map((s) => '<div class="row small"><span class="nowrap">' + esc(s.label) + '</span><div class="meter flex-1 ' + (s.label === 'Bull' ? 'up' : s.label === 'Bear' ? 'down' : '') + '"><span data-w="' + s.prob_next + '"></span></div><span class="tiny">' + fmtProb(s.prob_next) + ' next · μ ' + fmtSigned(s.mean, 2) + '% σ ' + fmtNum(s.vol, 2) + '%</span></div>').join('') : '<div class="faint small">HMM needs more history</div>';
        qsa('#hmm-block .meter').forEach((m) => A.setMeter(m, parseFloat(m.querySelector('span').dataset.w)));
        const ns = d.next_session || {};
        const e = ns.ensemble || {};
        const lg = ns.logistic || {};
        const oos = lg.oos || {};
        qs('#ns-pill').innerHTML = A.pill(e.label || '—', A.verdictKind(e.label));
        qs('#ns-block').innerHTML = '<div class="center"><div class="hero-value ' + (e.p_up >= 0.55 ? 'up' : e.p_up <= 0.45 ? 'down' : '') + '">' + fmtProb(e.p_up) + '</div><div class="muted small">probability next session closes higher</div></div>' +
            '<div class="table-wrap mt-sm"><table class="data-table"><thead><tr><th>Component</th><th class="right">P(up)</th><th class="right">Weight</th></tr></thead><tbody>' +
            (e.components || []).map((c) => '<tr><td>' + esc(c.name) + '<div class="tiny faint">' + esc(c.evidence) + '</div></td><td class="right">' + fmtProb(c.p_up) + '</td><td class="right">' + fmtNum(c.weight, 2) + '</td></tr>').join('') + '</tbody></table></div>' +
            (lg.available ? '<div class="note mt-sm">Walk-forward logistic (out-of-sample, ' + fmtInt(oos.n) + ' days): accuracy <b>' + fmtProb(oos.accuracy, 1) + '</b> vs base rate ' + fmtProb(oos.base_rate, 1) + ', AUC <b>' + fmtNum(oos.auc, 3) + '</b>, Brier ' + fmtNum(oos.brier, 3) + ', p-value ' + fmtNum(oos.p_value, 3) + '. Daily direction is close to a coin-flip in efficient markets - weights shrink automatically when evidence is weak.</div>' : '<div class="faint small mt-sm">' + esc(lg.reason || '') + '</div>');
    }

    function renderProvenance(d) {
        const meta = d.data_meta || {};
        const rows = Object.keys(meta).map((k) => {
            const m = meta[k] || {};
            return '<tr><td>' + esc(k) + '</td><td>' + esc(String(m.provider || '—').toUpperCase()) + (m.fallback_used ? ' ' + A.pill('fallback', 'warn') : '') + (m.is_cached ? ' ' + A.pill('cached', 'warn') : '') + '</td><td class="right">' + (m.rows !== undefined ? fmtInt(m.rows) : '—') + '</td><td>' + esc(m.collected_at ? A.ago(m.collected_at) : '') + '</td><td class="small">' + esc(m.error || m.fallback_reason || '') + '</td></tr>';
        }).join('');
        qs('#prov-block').innerHTML = '<div class="table-wrap"><table class="data-table"><thead><tr><th>Dataset</th><th>Source</th><th class="right">Rows</th><th>Collected</th><th>Notes</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
            ((d.warnings || []).length ? '<div class="note warn"><b>Warnings</b><ul>' + d.warnings.map((w) => '<li>' + esc(w) + '</li>').join('') + '</ul></div>' : '<div class="note">No warnings for this run.</div>');
    }

    function render(d) {
        data = d;
        qs('#a-name').textContent = d.name;
        qs('#a-sub').textContent = 'Computed ' + A.ago(d.computed_at) + ' · trading session ' + A.fmtDay(d.trade_session) + ' · source ' + String(d.provider || '').toUpperCase();
        renderStats(d);
        renderChart(d);
        renderFour(d);
        renderAlgos(d);
        renderZones(d);
        renderPivots(d);
        renderOptions(d);
        renderVolRegime(d);
        renderProvenance(d);
    }

    async function load() {
        qs('#a-chart').classList.add('loading');
        let d;
        try { d = await A.api('/api/v1/market/analysis/' + encodeURIComponent(sym)); } catch (e) { return; } finally { qs('#a-chart').classList.remove('loading'); }
        const empty = !!d.empty;
        qs('#a-empty').classList.toggle('hidden', !empty);
        qs('#a-body').classList.toggle('hidden', empty);
        if (!empty) render(d);
    }

    ['#t-zones', '#t-vwap', '#t-ema', '#t-piv'].forEach((id) => qs(id).addEventListener('change', () => { if (data) renderChart(data); }));
    qsa('#piv-tabs button').forEach((b) => b.addEventListener('click', () => {
        pivMode = b.dataset.p;
        qsa('#piv-tabs button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
        if (data) renderPivots(data);
    }));
    qsa('#oi-mode button').forEach((b) => b.addEventListener('click', () => {
        qsa('#oi-mode button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
        if (data && data.options && oiApi) oiApi.update(null, { mode: b.dataset.m });
    }));
    document.addEventListener('qp:refreshed', load);
    document.addEventListener('qp:live', (e) => {
        const q = e.detail && e.detail.quotes && e.detail.quotes[sym];
        const el = qs('#a-ltp');
        if (q && el) A.setNum(el, q.ltp, (v) => fmtNum(v, 2));
    });
    renderTabs();
    load();
})();
