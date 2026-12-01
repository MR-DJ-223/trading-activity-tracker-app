# App Blueprint — Flask agent + services + UI (for humans and any AI assistant)

This file describes how to build an internal ops application the way the **Ansible Admin
Portal** is built: one Python process with an **agent** thread, a **service layer**,
**clients** for external systems, a **single database**, a **server-rendered UI** with
plain JS, and the same code running on a **laptop** and in an **EKS pod**.

Use it to start a new app (copy the skeleton, then add your own services) or to extend
an existing one. It is written for any AI coding assistant (Devin, GitHub Copilot,
Cursor, Claude, ChatGPT, Windsurf): rules are explicit, every layer has a template, and
there is a step-by-step recipe and a definition of done.

> **How to use this file in a new repository**
> 1. Copy this file to the new repo as `AGENTS.md` (read by most AI tools) and/or
>    `.github/copilot-instructions.md` (GitHub Copilot).
> 2. Fill in **§1 App definition** — that is the only app-specific part.
> 3. Follow **§15 Bootstrap a new app** to copy the generic skeleton from this repo.
> 4. Add each feature with **§11 Recipe: add a service**.

---

## 0. Rules for AI assistants (read first, every session)

1. **Read before writing.** Open `AGENTS.md`, `.github/AGENT_HANDOFF.md` (what was built,
   in order) and `.github/PROJECT_STATE.md` (feature status) before changing code. Do
   not rebuild something that already exists — search for it first.
2. **Follow the layers** (§3). A controller never talks to the database or an external
   API directly; a client never contains business rules.
3. **Reuse the helpers** listed in §5–§9 instead of writing new ones (env/secret reading,
   auth decorators, `AAP.api`, pagination, logging).
4. **Never put secrets in code, logs, tests, commits or chat.** Secrets come only from
   `.env` (laptop, git-ignored) or Vault-agent files (pod).
5. **Anything that changes a real system** (VMs, cloud, AAP, repos, certs) must have: a
   permission, a block-list / Tier-0 guard, a preview, a size cap, an audit record, and
   an execution switch (§8). Default to read-only.
6. **Ask before destructive or irreversible actions** (deleting data, force-push,
   history rewrite, running write operations against production).
7. **Verify** with §13 before saying "done". Report what you could not verify.
8. **Keep the docs current**: append to `.github/AGENT_HANDOFF.md`, update
   `PROJECT_STATE.md` and `.env.example` when you add a feature or a setting.
9. Match existing style. Don't add comments, docstrings or type hints to code you did not
   touch. Don't add dependencies without a reason (prefer versions published > 7 days ago,
   pin them).

---

## 1. App definition (fill this in for each new app)

```yaml
app_name:        <Example Ops Portal>            # constants.APP_NAME
app_slug:        <example-ops-portal>            # image / k8s / log names
table_prefix:    <eop_>                          # every DB table starts with this
port:            <8600>
purpose:         <one sentence: who uses it and for what>
python:          3.9 compatible (image base) - develop on any newer version
services:                                        # one entry per feature (see §11)
  - name: <inventory>     purpose: <list X from Y>        writes_external: no
  - name: <remediation>   purpose: <fix X on Y>           writes_external: yes  # needs §8
integrations:                                    # external systems -> one client each
  - <TFE / AAP / Vault / Venafi / AWS / Azure / GCP / ServiceNow / Bitbucket / Argo ...>
permissions:                                     # feature.action keys, see §7
  - <inventory.view>, <remediation.run>, admin.users, admin.activity, config.view, config.manage
roles:           admin (all), operator (view + run), viewer (view)
runtime:         laptop (.env + CLI logins)  |  EKS pod (Vault agent, IRSA-free)
database:        SQLite locally, PostgreSQL in the pod
```

---

## 2. Architecture at a glance

```
entrypoint.py
   ├─ load .env, configure loggers
   ├─ init_db()                 data/db.py      create tables + additive migrations
   ├─ bootstrap                 service/bootstrap_service.py   first admin, permissions
   ├─ startup reconcile         close runs a restart killed, one-time data migrations
   └─ Agent (threading.Thread)  agent/agent.py
         ├─ run()               optional background loop / job queue (threads/)
         └─ start_flask()       registers blueprints -> util/flask_util.initialise_flask
                                 gevent WSGI in pod, Werkzeug dev server on laptop

HTTP request
   controllers/<x>_api.py  (Blueprint, decorators: auth, permission, logging, activity)
      └─ service/<x>_service.py   business rules, guards, caching, background jobs
            ├─ clients/<system>_client.py   one class per external system (HTTP / SDK)
            └─ data/dao.py  -> data/models.py (SQLAlchemy)  -> data/db.py (engine)

UI
   templates/base.html  (sidebar, topbar, CSRF, window.APP_CONFIG)  <- every page extends it
   templates/<area>/<page>.html  +  static/js/<page>.js  (uses window.AAP helpers)
   static/css/portal.css  (one stylesheet, light + dark)
```

