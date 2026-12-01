/* Users admin page. */
(() => {
    'use strict';
    const A = window.AAP;
    const { esc, api, qs, qsa } = A;
    const PERMS = JSON.parse((qs('#perm-data') || {}).textContent || '[]');
    let roleDefaults = {};

    function permBoxes(selected) {
        return '<div class="stack">' + PERMS.map(([key, label]) => '<label class="toggle"><input type="checkbox" value="' + esc(key) + '"' + (selected.indexOf(key) >= 0 ? ' checked' : '') + '><span class="track"></span><b>' + esc(key) + '</b>&nbsp;<span class="faint">' + esc(label) + '</span></label>').join('') + '</div>';
    }

    async function load() {
        const r = await api('/api/v1/admin/users');
        roleDefaults = r.role_defaults || {};
        qs('#users-table tbody').innerHTML = r.items.map((u) => '<tr><td><b>' + esc(u.username) + '</b><div class="tiny faint">since ' + esc(A.fmtDateIST(u.created_at)) + '</div></td>' +
            '<td><select data-role="' + u.id + '">' + ['admin', 'operator', 'viewer'].map((x) => '<option' + (x === u.role ? ' selected' : '') + '>' + x + '</option>').join('') + '</select></td>' +
            '<td>' + (u.is_active ? A.pill('active', 'up') : A.pill('disabled', 'neutral')) + '</td>' +
            '<td>' + (u.role === 'admin' ? '<span class="faint small">all (admin)</span>' : u.permissions.map((p) => '<span class="chip">' + esc(p) + '</span>').join('')) + '</td>' +
            '<td class="small">' + (u.last_login_at ? esc(A.ago(u.last_login_at)) : '<span class="faint">never</span>') + '</td>' +
            '<td class="right nowrap"><button class="btn btn-sm" type="button" data-perm="' + u.id + '">Permissions</button> <button class="btn btn-sm" type="button" data-pw="' + u.id + '">Reset password</button> ' +
            '<button class="btn btn-sm" type="button" data-toggle="' + u.id + '" data-active="' + u.is_active + '">' + (u.is_active ? 'Disable' : 'Enable') + '</button> <button class="btn btn-sm btn-danger" type="button" data-del="' + u.id + '">Delete</button></td></tr>').join('');
        qsa('select[data-role]').forEach((s) => s.addEventListener('change', async () => {
            try { await api('/api/v1/admin/users/' + s.dataset.role, { method: 'PATCH', body: { role: s.value } }); A.toast('Role updated', 'success'); } catch (e) { /* toasted */ }
            load();
        }));
        qsa('button[data-toggle]').forEach((b) => b.addEventListener('click', async () => {
            try { await api('/api/v1/admin/users/' + b.dataset.toggle, { method: 'PATCH', body: { is_active: b.dataset.active !== 'true' } }); } catch (e) { /* toasted */ }
            load();
        }));
        qsa('button[data-del]').forEach((b) => b.addEventListener('click', () => {
            A.modal('<h2>Delete user?</h2><p class="muted">This cannot be undone.</p><div class="modal-actions"><button class="btn" data-close type="button">Cancel</button><button class="btn btn-danger" id="m-del" type="button">Delete</button></div>', (root, close) => {
                qs('#m-del', root).addEventListener('click', async () => {
                    try { await api('/api/v1/admin/users/' + b.dataset.del, { method: 'DELETE' }); close(); load(); } catch (e) { /* toasted */ }
                });
            });
        }));
        qsa('button[data-pw]').forEach((b) => b.addEventListener('click', () => {
            A.modal('<h2>Reset password</h2><div class="field"><label for="m-pw">New password</label><input id="m-pw" type="password" minlength="8" autocomplete="new-password"></div><div class="modal-actions"><button class="btn" data-close type="button">Cancel</button><button class="btn btn-primary" id="m-save" type="button">Reset</button></div>', (root, close) => {
                qs('#m-save', root).addEventListener('click', async () => {
                    try { await api('/api/v1/admin/users/' + b.dataset.pw + '/password', { method: 'POST', body: { password: qs('#m-pw', root).value } }); close(); A.toast('Password reset', 'success'); } catch (e) { /* toasted */ }
                });
            });
        }));
        qsa('button[data-perm]').forEach((b) => b.addEventListener('click', () => {
            const u = r.items.find((x) => String(x.id) === b.dataset.perm);
            A.modal('<h2>Permissions &middot; ' + esc(u.username) + '</h2>' + permBoxes(u.permissions) + '<div class="modal-actions"><button class="btn" data-close type="button">Cancel</button><button class="btn btn-primary" id="m-save" type="button">Save</button></div>', (root, close) => {
                qs('#m-save', root).addEventListener('click', async () => {
                    const perms = qsa('input:checked', root).map((x) => x.value);
                    try { await api('/api/v1/admin/users/' + u.id + '/permissions', { method: 'PUT', body: { permissions: perms } }); close(); load(); } catch (e) { /* toasted */ }
                });
            });
        }));
    }

    qs('#new-user').addEventListener('click', () => {
        A.modal('<h2>New user</h2><div class="form-grid"><div class="field"><label for="m-u">Username</label><input id="m-u" type="text" autocomplete="off"></div>' +
            '<div class="field"><label for="m-p">Password</label><input id="m-p" type="password" autocomplete="new-password"></div>' +
            '<div class="field"><label for="m-r">Role</label><select id="m-r"><option>viewer</option><option>operator</option><option>admin</option></select></div></div>' +
            '<p class="small muted mt-sm">Role defaults: viewer = ' + esc((roleDefaults.viewer || []).join(', ')) + '</p>' +
            '<div class="modal-actions"><button class="btn" data-close type="button">Cancel</button><button class="btn btn-primary" id="m-create" type="button">Create</button></div>', (root, close) => {
            qs('#m-create', root).addEventListener('click', async () => {
                try {
                    await api('/api/v1/admin/users', { method: 'POST', body: { username: qs('#m-u', root).value, password: qs('#m-p', root).value, role: qs('#m-r', root).value } });
                    close();
                    A.toast('User created', 'success');
                    load();
                } catch (e) { /* toasted */ }
            });
        });
    });
    load();
})();
