"""GraphCast 자료 최신화. 페이지를 열 때 새 회분이 공개됐는지 보고, 필요하면 백그라운드로 받는다.

- 화면 응답은 네트워크를 기다리지 않는다(수신은 별도 스레드).
- 원천 확인은 CHECK_EVERY 초에 한 번만 한다.
- 같은 회분을 두 번 받지 않도록 상태(수신 중·준비됨)를 본다.
"""

import logging
import threading
import time
from datetime import timedelta

from django import db
from django.utils import timezone

from . import ingest, source
from .models import GraphcastRun

logger = logging.getLogger(__name__)

STALE = timedelta(minutes=45)  # '수신 중'이 이보다 오래되면 중단된 것으로 보고 다시 받는다
CHECK_EVERY = 900  # 원천 최신 회분 확인 간격(초)

_lock = threading.Lock()
_state = {"checked": None, "busy": False}


def ready_run():
    return GraphcastRun.objects.filter(status=GraphcastRun.Status.READY).order_by("-init_time").first()


def kick():
    """페이지를 열 때 호출한다. 확인 간격이 지났고 다른 수신이 없으면 백그라운드로 최신화한다."""
    now = time.monotonic()
    with _lock:
        if _state["busy"]:
            return False
        if _state["checked"] is not None and now - _state["checked"] < CHECK_EVERY:
            return False
        _state["busy"] = True
        _state["checked"] = now
    threading.Thread(target=_refresh, name="graphcast-refresh", daemon=True).start()
    return True


def _refresh():
    try:
        init = source.latest_available_init()
        if init is None:
            return
        run = GraphcastRun.objects.filter(init_time=init).first()
        if run and (
            run.status == GraphcastRun.Status.READY
            or (run.status == GraphcastRun.Status.RUNNING and timezone.now() - run.started_at < STALE)
        ):
            return
        ingest.fetch_run(init)
    except Exception:  # 백그라운드 스레드라 예외를 화면으로 올리지 않는다(상태는 '실패'로 남는다)
        logger.exception("GraphCast 자료 수신 실패")
    finally:
        with _lock:
            _state["busy"] = False
        db.connections.close_all()