**Dependency rule (never break it):**
`controllers → service → (clients | dao)`; `dao → models → db`; `util`, `common`,
`security` may be used by every layer; nothing imports from `controllers`.

---

## 3. Folder structure

```
<app>/
├── entrypoint.py              process start (see §2); nothing else
├── agent/agent.py             Agent thread: config from env, blueprint list, start_flask()
├── threads/                   OPTIONAL generic worker infrastructure
│   ├── custom_threadpool.py   ThreadPoolExecutor wrapper (bounded workers)
│   └── custom_queue.py        in-process job queue for the agent loop
├── controllers/               HTTP only: parse/validate input, call a service, shape output
│   ├── health.py              /health (liveness) + /readyz (DB ping)
│   ├── error_handler.py       JSON errors for /api/*, HTML error page otherwise
│   ├── auth_ui.py             login / logout
│   ├── dashboard_ui.py        ALL page routes (render_template) + page permissions
│   ├── admin_users_api.py     users + permissions
│   ├── activity_api.py        audit log
│   ├── config_api.py          block rules / settings
│   └── <feature>_api.py       one blueprint per feature, ROOT = "/api/v1/<feature>"
├── service/                   business logic - the only place with rules
│   ├── auth_service.py, user_service.py, bootstrap_service.py
│   ├── block_rules.py + tier0.py   "never touch" guard used by every write path
│   └── <feature>_service.py
├── clients/                   one per external system; no business rules
│   ├── vault_client.py, vault_agent_client.py   Vault (approle / agent token)
│   ├── custom_client_exception.py
│   └── <system>_client.py
├── data/
│   ├── db.py                  engine, session_scope(), init_db(), additive migrations
│   ├── models.py              SQLAlchemy models (table prefix!), each with to_dict()
│   └── dao.py                 all queries; returns dicts, never ORM objects
├── security/
│   ├── auth_required.py       login_required, session_or_api_key_required,
│   │                          permission_required, admin_required, current_user()
│   ├── api_enhanced_logger.py api_enhanced_logger, track_activity (audit trail)
│   ├── api_key_decorator.py, password_util.py (bcrypt)
├── common/constants.py        APP_NAME, ENV_PARAMETER_* / ENV_DEFAULT_*, PERM_*, roles
├── util/
│   ├── environment_util.py    get_environment_variable, get_bool_env, get_int_env,
│   │                          read_vault_secret_or_environment_variable
│   ├── runtime.py             in_pod() / runtime_mode(): laptop vs pod
│   ├── flask_util.py          initialise_flask(): CSRF, session cookies, server choice
│   ├── log_util.py (+ mask expressions), request_util.py (int_arg ...)
├── templates/
│   ├── base.html, login.html, error.html, dashboard.html, help.html, config.html
│   ├── admin/users.html, admin/activity_log.html
│   └── <area>/<page>.html
├── static/
│   ├── css/portal.css         the only stylesheet (light + dark)
│   └── js/portal.js           window.AAP = {api, poll, toast, esc, ago, fmtDate, pill, ...}
│       js/<page>.js           one IIFE per page
├── tests/                     unittest; test_<area>.py; no network, no real secrets
├── scripts/                   dev/ops tools: check_py39.py, check_js.py, check_k8s.py,
│                              render_k8s.py, migrate_sqlite_to_postgres.py
├── docs/                      DEPLOY_EKS.md, APP_BLUEPRINT.md (this file), runbooks
├── k8s/{DEV,PROD}/            GENERATED by scripts/render_k8s.py - do not hand-edit
├── docker/certs/              internal CA bundle copied into the image
├── .github/
│   ├── workflows/             build-and-push.yml, deploy.yml (manual / gated)
│   ├── instructions/          backend.instructions.md, frontend.instructions.md
│   ├── AGENT_HANDOFF.md, PROJECT_STATE.md, copilot-instructions.md
├── Dockerfile, .dockerignore, requirements.txt, .env.example, .gitignore
├── AGENTS.md, README.md, run_local.ps1
```

