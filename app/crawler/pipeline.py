"""Resumable crawl pipeline with raw page snapshots and conservative throttling."""
import logging
import time
from datetime import datetime, timezone

from app.crawler.mock import MockAdapter
from app.db import SessionLocal
from app.models import (
    Comment,
    CrawlCoverage,
    CrawlSnapshot,
    CrawlTask,
    SyncLog,
    User,
    Video,
    VideoMetric,
)
from app.services import vectorstore
from app.services.scoring import refresh_video_heat
from config import ACTIVE_ADAPTER, MAX_COMMENTS_PER_VIDEO, MAX_VIDEOS_PER_DAY, REQUEST_MIN_INTERVAL_SEC

log = logging.getLogger("pipeline")
_last_request = {}


def _naive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _adapter():
    # 平台逻辑只允许通过适配器进入流水线。
    if ACTIVE_ADAPTER == "mock":
        return MockAdapter()
    if ACTIVE_ADAPTER == "douyin-mediacrawler":
        from app.crawler.douyin_mediacrawler import MediaCrawlerAdapter

        return MediaCrawlerAdapter()
    raise RuntimeError(f"未配置采集适配器: {ACTIVE_ADAPTER}")


def _throttle(adapter, target):
    key = f"{adapter.name}:{target}"
    previous = _last_request.get(key)
    if previous is not None:
        wait = REQUEST_MIN_INTERVAL_SEC - (time.monotonic() - previous)
        if wait > 0:
            time.sleep(wait)
    _last_request[key] = time.monotonic()


def _jsonable(obj):
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if hasattr(obj, "__dict__"):
        return _jsonable(obj.__dict__)
    return obj


def _upsert_user(db, data):
    if not data or not data.platform_uid:
        return None
    user = db.query(User).filter(User.platform_uid == data.platform_uid).first()
    if user is None:
        user = User(platform_uid=data.platform_uid, nickname=data.nickname)
        db.add(user)
    user.nickname = data.nickname or user.nickname
    user.avatar_url = data.avatar_url or user.avatar_url
    if data.profile_snapshot:
        user.profile_snapshot = data.profile_snapshot
    user.last_seen_at = _naive_now()
    db.flush()
    return user


def _upsert_video(db, data, author):
    video = db.query(Video).filter(Video.platform_video_id == data.platform_video_id).first()
    if video is None:
        video = Video(platform_video_id=data.platform_video_id)
        db.add(video)
    video.title = data.title or video.title
    video.description = data.description or video.description
    video.source_url = data.source_url or video.source_url
    video.category = data.category or video.category
    video.publish_time = data.publish_time or video.publish_time
    video.like_count = data.like_count
    video.comment_count = data.comment_count
    video.share_count = data.share_count
    video.collect_count = data.collect_count
    if author is not None:
        video.author_id = author.id
    video.last_synced_at = _naive_now()
    db.flush()
    return video


def _upsert_comment(db, data, video, user, parent):
    comment = db.query(Comment).filter(Comment.platform_comment_id == data.platform_comment_id).first()
    if comment is None:
        comment = Comment(platform_comment_id=data.platform_comment_id)
        db.add(comment)
    comment.video_id = video.id
    if user is not None:
        comment.user_id = user.id
    if parent is not None:
        comment.parent_id = parent.id
    comment.content = data.content or ""
    comment.publish_time = data.publish_time or comment.publish_time
    comment.like_count = data.like_count
    comment.ip_label = data.ip_label or comment.ip_label
    comment.status = "active"
    comment.last_synced_at = _naive_now()
    db.flush()
    vectorstore.upsert_vector(db, comment.id, comment.content)
    return comment


def _update_coverage(db):
    videos = db.query(Video).filter(Video.is_complete.is_(True)).count()
    comments = db.query(Comment).filter(Comment.status == "active").count()
    cov = db.query(CrawlCoverage).filter(CrawlCoverage.scope_key == "global").first()
    if cov is None:
        cov = CrawlCoverage(scope_key="global")
        db.add(cov)
    cov.video_count = videos
    cov.comment_count = comments
    cov.is_complete = db.query(Video).filter(Video.is_complete.is_(False)).count() == 0
    cov.last_synced_at = _naive_now()
    db.commit()


def _budget_exhausted(db, video_id):
    today = _naive_now().date()
    rows = db.query(VideoMetric.video_id, VideoMetric.recorded_at).all()
    used = {video_id for video_id, recorded_at in rows if recorded_at and recorded_at.date() == today}
    return len(used) >= MAX_VIDEOS_PER_DAY and video_id not in used


def _is_access_limit(exc):
    message = str(exc).lower()
    return any(token in message for token in ("304", "401", "403", "429", "captcha", "rate limit", "访问被拒绝"))


def _pause(task, video, db, message):
    task.status = "paused"
    task.error_message = message
    task.finished_at = _naive_now()
    if video is not None:
        video.crawl_status = "partial"
        video.is_complete = False
    db.commit()


