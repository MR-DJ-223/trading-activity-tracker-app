/* Configuration page: provider, Dhan credentials, settings groups, password. */
(() => {
    'use strict';
    const A = window.AAP;
    const { esc, api, qs, qsa } = A;
    const canManage = A.has('config.manage');
    const GROUPS = {
        data: ['Data & refresh', 'How often quotes refresh and which indices the full analysis covers.'],
        contracts: ['Contract specifications', 'Exchange lot sizes (verify after any NSE/BSE revision).'],
        costs: ['Statutory charges & brokerage', 'Defaults reflect STT from 1 Apr 2026 (options 0.15% sell, futures 0.05% sell), NSE 0.03503% / BSE 0.0325% options turnover, SEBI Rs10/cr, stamp 0.003% buy, GST 18%.'],
        paper: ['Paper-trading realism', 'Slippage on top of the live bid/ask, account size and safety caps.'],
        models: ['Model settings', 'Consensus threshold, weight mode, option-math risk-free rate and opening-gap thresholds.'],
        algos: ['Algorithm weights', 'Per-algorithm enable switch and weight used by the weighted consensus.'],
    };

    function inputFor(item) {
        const id = 'set-' + item.key;
        const dis = canManage ? '' : ' disabled';
        if (item.type === 'bool') {
            return '<label class="toggle"><input type="checkbox" id="' + id + '" data-key="' + esc(item.key) + '" data-type="bool"' + (item.value ? ' checked' : '') + dis + '><span class="track"></span>' + esc(item.label) + '</label>';
        }
        if (item.type === 'choice') {
            return '<div class="field"><label for="' + id + '">' + esc(item.label) + '</label><select id="' + id + '" data-key="' + esc(item.key) + '" data-type="choice"' + dis + '>' +
                item.choices.map((c) => '<option value="' + esc(c) + '"' + (c === item.value ? ' selected' : '') + '>' + esc(c) + '</option>').join('') + '</select></div>';
        }
        if (item.type === 'multi') {
            return '<div class="field"><span class="field-label">' + esc(item.label) + '</span><div class="row" data-key="' + esc(item.key) + '" data-type="multi">' +
                item.choices.map((c) => '<label class="toggle"><input type="checkbox" value="' + esc(c) + '"' + ((item.value || []).indexOf(c) >= 0 ? ' checked' : '') + dis + '><span class="track"></span>' + esc(c) + '</label>').join('') + '</div></div>';
        }
        const step = item.type === 'int' ? '1' : 'any';
        return '<div class="field"><label for="' + id + '">' + esc(item.label) + '</label><input type="number" id="' + id + '" data-key="' + esc(item.key) + '" data-type="' + item.type + '" step="' + step + '"' +
            (item.min !== undefined ? ' min="' + item.min + '"' : '') + (item.max !== undefined ? ' max="' + item.max + '"' : '') + ' value="' + esc(item.value) + '"' + dis + '>' +
            '<span class="field-hint">default ' + esc(item.default) + (item.min !== undefined ? ' · ' + item.min + '–' + item.max : '') + '</span></div>';
    }

    function renderGroups(cfg) {
        const root = qs('#settings-groups');
        root.innerHTML = Object.keys(GROUPS).filter((g) => cfg.groups[g]).map((g) => {
            const items = cfg.groups[g].filter((i) => i.key !== 'active_provider');
            return '<section class="card mt" data-group="' + g + '"><div class="card-head"><div><h2 class="card-title">' + esc(GROUPS[g][0]) + '</h2><div class="card-sub">' + esc(GROUPS[g][1]) + '</div></div>' +
                (canManage ? '<button class="btn btn-primary btn-sm" type="button" data-save="' + g + '">Save</button>' : '') + '</div>' +
                '<div class="form-grid">' + items.map(inputFor).join('') + '</div></section>';
        }).join('');
        qsa('[data-save]', root).forEach((b) => b.addEventListener('click', () => saveGroup(b.dataset.save, b)));
    }

    async function saveGroup(group, btn) {
        const card = qs('[data-group="' + group + '"]');
        const settings = {};
        qsa('[data-key]', card).forEach((el) => {
            const key = el.dataset.key;
            const t = el.dataset.type;
            if (t === 'bool') settings[key] = el.checked;
            else if (t === 'multi') settings[key] = qsa('input:checked', el).map((x) => x.value);
            else if (t === 'choice') settings[key] = el.value;
            else settings[key] = el.value === '' ? null : Number(el.value);
        });
        btn.disabled = true;
        try {
            await api('/api/v1/config', { method: 'PUT', body: { settings } });
            A.toast('Saved ' + GROUPS[group][0].toLowerCase(), 'success');
        } catch (e) { /* toasted */ } finally { btn.disabled = false; }
    }

    function renderDhan(d) {
        qs('#dhan-pill').innerHTML = d.configured ? A.pill('configured', 'up') : A.pill('not configured', 'neutral');
        qs('#dhan-id-hint').textContent = d.client_id_masked ? 'current: ' + d.client_id_masked : '';
        qs('#dhan-token-hint').textContent = d.token_masked ? 'current token ends …' + d.token_masked.slice(-4) + ' · stored in ' + d.storage : 'stored in ' + d.storage;
        if (!d.editable) qsa('#dhan-form input, #dhan-form button').forEach((x) => { if (x.id !== 'dhan-test') x.disabled = true; });
    }

    function renderProvider(p) {
        qsa('input[name="provider"]').forEach((r) => { r.checked = r.value === p; });
        qs('#prov-pill').innerHTML = A.pill('active: ' + p.toUpperCase(), 'info');
    }

    function renderUpstox(u) {
        if (!u || !qs('#upstox-pill')) return;
        qs('#upstox-pill').innerHTML = u.configured ? A.pill('configured', 'up') : A.pill('not configured', 'neutral');
        qs('#upstox-token-hint').textContent = u.token_masked ? 'current token ends …' + u.token_masked.slice(-4) + ' · stored in ' + u.storage : 'stored in ' + u.storage;
        if (!u.editable) qsa('#upstox-form input, #upstox-form button').forEach((x) => { if (x.id !== 'upstox-test') x.disabled = true; });
    }

    function renderAngel(a) {
        if (!a || !qs('#angel-pill')) return;
        qs('#angel-pill').innerHTML = a.configured ? A.pill('configured', 'up') : A.pill('not configured', 'neutral');
        qs('#angel-apikey-hint').textContent = a.api_key_masked ? 'current key ends …' + a.api_key_masked.slice(-4) + ' · stored in ' + a.storage : 'stored in ' + a.storage;
        qs('#angel-code-hint').textContent = a.client_code_masked ? 'current: ' + a.client_code_masked : '';
        if (!a.editable) qsa('#angel-form input, #angel-form button').forEach((x) => { if (x.id !== 'angel-test') x.disabled = true; });
    }

    async function load() {
        const cfg = await api('/api/v1/config');
        renderProvider(cfg.values.active_provider);
        renderDhan(cfg.dhan);
        renderUpstox(cfg.upstox);
        renderAngel(cfg.angelone);
        renderGroups(cfg);
    }

    qsa('input[name="provider"]').forEach((r) => r.addEventListener('change', async () => {
        try {
            const res = await api('/api/v1/config/provider', { method: 'POST', body: { provider: r.value } });
            renderProvider(res.provider);
            const sel = qs('#provider-select');
            if (sel) sel.value = res.provider;
            A.config.provider = res.provider;
            if (res.note) A.toast(res.note, 'warn'); else A.toast('Provider switched to ' + res.label + (res.latency_ms ? ' (' + res.latency_ms + ' ms)' : ''), 'success');
        } catch (e) { load(); }
    }));

    qs('#dhan-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        try {
            const d = await api('/api/v1/config/dhan', { method: 'POST', body: { client_id: qs('#dhan-id').value, access_token: qs('#dhan-token').value } });
            qs('#dhan-token').value = '';
            renderDhan(d);
            A.toast('Dhan credentials saved to .env', 'success');
        } catch (err) { /* toasted */ }
    });
    qs('#dhan-test').addEventListener('click', async () => {
        const box = qs('#dhan-result');
        box.classList.remove('hidden', 'warn');
        box.textContent = 'Testing…';
        try {
            const r = await api('/api/v1/config/dhan/test', { method: 'POST', body: { client_id: qs('#dhan-id').value || null, access_token: qs('#dhan-token').value || null } });
            box.classList.toggle('warn', !r.ok);
            const prof = r.profile || {};
            box.innerHTML = (r.ok ? '<b class="up">Connected</b>' : '<b class="down">Failed</b>') + ' · ' + esc(r.message) + (r.latency_ms ? ' · ' + r.latency_ms + ' ms' : '') +
                (r.ok ? '<br>Token valid until: ' + esc(prof.token_validity || 'n/a') + ' · Data plan: ' + esc(prof.data_plan || 'n/a') + ' (' + esc(prof.data_validity || '') + ')' : '') +
                (r.sample ? '<br>Sample quotes: ' + Object.keys(r.sample).map((k) => esc(k) + ' ' + A.fmtNum(r.sample[k])).join(' · ') + ' (' + r.quote_latency_ms + ' ms)' : '') +
                (r.quote_error ? '<br><span class="down">Quote check: ' + esc(r.quote_error) + '</span>' : '');
        } catch (err) { box.textContent = err.message; box.classList.add('warn'); }
    });
    qs('#dhan-clear').addEventListener('click', async () => {
        try { renderDhan(await api('/api/v1/config/dhan', { method: 'DELETE' })); A.toast('Dhan credentials cleared', 'info'); } catch (e) { /* toasted */ }
    });
    qs('#health-btn').addEventListener('click', async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
            const h = await api('/api/v1/config/health');
            qs('#health-wrap').classList.remove('hidden');
            const row = (name, x) => '<tr><td><b>' + name + '</b></td><td>' + (x.ok ? A.pill('ok', 'up') : A.pill('down', 'down')) + '</td><td class="right">' + (x.latency_ms !== null && x.latency_ms !== undefined ? x.latency_ms + ' ms' : '—') + '</td><td class="small">' + esc(x.message || '') + '</td></tr>';
            qs('#health-table tbody').innerHTML = row('Free (NSE / BSE)', h.free) + row('Upstox API', h.upstox || {}) + row('Angel One SmartAPI', h.angelone || {}) + row('DhanHQ', h.dhan);
        } catch (err) { /* toasted */ } finally { btn.disabled = false; }
    });
    qs('#pw-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        try {
            await api('/api/v1/account/password', { method: 'POST', body: { current: qs('#pw-cur').value, new: qs('#pw-new').value } });
            qs('#pw-cur').value = '';
            qs('#pw-new').value = '';
            A.toast('Password changed', 'success');
        } catch (err) { /* toasted */ }
    });

    if (qs('#upstox-form')) {
        qs('#upstox-form').addEventListener('submit', async (e) => {
            e.preventDefault();
            try {
                const u = await api('/api/v1/config/upstox', { method: 'POST', body: { access_token: qs('#upstox-token').value } });
                qs('#upstox-token').value = '';
                renderUpstox(u);
                A.toast('Upstox token saved to .env', 'success');
            } catch (err) { /* toasted */ }
        });
        qs('#upstox-test').addEventListener('click', async () => {
            const box = qs('#upstox-result');
            box.classList.remove('hidden', 'warn');
            box.textContent = 'Testing…';
            try {
                const r = await api('/api/v1/config/upstox/test', { method: 'POST', body: { access_token: qs('#upstox-token').value || null } });
                box.classList.toggle('warn', !r.ok);
                box.innerHTML = (r.ok ? '<b class="up">Connected</b>' : '<b class="down">Failed</b>') + ' · ' + esc(r.message) + (r.latency_ms ? ' · ' + r.latency_ms + ' ms' : '') +
                    (r.sample ? '<br>Sample quotes: ' + Object.keys(r.sample).map((k) => esc(k) + ' ' + A.fmtNum(r.sample[k])).join(' · ') + ' (' + r.quote_latency_ms + ' ms)' : '') +
                    (r.quote_error ? '<br><span class="down">Quote check: ' + esc(r.quote_error) + '</span>' : '');
            } catch (err) { box.textContent = err.message; box.classList.add('warn'); }
        });
        qs('#upstox-clear').addEventListener('click', async () => {
            try { renderUpstox(await api('/api/v1/config/upstox', { method: 'DELETE' })); A.toast('Upstox credentials cleared', 'info'); } catch (e) { /* toasted */ }
        });
    }
    if (qs('#angel-form')) {
        qs('#angel-form').addEventListener('submit', async (e) => {
            e.preventDefault();
            try {
                const a = await api('/api/v1/config/angelone', {
                    method: 'POST',
                    body: { api_key: qs('#angel-apikey').value, client_code: qs('#angel-code').value, pin: qs('#angel-pin').value, totp_secret: qs('#angel-totp').value },
                });
                qs('#angel-apikey').value = '';
                qs('#angel-pin').value = '';
                qs('#angel-totp').value = '';
                renderAngel(a);
                A.toast('Angel One credentials saved to .env', 'success');
            } catch (err) { /* toasted */ }
        });
        qs('#angel-test').addEventListener('click', async () => {
            const box = qs('#angel-result');
            box.classList.remove('hidden', 'warn');
            box.textContent = 'Testing…';
            try {
                const r = await api('/api/v1/config/angelone/test', {
                    method: 'POST',
                    body: { api_key: qs('#angel-apikey').value || null, client_code: qs('#angel-code').value || null, pin: qs('#angel-pin').value || null, totp_secret: qs('#angel-totp').value || null },
                });
                box.classList.toggle('warn', !r.ok);
                box.innerHTML = (r.ok ? '<b class="up">Connected</b>' : '<b class="down">Failed</b>') + ' · ' + esc(r.message) + (r.latency_ms ? ' · ' + r.latency_ms + ' ms' : '') +
                    (r.sample ? '<br>Sample quotes: ' + Object.keys(r.sample).map((k) => esc(k) + ' ' + A.fmtNum(r.sample[k])).join(' · ') + ' (' + r.quote_latency_ms + ' ms)' : '') +
                    (r.quote_error ? '<br><span class="down">Quote check: ' + esc(r.quote_error) + '</span>' : '');
            } catch (err) { box.textContent = err.message; box.classList.add('warn'); }
        });
        qs('#angel-clear').addEventListener('click', async () => {
            try { renderAngel(await api('/api/v1/config/angelone', { method: 'DELETE' })); A.toast('Angel One credentials cleared', 'info'); } catch (e) { /* toasted */ }
        });
    }
    load();
})();
