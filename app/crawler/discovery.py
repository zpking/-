"""热门视频发现与优先级调度。

候选来源：热榜 / 关键词 / 作者池。每轮按初始热度选取 top_n，
建立候选视频与采集任务并按优先级入队。真实候选来源接入后，
替换 mock 适配器的 discover_candidates 即可。
"""
import logging
import math
import threading
import time

from sqlalchemy.exc import IntegrityError

from app.crawler.pipeline import _adapter, _upsert_user, _upsert_video
from app.db import SessionLocal
from app.models import CrawlTask, Video, VideoMetric
from app.worker import enqueue
from config import DISCOVERY_AUTO, DISCOVERY_INTERVAL_MIN, DISCOVERY_TOP_N

log = logging.getLogger("discovery")

_SOURCE_BONUS = {"hot": 60, "keyword": 40, "author": 30}
_TIER_PRIORITY = {"S": 400, "A": 300, "B": 200, "C": 100}


def _initial_heat(video_data, source):
    interactions = video_data.comment_count * 3 + video_data.like_count + video_data.share_count * 5
    base = min(30.0, math.log10(max(1, interactions)) * 3)
    return round(min(99.0, base + _SOURCE_BONUS.get(source, 20)), 2)


def _tier(score):
    return "S" if score >= 75 else "A" if score >= 50 else "B" if score >= 25 else "C"


def discover(db, sources=None, keywords=None, authors=None, top_n=None):
    top_n = top_n or DISCOVERY_TOP_N
    adapter = _adapter()
    # 等待最多 15 秒让占用中的采集完成；立即拒绝对用户体验太差
    _deadline = time.monotonic() + 15
    while adapter.is_busy():
        if time.monotonic() >= _deadline:
            return {"discovered": 0, "queued": 0, "error": "采集任务正在占用浏览器，请稍后再试"}
        time.sleep(1)
    candidates = []
    seen = set()
    for src in (sources or ["hot"]):
        try:
            batch = adapter.discover_candidates(src, count=top_n * 2, keywords=keywords, authors=authors)
        except NotImplementedError:
            continue
        except Exception as e:  # noqa: BLE001
            return {"discovered": 0, "queued": 0, "error": f"发现失败：{e}"}
        for vd in batch:
            if vd.platform_video_id in seen:
                continue
            seen.add(vd.platform_video_id)
            candidates.append((src, vd))

    candidates.sort(key=lambda item: _initial_heat(item[1], item[0]), reverse=True)
    selected = candidates[:top_n]

    created = 0
    enqueue_list = []
    for src, vd in selected:
        existing = db.query(Video).filter(Video.platform_video_id == vd.platform_video_id).first()
        if existing is not None and existing.crawl_status == "done":
            continue
        author = _upsert_user(db, vd.author)
        if author is not None:
            author.is_author = True
        video = _upsert_video(db, vd, author)
        score = _initial_heat(vd, src)
        video.heat_score = score
        video.priority_tier = _tier(score)
        video.crawl_status = "pending"
        db.add(VideoMetric(video_id=video.id, like_count=vd.like_count, comment_count=vd.comment_count,
                           share_count=vd.share_count, collect_count=vd.collect_count, source=adapter.name))
        db.flush()
        created += 1
        active = db.query(CrawlTask).filter(CrawlTask.video_id == video.id,
                                            CrawlTask.status.in_(["queued", "running"])).first()
        if active:
            continue
        task = CrawlTask(video_id=video.id, target_type="video", target_value=vd.platform_video_id,
                         status="queued", priority=_TIER_PRIORITY[video.priority_tier] + int(score))
        db.add(task)
        db.flush()
        enqueue_list.append((task.id, task.priority))
    try:
        db.commit()
    except IntegrityError:
        # 并发发现或既有活动任务触发了唯一约束；回滚本次，避免重复入队。
        db.rollback()
        return {"discovered": 0, "queued": 0, "error": "存在重复的活动采集任务，已跳过"}
    for tid, prio in enqueue_list:
        enqueue(tid, prio)
    return {"discovered": created, "queued": len(enqueue_list)}


_started = False
_lock = threading.Lock()


def _loop(interval_min):
    while True:
        time.sleep(interval_min * 60)
        db = SessionLocal()
        try:
            discover(db, sources=["hot"], top_n=DISCOVERY_TOP_N)
        except Exception:  # noqa: BLE001
            log.exception("自动发现轮次失败")
        finally:
            db.close()


def start_scheduler():
    global _started
    if not DISCOVERY_AUTO:
        return
    with _lock:
        if _started:
            return
        _started = True
        threading.Thread(target=_loop, args=(DISCOVERY_INTERVAL_MIN,), daemon=True).start()
