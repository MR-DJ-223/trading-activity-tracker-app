/* Activity (audit) log page with paging and filters. */
(() => {
    'use strict';
    const A = window.AAP;
    const { esc, api, qs } = A;
    const LIMIT = 100;
    let offset = 0;
    let total = 0;

    async function load() {
        const u = qs('#f-user').value.trim();
        const a = qs('#f-action').value.trim();
        const q = '?offset=' + offset + '&limit=' + LIMIT + (u ? '&username=' + encodeURIComponent(u) : '') + (a ? '&action=' + encodeURIComponent(a) : '');
        const r = await api('/api/v1/activity' + q);
        total = r.total;
        qs('#act-table tbody').innerHTML = r.items.map((x) => '<tr><td class="nowrap">' + esc(A.fmtDateIST(x.ts)) + ' ' + esc(A.fmtTimeIST(x.ts, true)) + '</td><td>' + esc(x.username) + '</td>' +
            '<td><code>' + esc(x.action) + '</code></td><td class="small">' + esc(x.target || '') + '</td><td>' + (x.status === 'success' ? A.pill('ok ' + (x.http_status || ''), 'up') : A.pill('failed ' + (x.http_status || ''), 'down')) + '</td>' +
            '<td class="small faint">' + esc(x.ip || '') + '</td></tr>').join('') || '<tr><td colspan="6" class="empty">No activity</td></tr>';
        qs('#pg-info').textContent = total ? (offset + 1) + '–' + Math.min(offset + LIMIT, total) + ' of ' + total : '';
        qs('#pg-prev').disabled = offset === 0;
        qs('#pg-next').disabled = offset + LIMIT >= total;
        qs('#csv-link').href = '/api/v1/activity' + q.replace('limit=' + LIMIT, 'limit=1000') + '&format=csv';
    }
    qs('#pg-prev').addEventListener('click', () => { offset = Math.max(0, offset - LIMIT); load(); });
    qs('#pg-next').addEventListener('click', () => { offset += LIMIT; load(); });
    const reload = A.debounce(() => { offset = 0; load(); }, 300);
    qs('#f-user').addEventListener('input', reload);
    qs('#f-action').addEventListener('input', reload);
    load();
})();
