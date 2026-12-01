/* QuantPulse India - dependency-free SVG charts (window.QPCharts).
   Spec: 2px lines, <=24px bars with 4px rounded data-ends, hairline solid grids, crosshair / per-mark
   tooltips (textContent only), legends for >=2 series, theme-aware colours, ResizeObserver re-render. */
(() => {
    'use strict';
    const NS = 'http://www.w3.org/2000/svg';
    const A = () => window.AAP;

    function el(tag, attrs, parent) {
        const e = document.createElementNS(NS, tag);
        if (attrs) Object.keys(attrs).forEach((k) => { if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k]); });
        if (parent) parent.appendChild(e);
        return e;
    }
    function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
    function niceStep(range, count) {
        const raw = range / Math.max(1, count);
        const mag = Math.pow(10, Math.floor(Math.log10(raw)));
        const norm = raw / mag;
        return (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
    }
    function ticks(min, max, count) {
        if (!(max > min)) return [min];
        const step = niceStep(max - min, count);
        const out = [];
        for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-6; v += step) out.push(Number(v.toFixed(10)));
        return out;
    }
    function fmtAxis(v) {
        const a = Math.abs(v);
        if (a >= 1e7) return (v / 1e7).toFixed(1) + 'Cr';
        if (a >= 1e5) return (v / 1e5).toFixed(1) + 'L';
        if (a >= 1000) return Math.round(v).toLocaleString('en-IN');
        if (a >= 10) return v.toLocaleString('en-IN', { maximumFractionDigits: 1 });
        return v.toLocaleString('en-IN', { maximumFractionDigits: 2 });
    }
    function widthOf(c) { return Math.max(260, Math.floor(c.getBoundingClientRect().width || c.clientWidth || 600)); }
    function clear(c) { while (c.firstChild) c.removeChild(c.firstChild); }
    function emptyMsg(c, msg, h) {
        clear(c);
        const d = document.createElement('div');
        d.className = 'empty';
        d.style.minHeight = (h || 160) + 'px';
        d.textContent = msg || 'No data yet';
        c.appendChild(d);
    }
    function tooltipOf(c) {
        let t = c.querySelector(':scope > .chart-tooltip');
        if (!t) { t = document.createElement('div'); t.className = 'chart-tooltip'; c.appendChild(t); }
        return t;
    }
    function fillTip(tip, title, rows) {
        while (tip.firstChild) tip.removeChild(tip.firstChild);
        const h = document.createElement('div');
        h.className = 'tt-title';
        h.textContent = title;
        tip.appendChild(h);
        rows.forEach((r) => {
            const row = document.createElement('div');
            row.className = 'tt-row';
            const lab = document.createElement('span');
            if (r.color) {
                const k = document.createElement('i');
                k.className = 'tt-key';
                k.style.background = r.color;
                lab.appendChild(k);
            }
            lab.appendChild(document.createTextNode(r.label));
            const val = document.createElement('b');
            val.textContent = r.value;
            row.append(lab, val);
            tip.appendChild(row);
        });
    }
    function placeTip(c, tip, x, y) {
        const cw = c.clientWidth;
        const tw = tip.offsetWidth || 160;
        const th = tip.offsetHeight || 80;
        let left = x + 14;
        if (left + tw > cw - 4) left = x - tw - 14;
        tip.style.left = Math.max(4, left) + 'px';
        tip.style.top = Math.max(4, y - th / 2) + 'px';
        tip.classList.add('show');
    }
    function observe(c, render) {
        let lastW = 0;
        const run = () => { const w = widthOf(c); if (Math.abs(w - lastW) > 4) { lastW = w; render(); } };
        if (window.ResizeObserver) {
            const ro = new ResizeObserver(() => requestAnimationFrame(run));
            ro.observe(c);
        } else {
            window.addEventListener('resize', run);
        }
        document.addEventListener('qp:theme', () => render());
        lastW = widthOf(c);
    }
    function roundedBar(parent, x, y0, y1, w, color, radius) {
        // 4px rounded data-end, square at the baseline
        const r = Math.min(radius === undefined ? 4 : radius, w / 2, Math.abs(y1 - y0));
        const top = Math.min(y0, y1), bot = Math.max(y0, y1);
        const up = y1 < y0;
        let d;
        if (r <= 0.5) d = 'M' + x + ',' + top + 'h' + w + 'V' + bot + 'h' + (-w) + 'Z';
        else if (up) d = 'M' + x + ',' + bot + 'V' + (top + r) + 'Q' + x + ',' + top + ' ' + (x + r) + ',' + top + 'H' + (x + w - r) + 'Q' + (x + w) + ',' + top + ' ' + (x + w) + ',' + (top + r) + 'V' + bot + 'Z';
        else d = 'M' + x + ',' + top + 'V' + (bot - r) + 'Q' + x + ',' + bot + ' ' + (x + r) + ',' + bot + 'H' + (x + w - r) + 'Q' + (x + w) + ',' + bot + ' ' + (x + w) + ',' + (bot - r) + 'V' + top + 'Z';
        return el('path', { d, fill: color }, parent);
    }
    function istLabel(t) {
        const p = A().istParts(t);
        const M = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
        return { day: String(p.d).padStart(2, '0') + ' ' + M[p.mo], time: String(p.h).padStart(2, '0') + ':' + String(p.mi).padStart(2, '0'), key: p.y * 10000 + p.mo * 100 + p.d, h: p.h, mi: p.mi };
    }

    // ================================================================== candlestick + overlays
    function candles(c, chart, opts) {
        const state = { chart, opts: Object.assign({ height: 430, showZones: true, showVwap: true, showEma: true, showPivots: true }, opts || {}) };
        function render() {
            clear(c);
            const data = (state.chart && state.chart.candles) || [];
            const o = state.opts;
            if (!data.length) { emptyMsg(c, 'No intraday candles yet - press Refresh', o.height); return; }
            const W = widthOf(c), H = o.height;
            const m = { l: 6, r: 70, t: 12, b: 26 };
            const pw = W - m.l - m.r, ph = H - m.t - m.b;
            const n = data.length;
            let lo = Infinity, hi = -Infinity;
            data.forEach((d) => { lo = Math.min(lo, d[3]); hi = Math.max(hi, d[2]); });
            if (o.showVwap && state.chart.upper1) {
                state.chart.upper1.forEach((v) => { if (v !== null) hi = Math.max(hi, v); });
                state.chart.lower1.forEach((v) => { if (v !== null) lo = Math.min(lo, v); });
            }
            const padY = (hi - lo) * 0.06 || 1;
            lo -= padY; hi += padY;
            const x = (i) => m.l + (i + 0.5) * pw / n;
            const y = (v) => m.t + (hi - v) / (hi - lo) * ph;
            const bw = Math.max(1, Math.min(9, pw / n * 0.64));
            const up = css('--up-fill'), dn = css('--down-fill');
            const last = data[n - 1];
            const svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, height: H, role: 'img',
                'aria-label': 'Candlestick chart, ' + n + ' five-minute bars, last ' + A().fmtNum(last[4]) }, c);
            const gGrid = el('g', null, svg);
            ticks(lo, hi, 6).forEach((t) => {
                el('line', { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: 'grid-line' }, gGrid);
                const tx = el('text', { x: W - m.r + 8, y: y(t) + 4 }, gGrid);
                tx.textContent = fmtAxis(t);
            });
            let prevKey = null;
            data.forEach((d, i) => {
                const lab = istLabel(d[0]);
                if (lab.key !== prevKey) {
                    if (i > 0) el('line', { x1: x(i) - pw / n / 2, x2: x(i) - pw / n / 2, y1: m.t, y2: H - m.b, class: 'axis-line', opacity: 0.6 }, gGrid);
                    const tx = el('text', { x: x(i) + 2, y: H - 8 }, gGrid);
                    tx.textContent = lab.day;
                    prevKey = lab.key;
                } else if (lab.mi === 0 && (lab.h === 11 || lab.h === 13 || lab.h === 15) && pw / n * 75 > 160) {
                    const tx = el('text', { x: x(i), y: H - 8, 'text-anchor': 'middle', opacity: 0.8 }, gGrid);
                    tx.textContent = lab.time;
                }
            });
            el('line', { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, class: 'axis-line' }, gGrid);

            const gZones = el('g', null, svg);
            if (o.showZones && o.zones) {
                o.zones.forEach((z) => {
                    if (z.high < lo || z.low > hi) return;
                    const col = z.kind === 'support' ? up : (z.kind === 'resistance' ? dn : css('--accent'));
                    const y0 = y(Math.min(hi, z.high)), y1 = y(Math.max(lo, z.low));
                    const r = el('rect', { x: m.l, y: y0, width: pw, height: Math.max(2, y1 - y0), fill: col, opacity: 0.06 + 0.10 * (z.strength || 0) / 100 }, gZones);
                    r.appendChild(el('title')).textContent = (z.kind || '') + ' ' + A().fmtNum(z.low, 0) + '–' + A().fmtNum(z.high, 0) + ' (strength ' + Math.round(z.strength || 0) + ')';
                    if ((z.strength || 0) >= 35 && z.mid > lo && z.mid < hi) {
                        const t = el('text', { x: m.l + 6, y: y(z.mid) - 3, opacity: 0.9 }, gZones);
                        t.textContent = (z.kind === 'support' ? 'S ' : z.kind === 'resistance' ? 'R ' : '• ') + A().fmtNum(z.mid, 0) + ' · ' + Math.round(z.strength);
                    }
                });
            }
            if (o.showPivots && o.pivots) {
                ['S2', 'S1', 'PP', 'R1', 'R2'].forEach((k) => {
                    const v = o.pivots[k];
                    if (v === undefined || v < lo || v > hi) return;
                    el('line', { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: css('--axis'), 'stroke-width': 1 }, gZones);
                    const t = el('text', { x: W - m.r - 4, y: y(v) - 3, 'text-anchor': 'end' }, gZones);
                    t.textContent = k + ' ' + A().fmtNum(v, 0);
                });
            }
            const s4 = css('--series-4');
            if (o.showVwap && state.chart.vwap) {
                const u1 = state.chart.upper1, l1 = state.chart.lower1;
                let top = '', bot = '';
                for (let i = 0; i < n; i++) {
                    if (u1[i] === null || l1[i] === null) continue;
                    top += (top ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(u1[i]).toFixed(1);
                }
                for (let i = n - 1; i >= 0; i--) {
                    if (u1[i] === null || l1[i] === null) continue;
                    bot += 'L' + x(i).toFixed(1) + ',' + y(l1[i]).toFixed(1);
                }
                if (top) el('path', { d: top + bot + 'Z', fill: s4, opacity: 0.08 }, svg);
                [['upper2', 0.45, 1], ['lower2', 0.45, 1], ['vwap', 1, 2]].forEach(([key, op, sw]) => {
                    const arr = state.chart[key] || [];
                    let d = '', pen = false, prevDay = null;
                    arr.forEach((v, i) => {
                        const day = istLabel(data[i][0]).key;
                        if (v === null || day !== prevDay) pen = false;
                        prevDay = day;
                        if (v === null) return;
                        d += (pen ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(v).toFixed(1);
                        pen = true;
                    });
                    if (d) el('path', { d, fill: 'none', stroke: s4, 'stroke-width': sw, opacity: op, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }, svg);
                });
            }
            if (o.showEma) {
                [['ema9', css('--series-1')], ['ema21', css('--series-2')]].forEach(([key, col]) => {
                    const arr = state.chart[key] || [];
                    let d = '';
                    arr.forEach((v, i) => { if (v !== null) d += (d ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(v).toFixed(1); });
                    if (d) el('path', { d, fill: 'none', stroke: col, 'stroke-width': 1.6, opacity: 0.9, 'stroke-linejoin': 'round' }, svg);
                });
            }
            const gC = el('g', null, svg);
            data.forEach((d, i) => {
                const col = d[4] >= d[1] ? up : dn;
                const cx = x(i);
                el('line', { x1: cx, x2: cx, y1: y(d[2]), y2: y(d[3]), stroke: col, 'stroke-width': 1 }, gC);
                const yo = y(d[1]), yc = y(d[4]);
                el('rect', { x: cx - bw / 2, y: Math.min(yo, yc), width: bw, height: Math.max(1, Math.abs(yc - yo)), fill: col, rx: bw > 4 ? 1 : 0 }, gC);
            });
            const lp = o.ltp || last[4];
            if (lp >= lo && lp <= hi) {
                el('line', { x1: m.l, x2: W - m.r, y1: y(lp), y2: y(lp), stroke: css('--accent'), 'stroke-width': 1, opacity: 0.7 }, svg);
                const tag = el('g', { class: 'price-tag' }, svg);
                el('rect', { x: W - m.r + 2, y: y(lp) - 9, width: m.r - 4, height: 18, rx: 4 }, tag);
                const tt = el('text', { x: W - m.r + 7, y: y(lp) + 4 }, tag);
                tt.textContent = A().fmtNum(lp, lp > 1000 ? 1 : 2);
            }
            // crosshair + tooltip
            const vx = el('line', { class: 'crosshair', y1: m.t, y2: H - m.b, opacity: 0 }, svg);
            const hy = el('line', { class: 'crosshair', x1: m.l, x2: W - m.r, opacity: 0 }, svg);
            const hit = el('rect', { x: m.l, y: m.t, width: pw, height: ph, fill: 'transparent' }, svg);
            const tip = tooltipOf(c);
            hit.addEventListener('pointermove', (e) => {
                const box = svg.getBoundingClientRect();
                const px = (e.clientX - box.left) * (W / box.width);
                const py = (e.clientY - box.top) * (H / box.height);
                const i = Math.max(0, Math.min(n - 1, Math.floor((px - m.l) / pw * n)));
                const d = data[i];
                vx.setAttribute('x1', x(i)); vx.setAttribute('x2', x(i)); vx.setAttribute('opacity', 1);
                hy.setAttribute('y1', py); hy.setAttribute('y2', py); hy.setAttribute('opacity', 1);
                const lab = istLabel(d[0]);
                const rows = [{ label: 'Open', value: A().fmtNum(d[1]) }, { label: 'High', value: A().fmtNum(d[2]) },
                    { label: 'Low', value: A().fmtNum(d[3]) }, { label: 'Close', value: A().fmtNum(d[4]) }];
                const v = (state.chart.vwap || [])[i];
                if (v !== null && v !== undefined) rows.push({ label: state.chart.method || 'VWAP', value: A().fmtNum(v), color: s4 });
                const e9 = (state.chart.ema9 || [])[i], e21 = (state.chart.ema21 || [])[i];
                if (e9 !== null && e9 !== undefined) rows.push({ label: 'EMA 9', value: A().fmtNum(e9), color: css('--series-1') });
                if (e21 !== null && e21 !== undefined) rows.push({ label: 'EMA 21', value: A().fmtNum(e21), color: css('--series-2') });
                rows.push({ label: 'Cursor', value: A().fmtNum(hi - (py - m.t) / ph * (hi - lo)) });
                fillTip(tip, lab.day + ' ' + lab.time + ' IST', rows);
                const scale = box.width / W;
                placeTip(c, tip, x(i) * scale, py * scale);
            });
            hit.addEventListener('pointerleave', () => { vx.setAttribute('opacity', 0); hy.setAttribute('opacity', 0); tip.classList.remove('show'); });
        }
        render();
        observe(c, render);
        return { update(chart2, opts2) { if (chart2) state.chart = chart2; if (opts2) Object.assign(state.opts, opts2); render(); }, render };
    }

    // ================================================================== bias gauge (-100..+100)
    function gauge(c, value, opts) {
        const o = Object.assign({ label: '' }, opts || {});
        clear(c);
        c.classList.add('gauge');
        const svg = el('svg', { viewBox: '0 -18 200 162', role: 'img' }, c);
        const defs = el('defs', null, svg);
        const gid = 'g' + Math.random().toString(36).slice(2, 8);
        const lg = el('linearGradient', { id: gid, x1: '20', y1: '0', x2: '180', y2: '0', gradientUnits: 'userSpaceOnUse' }, defs);
        el('stop', { offset: '0%', 'stop-color': css('--down-fill') }, lg);
        el('stop', { offset: '50%', 'stop-color': css('--text-3') }, lg);
        el('stop', { offset: '100%', 'stop-color': css('--up-fill') }, lg);
        const arc = 'M20,100 A80,80 0 0 1 180,100';
        el('path', { d: arc, fill: 'none', stroke: css('--surface-3'), 'stroke-width': 14, 'stroke-linecap': 'round' }, svg);
        el('path', { d: arc, fill: 'none', stroke: 'url(#' + gid + ')', 'stroke-width': 14, 'stroke-linecap': 'round', opacity: 0.9 }, svg);
        [-100, -50, 0, 50, 100].forEach((t) => {
            const a = Math.PI * (1 - (t + 100) / 200);
            const x1 = 100 + 64 * Math.cos(a), y1 = 100 - 64 * Math.sin(a);
            const x2 = 100 + 58 * Math.cos(a), y2 = 100 - 58 * Math.sin(a);
            el('line', { x1, y1, x2, y2, stroke: css('--axis'), 'stroke-width': 1.5 }, svg);
        });
        const needle = el('g', { class: 'needle' }, svg);
        el('path', { d: 'M100,32 L103.5,100 L96.5,100 Z', fill: css('--text') }, needle);
        el('circle', { cx: 100, cy: 100, r: 6, fill: css('--text'), stroke: css('--surface'), 'stroke-width': 2 }, needle);
        const vt = el('text', { x: 100, y: 138, class: 'g-value' }, svg);
        const lt = el('text', { x: 100, y: -5, class: 'g-label' }, svg);
        lt.textContent = o.label;
        needle.style.transform = 'rotate(-90deg)';
        function set(v) {
            const val = Math.max(-100, Math.min(100, Number(v) || 0));
            vt.textContent = (val > 0 ? '+' : '') + Math.round(val);
            svg.setAttribute('aria-label', (o.label || 'Bias') + ' ' + Math.round(val) + ' on a -100 to +100 scale');
            requestAnimationFrame(() => requestAnimationFrame(() => { needle.style.transform = 'rotate(' + (val * 0.9) + 'deg)'; }));
        }
        set(value);
        return { set };
    }

    // ================================================================== tall segmented bar (probabilities)
    function segbar(c, parts) {
        clear(c);
        c.classList.add('segbar');
        const total = parts.reduce((s, p) => s + Math.max(0, p.value || 0), 0) || 1;
        c.setAttribute('role', 'img');
        c.setAttribute('aria-label', parts.map((p) => p.label + ' ' + Math.round(100 * (p.value || 0) / total) + '%').join(', '));
        parts.forEach((p) => {
            const share = Math.max(0, p.value || 0) / total;
            if (share <= 0) return;
            const d = document.createElement('div');
            d.className = p.cls || '';
            d.style.flexGrow = String(share);
            d.style.flexBasis = '0';
            d.title = p.label + ': ' + (share * 100).toFixed(1) + '%';
            if (share >= 0.14) d.textContent = Math.round(share * 100) + '%';
            c.appendChild(d);
        });
    }

    // ================================================================== OI by strike (grouped columns)
    function oiChart(c, rows, opts) {
        const state = { rows: rows || [], opts: Object.assign({ mode: 'oi', height: 300 }, opts || {}) };
        function render() {
            clear(c);
            const R = state.rows, o = state.opts;
            if (!R.length) { emptyMsg(c, 'Option chain unavailable', o.height); return; }
            const W = widthOf(c), H = o.height;
            const m = { l: 52, r: 10, t: 22, b: 30 };
            const pw = W - m.l - m.r, ph = H - m.t - m.b;
            const kC = o.mode === 'oi' ? 'ce_oi' : 'ce_chg', kP = o.mode === 'oi' ? 'pe_oi' : 'pe_chg';
            let lo = 0, hi = 0;
            R.forEach((r) => { lo = Math.min(lo, r[kC], r[kP]); hi = Math.max(hi, r[kC], r[kP]); });
            if (hi === lo) hi = lo + 1;
            const pad = (hi - lo) * 0.08;
            hi += pad; if (lo < 0) lo -= pad;
            const y = (v) => m.t + (hi - v) / (hi - lo) * ph;
            const band = pw / R.length;
            const bw = Math.max(2, Math.min(24, (band - 6) / 2));
            const s1 = css('--series-1'), s2 = css('--series-2');
            const svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, height: H, role: 'img', 'aria-label': (o.mode === 'oi' ? 'Open interest' : 'Change in open interest') + ' by strike' }, c);
            ticks(lo, hi, 5).forEach((t) => {
                el('line', { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: 'grid-line' }, svg);
                const tx = el('text', { x: m.l - 6, y: y(t) + 4, 'text-anchor': 'end' }, svg);
                tx.textContent = fmtAxis(t);
            });
            el('line', { x1: m.l, x2: W - m.r, y1: y(0), y2: y(0), class: 'axis-line' }, svg);
            const every = Math.max(1, Math.ceil(R.length * 46 / pw));
            const tip = tooltipOf(c);
            R.forEach((r, i) => {
                const bx = m.l + i * band + band / 2;
                roundedBar(svg, bx - bw - 1, y(0), y(r[kC]), bw, s1);
                roundedBar(svg, bx + 1, y(0), y(r[kP]), bw, s2);
                if (i % every === 0) {
                    const tx = el('text', { x: bx, y: H - 10, 'text-anchor': 'middle', 'font-weight': r.strike === o.atm ? 700 : 400 }, svg);
                    tx.textContent = String(r.strike);
                }
                const hit = el('rect', { x: m.l + i * band, y: m.t, width: band, height: ph, fill: 'transparent', tabindex: 0 }, svg);
                const show = (ev) => {
                    fillTip(tip, 'Strike ' + r.strike, [
                        { label: 'Call OI', value: A().fmtCompact(r.ce_oi), color: s1 }, { label: 'Put OI', value: A().fmtCompact(r.pe_oi), color: s2 },
                        { label: 'Call ΔOI', value: A().fmtSigned(r.ce_chg, 0), color: s1 }, { label: 'Put ΔOI', value: A().fmtSigned(r.pe_chg, 0), color: s2 },
                        { label: 'Strike PCR', value: r.ce_oi > 0 ? (r.pe_oi / r.ce_oi).toFixed(2) : '—' }]);
                    const box = svg.getBoundingClientRect();
                    const sc = box.width / W;
                    placeTip(c, tip, bx * sc, (ev && ev.clientY ? ev.clientY - box.top : m.t * sc + 40));
                };
                hit.addEventListener('pointermove', show);
                hit.addEventListener('focus', show);
                hit.addEventListener('pointerleave', () => tip.classList.remove('show'));
                hit.addEventListener('blur', () => tip.classList.remove('show'));
            });
            const xOf = (price) => {
                const ks = R.map((r) => r.strike);
                if (price <= ks[0]) return m.l + band / 2;
                for (let i = 0; i < ks.length - 1; i++) {
                    if (price >= ks[i] && price <= ks[i + 1]) return m.l + (i + 0.5 + (price - ks[i]) / (ks[i + 1] - ks[i])) * band;
                }
                return m.l + (ks.length - 0.5) * band;
            };
            [[o.spot, 'Spot', css('--text')], [o.maxPain, 'Max pain', css('--text-3')]].forEach(([v, label, col], j) => {
                if (!v) return;
                const xx = xOf(v);
                el('line', { x1: xx, x2: xx, y1: m.t - 4, y2: H - m.b, stroke: col, 'stroke-width': 1 }, svg);
                const t = el('text', { x: xx + 4, y: m.t - 8 + j * 12, fill: col }, svg);
                t.textContent = label + ' ' + A().fmtNum(v, 0);
            });
        }
        render();
        observe(c, render);
        return { update(rows2, opts2) { if (rows2) state.rows = rows2; if (opts2) Object.assign(state.opts, opts2); render(); } };
    }

    // ================================================================== diverging horizontal bars
    function hbars(c, rows, opts) {
        const o = Object.assign({ fmt: (v) => A().fmtSigned(v, 3), height: null }, opts || {});
        function render() {
            clear(c);
            if (!rows || !rows.length) { emptyMsg(c, 'No data', 80); return; }
            const W = widthOf(c);
            const rowH = 26;
            const H = rows.length * rowH + 8;
            const labelW = Math.min(230, Math.max(110, W * 0.38));
            const m = { l: labelW, r: 10 };
            const pw = W - m.l - m.r;
            const maxAbs = Math.max(1e-9, ...rows.map((r) => Math.abs(r.value || 0)));
            const zero = m.l + pw / 2;
            const maxBar = Math.max(10, pw / 2 - 58);
            const svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, height: H, role: 'img', 'aria-label': o.ariaLabel || 'Contribution bars' }, c);
            el('line', { x1: zero, x2: zero, y1: 0, y2: H, class: 'axis-line' }, svg);
            const tip = tooltipOf(c);
            rows.forEach((r, i) => {
                const cy = i * rowH + rowH / 2 + 4;
                const lt = el('text', { x: m.l - 10, y: cy + 4, 'text-anchor': 'end' }, svg);
                lt.textContent = r.label;
                const w = Math.abs(r.value || 0) / maxAbs * maxBar;
                const pos = (r.value || 0) >= 0;
                const col = r.color || (pos ? css('--up-fill') : css('--down-fill'));
                const bx = pos ? zero + 1 : zero - 1 - w;
                const rad = Math.min(4, w / 2);
                el('rect', { x: bx, y: cy - 7, width: Math.max(1, w), height: 14, rx: rad, fill: col }, svg);
                const vt = el('text', { x: pos ? zero + w + 6 : zero - w - 6, y: cy + 4, 'text-anchor': pos ? 'start' : 'end', fill: css('--text') }, svg);
                vt.textContent = o.fmt(r.value);
                const hit = el('rect', { x: 0, y: cy - rowH / 2, width: W, height: rowH, fill: 'transparent' }, svg);
                hit.addEventListener('pointermove', (ev) => {
                    fillTip(tip, r.label, [{ label: o.valueLabel || 'Value', value: o.fmt(r.value) }].concat(r.note ? [{ label: 'Note', value: r.note }] : []));
                    const box = svg.getBoundingClientRect();
                    placeTip(c, tip, ev.clientX - box.left, ev.clientY - box.top);
                });
                hit.addEventListener('pointerleave', () => tip.classList.remove('show'));
            });
        }
        render();
        observe(c, render);
    }

    // ================================================================== vertical diverging columns (e.g. GEX by strike)
    function columns(c, rows, opts) {
        const o = Object.assign({ height: 220, fmt: (v) => A().fmtNum(v, 2) }, opts || {});
        function render() {
            clear(c);
            if (!rows || !rows.length) { emptyMsg(c, 'No data', o.height); return; }
            const W = widthOf(c), H = o.height;
            const m = { l: 48, r: 10, t: 16, b: 28 };
            const pw = W - m.l - m.r, ph = H - m.t - m.b;
            let lo = Math.min(0, ...rows.map((r) => r.value)), hi = Math.max(0, ...rows.map((r) => r.value));
            if (hi === lo) hi = lo + 1;
            const y = (v) => m.t + (hi - v) / (hi - lo) * ph;
            const band = pw / rows.length;
            const bw = Math.max(2, Math.min(24, band - 6));
            const svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, height: H, role: 'img', 'aria-label': o.ariaLabel || 'Column chart' }, c);
            ticks(lo, hi, 4).forEach((t) => {
                el('line', { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: 'grid-line' }, svg);
                const tx = el('text', { x: m.l - 6, y: y(t) + 4, 'text-anchor': 'end' }, svg);
                tx.textContent = fmtAxis(t);
            });
            el('line', { x1: m.l, x2: W - m.r, y1: y(0), y2: y(0), class: 'axis-line' }, svg);
            const every = Math.max(1, Math.ceil(rows.length * 46 / pw));
            const tip = tooltipOf(c);
            rows.forEach((r, i) => {
                const bx = m.l + i * band + (band - bw) / 2;
                roundedBar(svg, bx, y(0), y(r.value), bw, r.value >= 0 ? css('--series-1') : css('--series-2'));
                if (i % every === 0) {
                    const tx = el('text', { x: bx + bw / 2, y: H - 9, 'text-anchor': 'middle' }, svg);
                    tx.textContent = String(r.label);
                }
                const hit = el('rect', { x: m.l + i * band, y: m.t, width: band, height: ph, fill: 'transparent' }, svg);
                hit.addEventListener('pointermove', (ev) => {
                    fillTip(tip, String(r.label), [{ label: o.valueLabel || 'Value', value: o.fmt(r.value) }]);
                    const box = svg.getBoundingClientRect();
                    placeTip(c, tip, ev.clientX - box.left, ev.clientY - box.top);
                });
                hit.addEventListener('pointerleave', () => tip.classList.remove('show'));
            });
            if (o.marker && o.marker.value !== null && o.marker.value !== undefined) {
                const ks = rows.map((r) => Number(r.label));
                let xx = null;
                for (let i = 0; i < ks.length - 1; i++) {
                    if (o.marker.value >= ks[i] && o.marker.value <= ks[i + 1]) xx = m.l + (i + 0.5 + (o.marker.value - ks[i]) / (ks[i + 1] - ks[i])) * band;
                }
                if (xx !== null) {
                    el('line', { x1: xx, x2: xx, y1: m.t - 6, y2: H - m.b, stroke: css('--text'), 'stroke-width': 1 }, svg);
                    const t = el('text', { x: xx + 4, y: m.t - 4, fill: css('--text') }, svg);
                    t.textContent = o.marker.label;
                }
            }
        }
        render();
        observe(c, render);
    }

    // ================================================================== multi-series line (numeric x)
    function line(c, series, opts) {
        const o = Object.assign({ height: 240, xFmt: (v) => fmtAxis(v), yFmt: (v) => fmtAxis(v), area: false, zeroLine: false }, opts || {});
        function render() {
            clear(c);
            const S = (series || []).filter((s) => s.points && s.points.length);
            if (!S.length) { emptyMsg(c, o.empty || 'No data', o.height); return; }
            const W = widthOf(c), H = o.height;
            const m = { l: 54, r: 14, t: 14, b: 28 };
            const pw = W - m.l - m.r, ph = H - m.t - m.b;
            let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
            S.forEach((s) => s.points.forEach(([px, py]) => {
                if (py === null || !isFinite(py)) return;
                x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py);
            }));
            if (o.zeroLine) { y0 = Math.min(y0, 0); y1 = Math.max(y1, 0); }
            if (x1 === x0) x1 = x0 + 1;
            const pad = (y1 - y0) * 0.08 || Math.abs(y1) * 0.05 || 1;
            y0 -= pad; y1 += pad;
            const X = (v) => m.l + (v - x0) / (x1 - x0) * pw;
            const Y = (v) => m.t + (y1 - v) / (y1 - y0) * ph;
            const svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, height: H, role: 'img', 'aria-label': o.ariaLabel || 'Line chart' }, c);
            ticks(y0, y1, 5).forEach((t) => {
                el('line', { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), class: 'grid-line' }, svg);
                const tx = el('text', { x: m.l - 6, y: Y(t) + 4, 'text-anchor': 'end' }, svg);
                tx.textContent = o.yFmt(t);
            });
            if (o.zeroLine) el('line', { x1: m.l, x2: W - m.r, y1: Y(0), y2: Y(0), class: 'axis-line' }, svg);
            el('line', { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, class: 'axis-line' }, svg);
            ticks(x0, x1, Math.max(2, Math.floor(pw / 90))).forEach((t) => {
                const tx = el('text', { x: X(t), y: H - 9, 'text-anchor': 'middle' }, svg);
                tx.textContent = o.xFmt(t);
            });
            (o.markers || []).forEach((mk) => {
                if (mk.x < x0 || mk.x > x1) return;
                el('line', { x1: X(mk.x), x2: X(mk.x), y1: m.t, y2: H - m.b, stroke: css('--text-3'), 'stroke-width': 1 }, svg);
                const t = el('text', { x: X(mk.x) + 4, y: m.t + 10 }, svg);
                t.textContent = mk.label;
            });
            S.forEach((s) => {
                let d = '';
                s.points.forEach(([px, py]) => { if (py !== null && isFinite(py)) d += (d ? 'L' : 'M') + X(px).toFixed(1) + ',' + Y(py).toFixed(1); });
                if (o.area && d) {
                    const pts = s.points.filter((p) => p[1] !== null && isFinite(p[1]));
                    el('path', { d: d + 'L' + X(pts[pts.length - 1][0]) + ',' + Y(Math.max(y0, 0)) + 'L' + X(pts[0][0]) + ',' + Y(Math.max(y0, 0)) + 'Z', fill: s.color, opacity: 0.10 }, svg);
                }
                el('path', { d, fill: 'none', stroke: s.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }, svg);
                const lastP = s.points.filter((p) => p[1] !== null && isFinite(p[1])).slice(-1)[0];
                if (lastP) el('circle', { cx: X(lastP[0]), cy: Y(lastP[1]), r: 4, fill: s.color, stroke: css('--surface'), 'stroke-width': 2 }, svg);
            });
            const vx = el('line', { class: 'crosshair', y1: m.t, y2: H - m.b, opacity: 0 }, svg);
            const hit = el('rect', { x: m.l, y: m.t, width: pw, height: ph, fill: 'transparent' }, svg);
            const tip = tooltipOf(c);
            const xs = Array.from(new Set([].concat(...S.map((s) => s.points.map((p) => p[0]))))).sort((a, b) => a - b);
            hit.addEventListener('pointermove', (ev) => {
                const box = svg.getBoundingClientRect();
                const px = (ev.clientX - box.left) * (W / box.width);
                const xv = x0 + (px - m.l) / pw * (x1 - x0);
                let best = xs[0];
                xs.forEach((v) => { if (Math.abs(v - xv) < Math.abs(best - xv)) best = v; });
                vx.setAttribute('x1', X(best)); vx.setAttribute('x2', X(best)); vx.setAttribute('opacity', 1);
                const rows = S.map((s) => {
                    const p = s.points.find((q) => q[0] === best);
                    return { label: s.name, value: p && p[1] !== null && isFinite(p[1]) ? o.yFmt(p[1]) : '—', color: s.color };
                });
                fillTip(tip, (o.xLabel ? o.xLabel + ' ' : '') + o.xFmt(best), rows);
                placeTip(c, tip, X(best) * box.width / W, ev.clientY - box.top);
            });
            hit.addEventListener('pointerleave', () => { vx.setAttribute('opacity', 0); tip.classList.remove('show'); });
        }
        render();
        observe(c, render);
    }

    // ================================================================== gap distribution (normal pdf, shaded regions)
    function dist(c, p, opts) {
        const o = Object.assign({ height: 200 }, opts || {});
        function render() {
            clear(c);
            if (!p || !isFinite(p.mu) || !(p.sigma > 0)) { emptyMsg(c, 'No forecast yet', o.height); return; }
            const W = widthOf(c), H = o.height;
            const m = { l: 10, r: 10, t: 18, b: 26 };
            const pw = W - m.l - m.r, ph = H - m.t - m.b;
            const span = Math.max(4 * p.sigma, Math.abs(p.mu) + 3 * p.sigma, p.flat * 3);
            const x0 = Math.min(p.mu - span, -p.flat * 2), x1 = Math.max(p.mu + span, p.flat * 2);
            const pdf = (x) => Math.exp(-0.5 * Math.pow((x - p.mu) / p.sigma, 2)) / (p.sigma * Math.sqrt(2 * Math.PI));
            const ymax = pdf(p.mu) * 1.1;
            const X = (v) => m.l + (v - x0) / (x1 - x0) * pw;
            const Y = (v) => m.t + (1 - v / ymax) * ph;
            const svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, height: H, role: 'img', 'aria-label': 'Opening gap distribution' }, c);
            const N = 160;
            const regions = [[x0, -p.flat, css('--down-fill')], [-p.flat, p.flat, css('--text-3')], [p.flat, x1, css('--up-fill')]];
            regions.forEach(([a, b, col]) => {
                if (b <= a) return;
                let d = 'M' + X(a) + ',' + Y(0);
                for (let i = 0; i <= N; i++) { const xv = a + (b - a) * i / N; d += 'L' + X(xv).toFixed(1) + ',' + Y(pdf(xv)).toFixed(1); }
                d += 'L' + X(b) + ',' + Y(0) + 'Z';
                el('path', { d, fill: col, opacity: 0.22 }, svg);
            });
            let curve = '';
            for (let i = 0; i <= N * 2; i++) { const xv = x0 + (x1 - x0) * i / (N * 2); curve += (i ? 'L' : 'M') + X(xv).toFixed(1) + ',' + Y(pdf(xv)).toFixed(1); }
            el('path', { d: curve, fill: 'none', stroke: css('--text-2'), 'stroke-width': 2 }, svg);
            el('line', { x1: m.l, x2: W - m.r, y1: Y(0), y2: Y(0), class: 'axis-line' }, svg);
            el('line', { x1: X(0), x2: X(0), y1: m.t, y2: Y(0), stroke: css('--axis'), 'stroke-width': 1 }, svg);
            el('line', { x1: X(p.mu), x2: X(p.mu), y1: m.t - 4, y2: Y(0), stroke: css('--accent'), 'stroke-width': 2 }, svg);
            const lt = el('text', { x: X(p.mu), y: m.t - 6, 'text-anchor': 'middle', fill: css('--text') }, svg);
            lt.textContent = 'expected ' + (p.mu > 0 ? '+' : '') + p.mu.toFixed(2) + '%';
            ticks(x0, x1, Math.max(3, Math.floor(pw / 80))).forEach((t) => {
                const tx = el('text', { x: X(t), y: H - 8, 'text-anchor': 'middle' }, svg);
                tx.textContent = (t > 0 ? '+' : '') + t.toFixed(2) + '%';
            });
        }
        render();
        observe(c, render);
    }

    // ================================================================== sparkline
    function sparkline(c, values, opts) {
        const o = Object.assign({ width: null, height: 28 }, opts || {});
        clear(c);
        const v = (values || []).filter((x) => x !== null && isFinite(x));
        if (v.length < 2) return;
        const lo = Math.min(...v), hi = Math.max(...v);
        const W = o.width || Math.max(60, Math.floor(c.clientWidth || 160)), H = o.height;
        const X = (i) => 2 + i / (v.length - 1) * (W - 6);
        const Y = (x) => 3 + (hi === lo ? 0.5 : (hi - x) / (hi - lo)) * (H - 6);
        const svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, 'aria-hidden': 'true' }, c);
        let d = '';
        v.forEach((x, i) => { d += (i ? 'L' : 'M') + X(i).toFixed(1) + ',' + Y(x).toFixed(1); });
        el('path', { d, fill: 'none', stroke: css('--text-3'), 'stroke-width': 1.5, 'stroke-linejoin': 'round' }, svg);
        el('circle', { cx: X(v.length - 1), cy: Y(v[v.length - 1]), r: 2.8, fill: v[v.length - 1] >= v[0] ? css('--up-fill') : css('--down-fill') }, svg);
    }

    window.QPCharts = { candles, gauge, segbar, oiChart, hbars, columns, line, dist, sparkline, css };
})();
