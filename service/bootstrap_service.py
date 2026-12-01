"""Start-up bootstrap: first admin from env (optional), interrupted-job reconciliation, housekeeping."""
import logging

from common import constants
from data import dao
from service import user_service
from util.environment_util import get_environment_variable, read_vault_secret_or_environment_variable

log = logging.getLogger("app")


def bootstrap_admin() -> None:
    if dao.count_users() > 0:
        return
    username = get_environment_variable(constants.ENV_PARAMETER_BOOTSTRAP_ADMIN_USERNAME)
    password = read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_BOOTSTRAP_ADMIN_PASSWORD)
    if username and password:
        try:
            user_service.create_user(username, password, constants.ROLE_ADMIN, created_by="bootstrap")
            log.info("bootstrap admin '%s' created from environment", username)
        except ValueError as exc:
            log.warning("bootstrap admin not created: %s", exc)
    else:
        log.info("no users yet - open the app in a browser on this machine to create the first admin")


def reconcile_orphaned_runs() -> None:
    try:
        n = dao.mark_running_jobs_interrupted()
        if n:
            log.info("marked %d job(s) INTERRUPTED (process restarted while running)", n)
    except Exception as exc:
        log.warning("job reconciliation skipped: %s", exc)


def housekeeping() -> None:
    for label, fn in (("snapshots", lambda: dao.prune_snapshots(7)), ("analysis", lambda: dao.prune_analysis(20)),
                      ("5m candles", lambda: dao.prune_candles("5m", 75))):
        try:
            n = fn()
            if n:
                log.info("housekeeping: pruned %d old %s", n, label)
        except Exception as exc:
            log.warning("housekeeping %s skipped: %s", label, exc)