Naming: files `snake_case.py`; blueprints `<feature>_api` / `<area>_ui`; routes
`/api/v1/<feature>/<action>` (API) and `/<area>/<page>` (UI); permissions
`<feature>.<action>`; activity actions `"<feature>.<action>"`; tables `<prefix><plural>`.

---

## 4. Runtime model: agent, threads, background jobs

**Agent** (`agent/agent.py`) is a `threading.Thread` started by `entrypoint.py`. It reads
all server settings from env in `__init__`, `run()` hosts an optional background loop,
and `start_flask()` blocks serving HTTP. Register every blueprint in `start_flask()`
(and in the CSRF-exempt list if it is a JSON API).

Two patterns for long work — pick one per feature:

**A. Async job started from an API call (most features)**
```python
_progress: Dict[str, Dict[str, Any]] = {}       # live progress for polling (per process)
_lock = threading.Lock()
_running: Dict[str, str] = {}                    # single-flight: one run per key

def start_async(key: str, triggered_by: str) -> dict:
    with _lock:
        if _running.get(key):                    # attach instead of starting a second run
            return {"job_uuid": _running[key], "status": "RUNNING"}
        job_uuid = str(uuid.uuid4())
        _running[key] = job_uuid
    dao.create_job(job_uuid=job_uuid, job_type="<feature>.<action>", triggered_by=triggered_by, params={...})
    threading.Thread(target=_worker, args=(job_uuid, key), daemon=True, name=f"<feature>-{key}").start()
    return {"job_uuid": job_uuid, "status": "RUNNING"}

def _worker(job_uuid, key):
    try:
        ...                                      # do the work, update _progress
        dao.update_job(job_uuid, status="SUCCESS", result_summary={...})
    except Exception as e:
        dao.update_job(job_uuid, status="FAILED", result_summary={"error": str(e)[:500]})
    finally:
        with _lock:
            _running.pop(key, None)
```
The DB row is the durable record; `_progress` is only for live polling. On startup,
mark runs that were RUNNING when the process died as INTERRUPTED (see
`entrypoint._reconcile_orphaned_runs`). The UI polls `GET .../progress/<uuid>` with
`AAP.poll`.

**B. Agent loop + queue (scheduled / continuous work)** — `threads/custom_queue.py` +
`threads/custom_threadpool.py`: controllers enqueue jobs, `Agent.run()` drains the queue
into a bounded pool every N seconds. Use for periodic syncs.

Rules for any background work:
- bounded concurrency (`ThreadPoolExecutor(max_workers=N)` or a `BoundedSemaphore`);
  caps come from env but can only be lowered, never raised past a hard maximum;
- single-flight per key (same workspace / cloud / account never runs twice at once);
- cancel flag checked between items; never block the request thread;
- in-memory state means **one replica** (k8s `replicas: 1`, `strategy: Recreate`) until
  progress/locks move to the DB.

---

## 5. Layer templates

### 5.1 Constants and settings — `common/constants.py`
```python
APP_NAME: str = "<Example Ops Portal>"
ENV_PARAMETER_<THING>_URL: str = "<THING>_URL"
ENV_DEFAULT_<THING>_URL: str = "https://<thing>.internal"
ENV_PARAMETER_<THING>_TOKEN: str = "<THING>_TOKEN"          # a secret: read via vault helper
PERM_<FEATURE>_VIEW: str = "<feature>.view"
PERM_<FEATURE>_RUN: str = "<feature>.run"
ALL_PERMISSIONS: list = [(PERM_<FEATURE>_VIEW, "View ..."), (PERM_<FEATURE>_RUN, "Run ...")]
DEFAULT_ROLE_PERMISSIONS: dict = {ROLE_ADMIN: [p for p, _ in ALL_PERMISSIONS], ROLE_OPERATOR: [...], ROLE_VIEWER: [...]}
```
Every new setting also goes into `.env.example` (with a comment) and, if the pod needs
it, into `scripts/render_k8s.py`.