def run_task(task_id: int):
    db = SessionLocal()
    task = None
    video = None
    try:
        task = db.get(CrawlTask, task_id)
        if task is None or task.status not in ("queued", "running"):
            return
        task.status = "running"
        task.started_at = _naive_now()
        db.commit()

        video = db.get(Video, task.video_id)
        if video is None:
            raise RuntimeError("任务关联的视频不存在")
        if _budget_exhausted(db, video.id):
            _pause(task, video, db, "已达到每日采集预算，等待下一周期")
            return

        adapter = _adapter()
        target = adapter.parse_link(task.target_value)
        _throttle(adapter, target.value)
        video_data = adapter.fetch_video(target)
        author = _upsert_user(db, video_data.author)
        if author is not None:
            author.is_author = True
        video = _upsert_video(db, video_data, author)
        video.crawl_status = "collecting"
        db.add(CrawlSnapshot(task_id=task.id, target_type="video", target_value=target.value,
                             source=adapter.name, raw_payload=_jsonable(video_data)))
        db.commit()

        state = task.cursor or {}
        cursor = state.get("comments_cursor")
        primary_count = int(state.get("primary_count") or 0)
        # 达到单次上限后暂停；恢复时从已保存游标继续下一页。
        if cursor is not None and primary_count >= MAX_COMMENTS_PER_VIDEO:
            primary_count = 0
        reply_count = 0
        while primary_count < MAX_COMMENTS_PER_VIDEO:
            if task.status == "paused":
                _pause(task, video, db, "任务已暂停")
                return
            _throttle(adapter, video_data.platform_video_id)
            page = adapter.fetch_comments(video_data.platform_video_id, cursor)
            db.add(CrawlSnapshot(task_id=task.id, target_type="comments", target_value=video_data.platform_video_id,
                                 source=adapter.name, raw_payload=_jsonable(page)))
            for cdata in page.items:
                cuser = _upsert_user(db, cdata.user)
                parent = (db.query(Comment).filter(Comment.platform_comment_id == cdata.parent_comment_id).first()
                          if cdata.parent_comment_id else None)
                _upsert_comment(db, cdata, video, cuser, parent)
                primary_count += 1
                if primary_count >= MAX_COMMENTS_PER_VIDEO:
                    break

                rcursor = None
                while reply_count < MAX_COMMENTS_PER_VIDEO:
                    _throttle(adapter, cdata.platform_comment_id)
                    rpage = adapter.fetch_replies(cdata.platform_comment_id, rcursor)
                    db.add(CrawlSnapshot(task_id=task.id, target_type="replies", target_value=cdata.platform_comment_id,
                                         source=adapter.name, raw_payload=_jsonable(rpage)))
                    for rdata in rpage.items:
                        ruser = _upsert_user(db, rdata.user)
                        rparent = (db.query(Comment).filter(Comment.platform_comment_id == rdata.parent_comment_id).first()
                                   if rdata.parent_comment_id else None)
                        _upsert_comment(db, rdata, video, ruser, rparent)
                        reply_count += 1
                        if reply_count >= MAX_COMMENTS_PER_VIDEO:
                            break
                    if not rpage.has_more or not rpage.next_cursor or reply_count >= MAX_COMMENTS_PER_VIDEO:
                        break
                    rcursor = rpage.next_cursor

            cursor = page.next_cursor if page.has_more else None
            task.cursor = {"comments_cursor": cursor, "primary_count": primary_count}
            db.commit()
            if primary_count >= MAX_COMMENTS_PER_VIDEO and page.has_more and page.next_cursor:
                task.status = "paused"
                task.error_message = "达到单视频采集上限，恢复任务可继续"
                task.finished_at = _naive_now()
                video.crawl_status = "partial"
                video.is_complete = False
                db.add(SyncLog(task_id=task.id, success_count=primary_count, fail_count=0, message="limit",
                               coverage_note="达到单视频采集上限，游标已保存"))
                db.commit()
                _update_coverage(db)
                return
            if not page.has_more or not page.next_cursor:
                break

        video.comment_count = db.query(Comment).filter(Comment.video_id == video.id, Comment.status == "active").count()
        video.crawl_status = "done" if cursor is None else "partial"
        video.is_complete = cursor is None
        video.last_synced_at = _naive_now()
        db.add(VideoMetric(video_id=video.id, like_count=video.like_count, comment_count=video.comment_count,
                           share_count=video.share_count, collect_count=video.collect_count, source=adapter.name))
        refresh_video_heat(db, video)
        task.status = "done" if cursor is None else "queued"
        task.finished_at = _naive_now() if cursor is None else None
        db.add(SyncLog(task_id=task.id, success_count=primary_count, fail_count=0, message="ok",
                       coverage_note=f"{primary_count} 条一级评论, {reply_count} 条回复"))
        db.commit()

        if video.is_complete and video.comment_count == 0:
            from app.api.videos import _cascade_delete_video
            video_id_log = task.video_id
            _cascade_delete_video(db, video)
            db.commit()
            log.info("task %s: 视频 %s 无评论，已自动删除", task_id, video_id_log)
            _update_coverage(db)
            return

        _update_coverage(db)
        log.info("task %s %s: %s comments, %s replies", task_id, task.status, primary_count, reply_count)
    except Exception as exc:  # noqa: BLE001
        log.exception("task %s failed", task_id)
        db.rollback()
        task = db.get(CrawlTask, task_id)
        video = db.get(Video, task.video_id) if task and task.video_id else None
        if task is not None:
            if _is_access_limit(exc):
                _pause(task, video, db, f"访问受限，已自动暂停：{exc}")
            else:
                task.status = "failed"
                task.retry_count = (task.retry_count or 0) + 1
                task.error_message = str(exc)
                if video is not None:
                    video.crawl_status = "partial"
                    video.is_complete = False
                task.finished_at = _naive_now()
                db.add(SyncLog(task_id=task.id, success_count=0, fail_count=1, message=str(exc)))
                db.commit()
    finally:
        db.close()