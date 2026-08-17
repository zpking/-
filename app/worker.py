"""Priority-aware background crawl queue.

Task cursors live in the database; stale queued/running tasks are recovered on
startup. A monotonic sequence keeps equal-priority tasks FIFO.
"""
import itertools
import logging
import queue
import threading
import time

from app.crawler.pipeline import run_task
from app.db import SessionLocal
from app.models import CrawlTask
from config import GLOBAL_CONCURRENCY

MAX_AUTO_RETRIES = 3
_RETRY_INTERVAL_SEC = 5 * 60

log = logging.getLogger("worker")
_queue: queue.PriorityQueue = queue.PriorityQueue()
_sequence = itertools.count()
_started = False
_start_lock = threading.Lock()


def enqueue(task_id: int, priority: int = 0):
    _queue.put((-int(priority or 0), next(_sequence), task_id))


def _worker():
    while True:
        _priority, _seq, task_id = _queue.get()
        try:
            run_task(task_id)
        except Exception:  # noqa: BLE001
            log.exception("worker error on task %s", task_id)
        finally:
            _queue.task_done()


def _requeue_stale():
    db = SessionLocal()
    try:
        stale = db.query(CrawlTask).filter(CrawlTask.status.in_(["queued", "running"])).all()
        for task in stale:
            task.status = "queued"
        db.commit()
        for task in stale:
            enqueue(task.id, task.priority)
    finally:
        db.close()


def _retry_paused():
    """每 5 分钟将 retry_count < MAX_AUTO_RETRIES 的 paused 任务重新入队。"""
    while True:
        time.sleep(_RETRY_INTERVAL_SEC)
        db = SessionLocal()
        try:
            tasks = (
                db.query(CrawlTask)
                .filter(CrawlTask.status == "paused", CrawlTask.retry_count < MAX_AUTO_RETRIES)
                .all()
            )
            for task in tasks:
                task.status = "queued"
                task.retry_count = (task.retry_count or 0) + 1
            db.commit()
            for task in tasks:
                enqueue(task.id, task.priority)
                log.info("auto-retry paused task %s (retry #%s)", task.id, task.retry_count)
        except Exception:  # noqa: BLE001
            log.exception("retry_paused error")
        finally:
            db.close()


def start_worker():
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
        for _ in range(max(1, GLOBAL_CONCURRENCY)):
            threading.Thread(target=_worker, daemon=True).start()
        _requeue_stale()
        threading.Thread(target=_retry_paused, daemon=True).start()