### 5.2 Reading config and secrets
```python
from util.environment_util import get_environment_variable, get_bool_env, get_int_env, \
    read_vault_secret_or_environment_variable
url = get_environment_variable(constants.ENV_PARAMETER_X_URL, constants.ENV_DEFAULT_X_URL)
token = read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_X_TOKEN)   # secrets ONLY this way
```
`read_vault_secret_or_environment_variable` reads `$SECRETS_BASE_PATH/<key lower-case>`
(Vault agent file in the pod) and falls back to the env var (laptop `.env`). Never
`os.getenv` for a secret. `util.runtime.in_pod()` tells laptop from pod.

### 5.3 Client — `clients/<system>_client.py`
```python
class <System>Client:
    """Thin wrapper over <System>'s API. No business rules, no DB access."""
    def __init__(self, base_url=None, token=None, timeout=30):
        self.base_url = (base_url or get_environment_variable(...)).rstrip("/")
        self.token = token or read_vault_secret_or_environment_variable(...)
        self.timeout = timeout
        self.verify = get_bool_env(constants.ENV_PARAMETER_VERIFY_SSL, "true")

    @classmethod
    def from_env(cls): return cls()

    def get_thing(self, thing_id: str) -> dict:
        r = requests.get(f"{self.base_url}/things/{quote(thing_id)}", headers=self._headers(),
                         timeout=self.timeout, verify=self.verify)
        if r.status_code != 200:
            raise CustomClientException(r.status_code, f"<System> get_thing failed: {r.status_code}")
        return r.json()
```
Always a timeout; raise a typed exception with a message that never contains the token;
validate identifiers before they reach a URL, CLI argv or SDK call.

### 5.4 Model + DAO — `data/models.py`, `data/dao.py`
```python
class Thing(Base):
    __tablename__ = "<prefix>things"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    def to_dict(self) -> dict: return {"id": self.id, "name": self.name, "created_at": self.created_at.isoformat()}

def list_things() -> list[dict]:                   # dao: always dicts, always session_scope
    with session_scope() as s:
        return [r.to_dict() for r in s.execute(select(Thing).order_by(Thing.name)).scalars()]
```
- New tables: `Base.metadata.create_all` creates them. New columns on existing tables:
  add `(table, column, DDL)` to `_ADDITIVE_COLUMNS` in `data/db.py` (nullable, additive
  only — never rename/drop in place).
- No string-built SQL. `IN (...)` lists over ~900 items must be chunked (SQLite limit).
- One store per kind of data. If two features need the same data (e.g. VMs), they read
  and write the same table through one service — never a second cache.

### 5.5 Service — `service/<feature>_service.py`
Owns the rules: input validation, guards (§8), caps, caching, background jobs, audit
records, and turning client errors into clear messages. Raise `ValueError` for bad input
(controller → 400), a guard exception for refusals (→ 403), let upstream failures surface
as their own exception (→ 502). Cache expensive reads with a version key (e.g. max
`updated_at`) plus a short re-check interval, and expose `get(force=False)`.

### 5.6 Controller — `controllers/<feature>_api.py`
```python
<feature>_api = Blueprint("<feature>_api", __name__)
ROOT = "/api/v1/<feature>"

@<feature>_api.route(f"{ROOT}/things", methods=["POST"])
@session_or_api_key_required                         # 1. who
@permission_required(constants.PERM_<FEATURE>_RUN)   # 2. allowed?
@api_enhanced_logger                                 # 3. request logging
@track_activity("<feature>.create", extract_target=lambda k, b: b.get("name"))   # 4. audit (writes)
def create_thing():
    body = request.get_json(silent=True) or {}
    try:
        return jsonify(<feature>_service.create(name=body.get("name"), triggered_by=current_user() or "api")), HTTPStatus.CREATED
    except tier0.Tier0Blocked as e:
        return jsonify({"message": str(e)}), HTTPStatus.FORBIDDEN
    except ValueError as e:
        return jsonify({"message": str(e)}), HTTPStatus.BAD_REQUEST
```
`HTTPStatus` only (no bare ints). Paged list endpoints take `offset`/`limit` via
`int_arg(value, default, min, max)` and return `{"total", "offset", "<items>"}`; offer
`format=csv` for exports (neutralise cells starting with `= + - @`). Register the
blueprint in `agent.py` (both lists for JSON APIs).

