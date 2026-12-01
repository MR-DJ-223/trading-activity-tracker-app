/* QuantPulse India - shared helpers (window.AAP) + top bar behaviour. No framework, no build step. */
(() => {
    'use strict';
    const cfgEl = document.getElementById('app-config');
    let CONFIG = {};
    try { CONFIG = cfgEl ? JSON.parse(cfgEl.textContent || '{}') : {}; } catch (e) { CONFIG = {}; }
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const CSRF = csrfMeta ? csrfMeta.getAttribute('content') : '';
    const IST_OFFSET_MS = 330 * 60 * 1000;

    const qs = (sel, root) => (root || document).querySelector(sel);
    const qsa = (sel, root) => Array.from((root || document).querySelectorAll(sel));

    function esc(value) {
        if (value === null || value === undefined) return '';
        return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    // ------------------------------------------------------------------ toasts
    function toast(message, kind, ms) {
        const root = qs('#toast-root');
        if (!root) return;
        const el = document.createElement('div');
        el.className = 'toast ' + (kind || 'info');
        el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
        const ico = document.createElement('span');
        ico.className = 't-ico';
        const txt = document.createElement('div');
        txt.textContent = String(message || '');
        el.append(ico, txt);
        root.appendChild(el);
        setTimeout(() => {
            el.classList.add('out');
            setTimeout(() => el.remove(), 220);
        }, ms || (kind === 'error' ? 7000 : 4200));
    }

    // ------------------------------------------------------------------ api
    async function api(url, opts) {
        const o = opts || {};
        const method = (o.method || 'GET').toUpperCase();
        const headers = { 'Accept': 'application/json' };
        if (method !== 'GET') headers['X-CSRFToken'] = CSRF;
        let body;
        if (o.body !== undefined) {
            headers['Content-Type'] = 'application/json';
            body = JSON.stringify(o.body);
        }
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), o.timeout || 45000);
        let res;
        try {
            res = await fetch(url, { method, headers, body, credentials: 'same-origin', signal: ctrl.signal });
        } catch (e) {
            clearTimeout(timer);
            const err = new Error(e.name === 'AbortError' ? 'Request timed out' : 'Network error - is the app still running?');
            err.status = 0;
            if (!o.quiet) toast(err.message, 'error');
            throw err;
        }
        clearTimeout(timer);
        let data = null;
        const text = await res.text();
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (res.status === 401) {
            window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname + window.location.search);
            throw Object.assign(new Error('Authentication required'), { status: 401 });
        }
        if (!res.ok) {
            const msg = (data && data.message) || ('Request failed (' + res.status + ')');
            const err = new Error(msg);
            err.status = res.status;
            err.data = data;
            if (!o.quiet) toast(msg, 'error');
            throw err;
        }
        return data;
    }

    // ------------------------------------------------------------------ poll (no overlap, pauses when hidden, backs off)
    function poll(fn, opts) {
        const o = opts || {};
        let interval = o.interval || 15000;
        let delay = interval;
        let timer = null;
        let running = false;
        let stopped = false;
        async function tick() {
            if (stopped) return;
            if (document.hidden) { schedule(); return; }
            if (running) return;
            running = true;
            try {
                await fn();
                delay = interval;
            } catch (e) {
                delay = Math.min(delay * 2, 5 * 60 * 1000);
            } finally {
                running = false;
                schedule();
            }
        }
        function schedule() {
            clearTimeout(timer);
            if (!stopped) timer = setTimeout(tick, delay);
        }
        document.addEventListener('visibilitychange', () => { if (!document.hidden && !stopped) { clearTimeout(timer); tick(); } });
        if (o.immediate !== false) tick(); else schedule();
        return {
            stop() { stopped = true; clearTimeout(timer); },
            start() { if (stopped) { stopped = false; tick(); } },
            setInterval(ms) { interval = ms; delay = ms; schedule(); },
            trigger() { clearTimeout(timer); tick(); },
        };
    }

    // ------------------------------------------------------------------ formatting
    const nf = {};
    function fmtNum(v, d) {
        if (v === null || v === undefined || v === '' || !isFinite(v)) return '—';
        const digits = d === undefined ? 2 : d;
        const key = 'n' + digits;
        nf[key] = nf[key] || new Intl.NumberFormat('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
        return nf[key].format(Number(v));
    }
    function fmtInt(v) { return fmtNum(v, 0); }
    function fmtSigned(v, d) {
        if (v === null || v === undefined || !isFinite(v)) return '—';
        return (Number(v) > 0 ? '+' : (Number(v) < 0 ? '−' : '')) + fmtNum(Math.abs(v), d === undefined ? 2 : d);
    }
    function fmtPct(v, d, signed) {
        if (v === null || v === undefined || !isFinite(v)) return '—';
        const s = signed === false ? fmtNum(v, d === undefined ? 2 : d) : fmtSigned(v, d === undefined ? 2 : d);
        return s + '%';
    }
    function fmtProb(p, d) {
        if (p === null || p === undefined || !isFinite(p)) return '—';
        return fmtNum(p * 100, d === undefined ? 0 : d) + '%';
    }
    function fmtInr(v, d) {
        if (v === null || v === undefined || !isFinite(v)) return '—';
        return (v < 0 ? '−₹' : '₹') + fmtNum(Math.abs(v), d === undefined ? 0 : d);
    }
    function fmtCompactInr(v) {
        if (v === null || v === undefined || !isFinite(v)) return '—';
        const a = Math.abs(v);
        const sign = v < 0 ? '−' : '';
        if (a >= 1e7) return sign + '₹' + fmtNum(a / 1e7, 2) + ' Cr';
        if (a >= 1e5) return sign + '₹' + fmtNum(a / 1e5, 2) + ' L';
        return sign + '₹' + fmtNum(a, 0);
    }
    function fmtCompact(v) {
        if (v === null || v === undefined || !isFinite(v)) return '—';
        const a = Math.abs(v);
        if (a >= 1e7) return fmtNum(v / 1e7, 2) + ' Cr';
        if (a >= 1e5) return fmtNum(v / 1e5, 2) + ' L';
        if (a >= 1e3) return fmtNum(v / 1e3, 1) + 'K';
        return fmtNum(v, 0);
    }
    function toDate(x) {
        if (x === null || x === undefined || x === '') return null;
        if (typeof x === 'number') return new Date(x < 1e12 ? x * 1000 : x);
        let s = String(x);
        if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?$/.test(s)) s += 'Z';
        const d = new Date(s);
        return isNaN(d.getTime()) ? null : d;
    }
    function ago(x) {
        const d = toDate(x);
        if (!d) return '—';
        const s = Math.max(0, Math.round((Date.now() - d.getTime()) / 1000));
        if (s < 5) return 'just now';
        if (s < 60) return s + 's ago';
        if (s < 3600) return Math.round(s / 60) + ' min ago';
        if (s < 86400) return Math.round(s / 3600) + ' h ago';
        return Math.round(s / 86400) + ' d ago';
    }
    function istParts(x) {
        const d = toDate(x) || new Date();
        const t = new Date(d.getTime() + IST_OFFSET_MS);
        return { y: t.getUTCFullYear(), mo: t.getUTCMonth(), d: t.getUTCDate(), h: t.getUTCHours(), mi: t.getUTCMinutes(), s: t.getUTCSeconds(), wd: t.getUTCDay() };
    }
    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
    const pad = (n) => String(n).padStart(2, '0');
    function fmtTimeIST(x, withSec) {
        const p = istParts(x);
        return pad(p.h) + ':' + pad(p.mi) + (withSec ? ':' + pad(p.s) : '');
    }
    function fmtDateIST(x) {
        const p = istParts(x);
        return pad(p.d) + ' ' + MONTHS[p.mo] + ' ' + p.y;
    }
    function fmtDay(iso) {
        if (!iso) return '—';
        const d = new Date(String(iso).slice(0, 10) + 'T00:00:00Z');
        if (isNaN(d.getTime())) return String(iso);
        return DAYS[d.getUTCDay()] + ' ' + pad(d.getUTCDate()) + ' ' + MONTHS[d.getUTCMonth()];
    }
    function fmtDate(x) {
        const d = toDate(x);
        if (!d) return '—';
        return fmtDateIST(d) + ' ' + fmtTimeIST(d) + ' IST';
    }
    function cls(v) { return v > 0 ? 'up' : (v < 0 ? 'down' : ''); }
    function pill(text, kind) { return '<span class="pill pill-' + esc(kind || 'neutral') + '">' + esc(text) + '</span>'; }
    function verdictKind(text) {
        const t = String(text || '').toUpperCase();
        if (t.includes('BUY') || t.includes('BULL') || t.includes('LONG') || t.includes('UP') || t.includes('POSITIVE')) return 'up';
        if (t.includes('SELL') || t.includes('BEAR') || t.includes('SHORT') || t.includes('DOWN') || t.includes('NEGATIVE')) return 'down';
        if (t.includes('AVOID') || t.includes('CHOPPY')) return 'warn';
        return 'neutral';
    }
    function statusPill(status) {
        const s = String(status || '').toUpperCase();
        const map = { SUCCESS: 'up', FILLED: 'up', OPEN: 'info', RUNNING: 'info', TRIGGER_PENDING: 'warn', PARTIAL: 'warn',
            CANCELLED: 'neutral', REJECTED: 'down', FAILED: 'down', INTERRUPTED: 'warn', CLOSED: 'neutral' };
        return pill(s.replace('_', ' '), map[s] || 'neutral');
    }
    function signalPill(sig) {
        if (sig > 0) return pill('BUY', 'up');
        if (sig < 0) return pill('SELL', 'down');
        return pill('NEUTRAL', 'neutral');
    }

    // ------------------------------------------------------------------ live number updates
    function flash(el, dir) {
        if (!el) return;
        el.classList.remove('flash-up', 'flash-down');
        void el.offsetWidth;
        el.classList.add(dir > 0 ? 'flash-up' : 'flash-down');
    }
    function setNum(el, value, fmt) {
        if (!el) return;
        const prev = parseFloat(el.dataset.v);
        const text = fmt ? fmt(value) : fmtNum(value);
        el.textContent = text;
        el.classList.remove('skeleton');
        if (value !== null && value !== undefined && isFinite(value)) {
            if (isFinite(prev) && prev !== Number(value)) flash(el, Number(value) - prev);
            el.dataset.v = String(value);
        }
    }
    function setMeter(el, frac) {
        if (!el) return;
        const span = el.querySelector('span');
        const f = Math.max(0, Math.min(1, Number(frac) || 0));
        requestAnimationFrame(() => { if (span) span.style.transform = 'scaleX(' + f + ')'; });
    }
    function debounce(fn, ms) {
        let t = null;
        return function (...args) { clearTimeout(t); t = setTimeout(() => fn.apply(this, args), ms); };
    }
    function has(perm) {
        return CONFIG.role === 'admin' || (CONFIG.permissions || []).indexOf(perm) >= 0;
    }
    function emit(name, detail) { document.dispatchEvent(new CustomEvent(name, { detail })); }

    // ------------------------------------------------------------------ modal helper
    function modal(html, onOpen) {
        const prevFocus = document.activeElement;
        const back = document.createElement('div');
        back.className = 'modal-backdrop';
        back.innerHTML = '<div class="modal" role="dialog" aria-modal="true">' + html + '</div>';
        document.body.appendChild(back);
        function close() {
            back.remove();
            document.removeEventListener('keydown', onKey);
            if (prevFocus && prevFocus.focus) prevFocus.focus();
        }
        function onKey(e) { if (e.key === 'Escape') close(); }
        document.addEventListener('keydown', onKey);
        back.addEventListener('click', (e) => { if (e.target === back) close(); });
        qsa('[data-close]', back).forEach((b) => b.addEventListener('click', close));
        const first = back.querySelector('input, select, button');
        if (first) first.focus();
        if (onOpen) onOpen(back, close);
        return close;
    }

    // ------------------------------------------------------------------ theme
    function applyTheme(t) {
        document.documentElement.setAttribute('data-theme', t);
        try { localStorage.setItem('qp-theme', t); } catch (e) { /* storage blocked */ }
        emit('qp:theme', { theme: t });
    }

    // ------------------------------------------------------------------ top bar
    function initTopbar() {
        const clockTime = qs('#clock-time');
        const clockDate = qs('#clock-date');
        const mktBadge = qs('#market-badge');
        let session = CONFIG.session || null;

        function renderSession() {
            if (!mktBadge || !session) return;
            const st = session.status;
            const kind = st === 'OPEN' ? 'up' : (st === 'PRE_OPEN' ? 'warn' : 'neutral');
            mktBadge.className = 'pill pill-' + kind + (st === 'OPEN' ? ' pill-live' : '');
            mktBadge.innerHTML = '<span class="dot"></span>' + esc(session.label || st);
            mktBadge.title = st === 'OPEN' ? (session.minutes_to_close + ' min to close') :
                ('Next session ' + fmtDay(session.next_session) + ' 09:15 IST');
        }
        function tickClock() {
            const p = istParts(new Date());
            if (clockTime) clockTime.textContent = pad(p.h) + ':' + pad(p.mi) + ':' + pad(p.s) + ' IST';
            if (clockDate) clockDate.textContent = DAYS[p.wd] + ', ' + pad(p.d) + ' ' + MONTHS[p.mo] + ' ' + p.y;
        }
        tickClock();
        setInterval(tickClock, 1000);
        renderSession();

        // theme toggle
        const themeBtn = qs('#theme-toggle');
        if (themeBtn) themeBtn.addEventListener('click', () => {
            applyTheme(document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light');
        });
        const menuBtn = qs('#menu-btn');
        if (menuBtn) menuBtn.addEventListener('click', () => qs('.sidebar').classList.toggle('open'));

        // provider switch
        const sel = qs('#provider-select');
        const srcPill = qs('#source-pill');
        const lat = qs('#latency-badge');
        function renderSource(provider, active, fallback, latency) {
            if (srcPill) {
                const live = (active || provider || 'free').toUpperCase();
                srcPill.className = 'pill ' + (fallback ? 'pill-warn' : 'pill-info') + ' pill-live';
                srcPill.innerHTML = '<span class="dot"></span>LIVE: ' + esc(live === 'CACHE' ? 'CACHED' : live) + (fallback ? ' (fallback)' : '');
                srcPill.title = fallback ? 'Selected provider unavailable - using fallback source' : 'Active market data source';
            }
            if (lat) lat.textContent = (latency !== null && latency !== undefined) ? latency + ' ms' : '';
        }
        renderSource(CONFIG.provider, CONFIG.provider, false, null);
        if (sel) {
            sel.value = CONFIG.provider || 'free';
            if (!has('config.manage')) { sel.disabled = true; sel.title = 'Needs config.manage permission'; }
            sel.addEventListener('change', async () => {
                const want = sel.value;
                sel.disabled = true;
                try {
                    const r = await api('/api/v1/config/provider', { method: 'POST', body: { provider: want } });
                    CONFIG.provider = r.provider;
                    renderSource(r.provider, r.active_source, r.fallback_used, r.latency_ms);
                    if (r.note) toast(r.note, 'warn'); else toast('Data source: ' + (CONFIG.providerLabels || {})[r.provider], 'success');
                    if (r.quotes) emit('qp:live', { quotes: r.quotes, provider: r.active_source, fallback_used: r.fallback_used });
                } catch (e) {
                    sel.value = CONFIG.provider;
                } finally {
                    sel.disabled = !has('config.manage');
                }
            });
        }

        // auto quotes polling
        const autoBox = qs('#auto-toggle');
        const updated = qs('#updated-ago');
        let lastAt = null;
        let stored = null;
        try { stored = localStorage.getItem('qp-auto'); } catch (e) { stored = null; }
        const autoOn = stored === null ? !!CONFIG.autoQuotes : stored === '1';
        if (autoBox) autoBox.checked = autoOn;
        const live = poll(async () => {
            const r = await api('/api/v1/market/live', { quiet: true });
            lastAt = r.collected_at;
            if (r.session) { session = r.session; renderSession(); }
            renderSource(CONFIG.provider, r.provider, r.fallback_used, r.latency_ms);
            emit('qp:live', r);
            if (r.running_job && !refreshState.job) attachJob(r.running_job);
        }, { interval: (CONFIG.pollInterval || 15) * 1000, immediate: true });
        if (!autoOn) live.stop();
        if (autoBox) autoBox.addEventListener('change', () => {
            try { localStorage.setItem('qp-auto', autoBox.checked ? '1' : '0'); } catch (e) { /* ignore */ }
            if (autoBox.checked) live.start(); else live.stop();
        });
        setInterval(() => { if (updated && lastAt) updated.textContent = 'quotes ' + ago(lastAt); }, 1000);

        // refresh (single-flight on the server; we attach to a running job)
        const btn = qs('#refresh-btn');
        const track = qs('#refresh-track');
        const refreshState = { job: null };
        function setProgress(pct, label) {
            if (track) {
                track.classList.toggle('active', pct > 0 && pct < 100);
                const bar = track.querySelector('span');
                if (bar) bar.style.transform = 'scaleX(' + Math.max(0.02, pct / 100) + ')';
            }
            if (btn && label) btn.querySelector('.lbl').textContent = label;
        }
        function attachJob(uuid) {
            refreshState.job = uuid;
            if (btn) { btn.disabled = true; btn.querySelector('.ico').innerHTML = '<span class="btn-spinner"></span>'; }
            const h = setInterval(async () => {
                let p;
                try { p = await api('/api/v1/market/jobs/' + encodeURIComponent(uuid), { quiet: true }); } catch (e) { return; }
                setProgress(p.pct || 5, (p.step || 'Working') + ' ' + (p.pct || 0) + '%');
                if (p.status && p.status !== 'RUNNING') {
                    clearInterval(h);
                    refreshState.job = null;
                    setProgress(100, 'Refresh');
                    if (btn) { btn.disabled = !has('market.refresh'); btn.querySelector('.ico').innerHTML = refreshIcon; btn.querySelector('.lbl').textContent = 'Refresh'; }
                    const s = p.summary || {};
                    const nErr = s.errors ? Object.keys(s.errors).length : 0;
                    if (p.status === 'SUCCESS') toast('Analysis refreshed in ' + (s.seconds || '?') + 's', 'success');
                    else if (p.status === 'PARTIAL') toast('Refreshed with ' + nErr + ' warning(s): ' + Object.values(s.errors || {}).slice(0, 2).join(' | '), 'warn', 9000);
                    else toast('Refresh failed: ' + (p.error || (s && s.error) || 'see server log'), 'error');
                    setTimeout(() => setProgress(0), 600);
                    emit('qp:refreshed', p);
                }
            }, 700);
        }
        const refreshIcon = btn ? btn.querySelector('.ico').innerHTML : '';
        if (btn) {
            if (!has('market.refresh')) { btn.disabled = true; btn.title = 'Needs market.refresh permission'; }
            btn.addEventListener('click', async () => {
                if (refreshState.job) return;
                try {
                    const r = await api('/api/v1/market/refresh', { method: 'POST' });
                    setProgress(3, 'Starting…');
                    attachJob(r.job_uuid);
                } catch (e) { /* toasted */ }
            });
        }
        window.addEventListener('keydown', (e) => {
            if (e.key === 'r' && (e.altKey) && btn && !btn.disabled) { e.preventDefault(); btn.click(); }
        });
        AAP.startRefresh = () => { if (btn && !btn.disabled) btn.click(); };
        AAP.attachJob = attachJob;
    }

    const AAP = {
        config: CONFIG, api, poll, esc, ago, toast, fmtNum, fmtInt, fmtSigned, fmtPct, fmtProb, fmtInr, fmtCompactInr, fmtCompact,
        fmtDate, fmtDateIST, fmtTimeIST, fmtDay, toDate, pill, statusPill, signalPill, verdictKind, cls, flash, setNum, setMeter,
        debounce, has, emit, modal, qs, qsa, istParts,
    };
    window.AAP = AAP;
    document.addEventListener('DOMContentLoaded', () => { if (qs('.topbar')) initTopbar(); });
})();
