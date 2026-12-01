"""Agent thread: server config from env, blueprint list, background loop, Flask/WSGI server."""
import logging
import threading
import time

from common import constants
from controllers.activity_api import activity_api
from controllers.admin_users_api import admin_users_api
from controllers.auth_ui import auth_ui
from controllers.config_api import config_api
from controllers.dashboard_ui import dashboard_ui
from controllers.error_handler import error_handler
from controllers.health import health
from controllers.market_api import market_api
from controllers.paper_api import paper_api
from service import bootstrap_service, config_service, market_calendar, paper_trading_service, refresh_service
from threads.custom_threadpool import CustomThreadPool
from util.environment_util import get_environment_variable, get_int_env
from util.flask_util import initialise_flask, serve
from util.time_util import now_ist

log = logging.getLogger("app")

BLUEPRINTS = [health, error_handler, auth_ui, dashboard_ui, admin_users_api, activity_api, config_api, market_api, paper_api]


def create_app():
    return initialise_flask(BLUEPRINTS)


class Agent(threading.Thread):
    def __init__(self):
        super().__init__(name="qp-agent", daemon=True)
        self.host = get_environment_variable(constants.ENV_PARAMETER_HOST, constants.ENV_DEFAULT_HOST)
        self.port = get_int_env(constants.ENV_PARAMETER_PORT, constants.ENV_DEFAULT_PORT, 1, 65535)
        self.stop_event = threading.Event()
        self.pool = CustomThreadPool.shared()

    def run(self) -> None:
        threading.Thread(target=self._loop, name="qp-agent-loop", daemon=True).start()
        self.start_flask()

    def start_flask(self) -> None:
        serve(create_app(), self.host, self.port)

    def _loop(self) -> None:
        last = {"match": 0.0, "auto": time.monotonic(), "house": time.monotonic()}
        squared_off_on = None
        while not self.stop_event.is_set():
            mono = time.monotonic()
            try:
                st = market_calendar.session_status()
                if st["is_open"] and mono - last["match"] >= 5:
                    last["match"] = mono
                    self.pool.submit_single_flight("paper-match", paper_trading_service.match_pending_orders)
                now = now_ist()
                if st["is_open"] and (now.hour, now.minute) >= (15, 20) and squared_off_on != now.date():
                    squared_off_on = now.date()
                    self.pool.submit_single_flight("auto-square-off", paper_trading_service.auto_square_off)
                every = int(config_service.get("auto_full_refresh_min") or 0)
                if every > 0 and st["is_open"] and mono - last["auto"] >= every * 60:
                    last["auto"] = mono
                    refresh_service.start_refresh("auto-refresh")
                if mono - last["house"] >= 3600:
                    last["house"] = mono
                    self.pool.submit_single_flight("housekeeping", bootstrap_service.housekeeping)
            except Exception as exc:
                log.warning("agent loop tick failed: %s", exc)
            self.stop_event.wait(2.0)