### 5.7 UI page — route, template, JS
```python
# controllers/dashboard_ui.py
@dashboard_ui.route("/<area>/<page>", methods=["GET"])
@permission_required(constants.PERM_<FEATURE>_VIEW)
def <area>_<page>():
    return render_template("<area>/<page>.html", active_page="<area>.<page>", **_ctx())
```
```jinja
{% extends "base.html" %}
{% block title %}<Area> &middot; <Page>{% endblock %}
{% block content %}
<div class="page-head"><div><h1 class="page-title"><Page></h1><p class="page-sub"><what it is for></p></div>
  <div class="page-actions"><button class="btn btn-primary" id="x-run"
     {% if '<feature>.run' not in permissions and role != 'admin' %}disabled{% endif %}>Run</button></div></div>
<section class="card"><div class="card-head"><h2 class="card-title">Items</h2></div>
  <div class="table-wrap"><table class="data-table" id="x-table"><tbody></tbody></table></div>
  <div class="pager" id="x-pager"></div></section>
{% endblock %}
{% block scripts %}<script src="{{ url_for('static', filename='js/<page>.js') }}?v={{ cache_buster | default('1') }}"></script>{% endblock %}
```
```js
// static/js/<page>.js
(() => {
    const { api, esc, toast } = window.AAP;
    async function load() {
        try {
            const r = await api('/api/v1/<feature>/things?limit=100');
            document.querySelector('#x-table tbody').innerHTML = r.items.map((t) => `<tr><td>${esc(t.name)}</td></tr>`).join('');
        } catch { /* AAP.api already toasted */ }
    }
    load();
})();
```
Add the sidebar link in `templates/base.html` (guarded by the permission) and a
dashboard tile if it is a main feature.

### 5.8 Tests — `tests/test_<feature>.py`
`unittest`, no network: patch clients (`unittest.mock.patch`) and use a temp SQLite
engine (`patch.object(db, "_SessionFactory", sessionmaker(bind=engine))`). Test the
rules that matter: guards refuse, caps hold, partial results never delete data, parsing
of real-looking fixtures (anonymised). Run tests that need a mode switch with
`patch.dict(os.environ, {...})`.

---


## 6. Data and state rules

- **Laptop**: SQLite (`data/<app>.db`, git-ignored). **Pod**: PostgreSQL only — the
  pod refuses the SQLite fallback so data is never silently written to container disk.
- One-off copy laptop → Postgres: `scripts/migrate_sqlite_to_postgres.py` (refuses to
  write into non-empty tables).
- **Never commit** the DB, caches, logs, backups or exports (`.gitignore` covers
  `data/*.db`, `data/cache/`, `data/backups/`, `logs/`, `*.log`).
- **Freshness is visible**: anything cached from an external system stores
  `collected_at` / `fetched_by`, and the UI shows the age ("collected 3 d ago").
  External systems are called again only when a user asks (Refresh) or for first use.
- **Scoped writes**: a refresh replaces only the scope it covered; a partial or failed
  refresh never deletes rows; an empty result never wipes data.
- Startup data migrations must be idempotent and never block startup on failure.

---

## 7. Auth, permissions, audit

- Local users table (bcrypt), session cookie (HttpOnly, SameSite=Lax, Secure in pod),
  8 h lifetime; first admin bootstrapped from `BOOTSTRAP_ADMIN_*` on an empty DB.
- Machine access: `api-key` header (fully privileged — keep it in Vault, rotate it).
- Roles `admin` / `operator` / `viewer`; fine-grained `PERM_*` keys; admin bypasses.
- Every API endpoint: `session_or_api_key_required` + `permission_required` (or
  `admin_required`). Every UI route: `permission_required` / `login_required`.
- Every write endpoint: `@track_activity("<feature>.<action>")` → Activity Log.
- CSRF: forms and HTML posts are protected; JSON API blueprints are CSRF-exempt and
  rely on session/api-key. The UI always sends `X-CSRFToken` through `AAP.api`.
- Frontend disabling is only a hint; the backend check is the control.

---

## 8. Safety rules for anything that changes real systems

| Control | How (reuse) |
|---|---|
| **Block list** | `service/tier0.py` + `service/block_rules.py`: built-in Tier-0 list from env + Config-page rules (scope apm / workspace / ip-CIDR, actions, mandatory reason, expiry). Every write/probe path calls `tier0.ensure_allowed(..., action=...)` or `ensure_vms_allowed`. |
| **Execution switch** | Write operations against real systems are OFF until approved: `<APP>_EXECUTION_MODE=manual` makes the portal hand out the exact scripts/commands to run by hand; `portal` lets it run them. Enforce at the lowest transport function too. |
| **Preview** | Every write shows exactly what will run (per-target command + script body + hash) before the user confirms. |
| **Caps** | Max targets per run, max concurrency (hard ceiling in code, env may only lower it). |
| **Prod canary** | Prod/DR: one target first; the rest only after it succeeded. |
| **Verdict from evidence** | Success comes from the target's own `RESULT=` line or a follow-up check (e.g. re-ping), never from "the command was delivered". |
| **Never** | change power state, touch credentials/accounts, write auth settings that can lock people out, or act on Tier-0 — unless that IS the feature and it is approved. |
| **Audit** | job row per run (who, what, targets, per-target verdict) + activity log. |

---

## 9. Laptop vs pod (same code)

| | Laptop (`local`) | Pod (`pod`) |
|---|---|---|
| detected by | default | `$SECRETS_BASE_PATH/token` exists or `RUNTIME_MODE=pod` |
| secrets | `.env` | Vault agent files `/vault/secrets/<name>` (same names, lower-case) |
| cloud creds | CLI logins / profiles | minted from Vault with the agent token (`clients/vault_agent_client.py`) |
| server | Flask dev server (`HOST=127.0.0.1` locally) | gevent WSGI, TLS at the ingress |
| database | SQLite | PostgreSQL (Vault-injected `<APP>_DB_*`) |

Never call a CLI (`az`, `gcloud`, `aws`) in pod code paths — use SDK/REST with
Vault-minted credentials. Keep CLI paths behind `in_pod()` for the laptop only.

---

## 10. Frontend rules

- Every page extends `base.html`; page JS is one IIFE using `window.AAP`:
  `api(url, {method, body, quiet})` (CSRF, JSON, toasts errors, throws `err.status`),
  `poll(fn, {interval})` (no overlap, pauses when hidden, backs off), `esc()` (**always**
  escape interpolated data), `ago(iso)` (UTC-safe age), `toast`, `fmtDate`, `pill`,
  `statusPill`.
- Never call `fetch` directly (except optional panels that must stay silent on 403).
- Tables: `.table-wrap > table.data-table`; paginate anything that can exceed ~500 rows;
  no per-row animations.
- Long actions: button-local spinner `<span class="btn-spinner"></span>` + disabled
  button; no full-page loader over big tables.
- Styling only via `static/css/portal.css` classes (`.page-head`, `.card`, `.stats-grid`,
  `.pill-*`, `.tabs/.tab`, `.modal`, `.field`, `.btn-*`); add light + dark variants for
  any new component; no inline colours, no CDN, no build step.
- Accessibility: buttons are `<button>`, tabs use `role="tab"` + `aria-selected`, modals
  close on Escape and return focus, inputs have labels.
- Deep links: pages accept `?<key>=<value>` (e.g. `?workspace=`) so other pages can link in.

---

## 11. Recipe: add a service / feature (end to end)

1. **Define** it in §1 (purpose, writes_external yes/no, permissions).
2. **Constants**: `PERM_*` (+ `ALL_PERMISSIONS`, role defaults), `ENV_PARAMETER_*/ENV_DEFAULT_*`.
3. **Settings**: `.env.example` (commented); pod values/secrets in `scripts/render_k8s.py`,
   re-render `k8s/`.
4. **Client** (if a new external system): §5.3.
5. **Model + DAO** (if it stores data): §5.4; additive columns via `_ADDITIVE_COLUMNS`.
6. **Service**: rules, guards (§8 for writes), caps, single-flight background job (§4).
7. **Controller**: §5.6; register blueprint in `agent/agent.py` (+ CSRF-exempt list).
8. **UI**: route in `dashboard_ui.py`, template, page JS, sidebar link (§5.7).
9. **Tests**: guards, edge cases, parsers, no network (§5.8).
10. **Verify** (§13), then **document**: `.github/AGENT_HANDOFF.md` (what + why + numbers),
    `PROJECT_STATE.md` (status, endpoints), help page entry if user-facing.

---

## 12. Logging

- `logging.getLogger("app")` for operations/errors, `logging.getLogger("audit")` for
  auth and permission events. INFO for state changes, DEBUG for per-request detail.
- Never log secrets, tokens, passwords, full URLs with credentials, or full DB URLs
  (log host/db only). The mask filter in `util/log_util.py` is a safety net, not a plan.
- Stdout is what the cluster collects; file log is optional.

---

## 13. Verification (run before "done")

```powershell
python -B -m unittest discover -s tests          # all tests green
python scripts/check_py39.py                     # syntax/runtime typing valid on the image's Python 3.9
python scripts/check_js.py                       # JS bracket/string/template balance
python scripts/render_k8s.py; python scripts/check_k8s.py   # manifests parse, Vault paths consistent
python -m pyflakes <changed .py files>           # unused imports / undefined names
```
Then restart the app (`py .\entrypoint.py`; the dev server does not reload) and check
the page in the browser in light and dark mode. For data features, smoke the real
endpoints read-only and compare counts with an independent query. State clearly what
was not verified (live systems, browser, pod).

---

## 14. Deployment

- **Image**: internal golden base (`ubi8 python39`), internal CA appended to certifi,
  non-root user (1001), `EXPOSE <port>`, `ENTRYPOINT ["python","entrypoint.py"]`;
  `.dockerignore` keeps `.env`, DB, caches, tests, k8s, `.git` out.
- **Manifests**: generated by `scripts/render_k8s.py` for DEV and PROD from one template
  (Vault annotations, env, probes `/health` + `/readyz`, PVC for caches, 1 replica +
  Recreate while state is in memory). Never hand-edit `k8s/`.
- **CI** (`.github/workflows`): tests on the base image → build → tag with commit SHA →
  push to Quay → deploy (`kubectl apply`, image pinned to the SHA). Keep workflows
  **manual (`workflow_dispatch`) and deploy gated by `vars.DEPLOY_ENABLED`** until the
  environment is approved; PROD behind a GitHub environment with required reviewers.
- Owner checklist (Vault role/paths, IAM, GitHub vars) lives in `docs/DEPLOY_EKS.md`.

---

## 15. Bootstrap a new app from this repository

**Copy as-is (generic skeleton):**
```
entrypoint.py  agent/  util/  security/  common/constants.py (trim to generic keys)
data/db.py  data/models.py (keep User, UserPermission, ActivityLog, JobRun, BlockRule)
data/dao.py (keep users / permissions / activity / jobs / block rules sections)
service/auth_service.py  service/user_service.py  service/bootstrap_service.py
service/block_rules.py  service/tier0.py
clients/vault_client.py  clients/vault_agent_client.py  clients/custom_client_exception.py
controllers/health.py  error_handler.py  auth_ui.py  dashboard_ui.py (keep dashboard, admin,
            config, help routes)  admin_users_api.py  activity_api.py  config_api.py
templates/base.html  login.html  error.html  dashboard.html (empty KPI area)  config.html
          help.html  admin/
static/css/portal.css  static/js/portal.js  user_mgmt.js  activity_log.js  config.js  help.js
scripts/check_py39.py  check_js.py  check_k8s.py  render_k8s.py  migrate_sqlite_to_postgres.py
tests/test_block_rules.py  test_pod_runtime.py  test_migrate_sqlite.py  test_safety_guards.py (generic parts)
Dockerfile  .dockerignore  .gitignore  .env.example (generic part)  requirements.txt (core libs)
.github/workflows/  .github/instructions/  docs/DEPLOY_EKS.md (template)  this file
```
**Do not copy** (Ansible-specific): ping / bulk ping / SSH reconfig / SSH ops / vault-cert /
TFE / onboarding / vend / cloud inventory / VM health services, their clients, controllers,
templates and JS; `data/inventory/`; runbooks, CSV exports, `.env`, any DB file.

**Then rename**: `APP_NAME`, table prefix (search `admin_portal_`), image name
(`ansible-admin-portal` in Dockerfile labels, `render_k8s.py`, workflows), Vault bundle
paths, sidebar groups, port. Run §13 — the empty skeleton must start, log in, show the
dashboard, Users, Activity Log and Config pages, and pass its tests before you add the
first service with §11.

---

## 16. Definition of done (every change)

- [ ] Layers respected (§2); no duplicate helper, store or cache introduced.
- [ ] Auth + permission + audit on every new endpoint; UI buttons guarded.
- [ ] Writes to real systems: block-list guard, preview, caps, execution switch, verdict from evidence.
- [ ] Secrets only via the vault/env helper; nothing sensitive logged or committed.
- [ ] Settings in `.env.example` (+ `render_k8s.py` if the pod needs them).
- [ ] Tests added/updated; §13 checks pass; manual browser check in both themes.
- [ ] `AGENT_HANDOFF.md` / `PROJECT_STATE.md` updated; help text if user-facing.
- [ ] Clear summary for the user: what changed, numbers seen, what was not verified, what they must do.
