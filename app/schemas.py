"""Pydantic 请求模型 + 序列化辅助函数（对象 -> 可 JSON 的 dict）。"""
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class ImportRequest(BaseModel):
    links: list[str] = Field(min_length=1, max_length=500)

    @field_validator("links")
    @classmethod
    def normalize_links(cls, value):
        # 批量粘贴时去重，避免同一视频在一次导入中排队多次。
        result = []
        seen = set()
        for item in value:
            link = (item or "").strip()
            if link and link not in seen:
                result.append(link)
                seen.add(link)
        if not result:
            raise ValueError("至少提供一个非空链接")
        return result


def _iso(dt):
    return dt.isoformat() if isinstance(dt, datetime) else dt


def user_dict(u):
    if u is None:
        return None
    return {
        "id": u.id,
        "platform_uid": u.platform_uid,
        "nickname": u.nickname,
        "avatar_url": u.avatar_url,
        "is_author": u.is_author,
        "first_seen_at": _iso(u.first_seen_at),
        "last_seen_at": _iso(u.last_seen_at),
    }


def video_dict(v):
    if v is None:
        return None
    return {
        "id": v.id,
        "platform_video_id": v.platform_video_id,
        "title": v.title,
        "category": v.category,
        "source_url": v.source_url,
        "publish_time": _iso(v.publish_time),
        "like_count": v.like_count,
        "comment_count": v.comment_count,
        "share_count": v.share_count,
        "collect_count": v.collect_count,
        "heat_score": v.heat_score,
        "priority_tier": v.priority_tier,
        "crawl_status": v.crawl_status,
        "is_complete": v.is_complete,
        "last_synced_at": _iso(v.last_synced_at),
        "author": user_dict(v.author),
    }


def comment_dict(c):
    if c is None:
        return None
    return {
        "id": c.id,
        "platform_comment_id": c.platform_comment_id,
        "video_id": c.video_id,
        "content": c.content,
        "publish_time": _iso(c.publish_time),
        "like_count": c.like_count,
        "status": c.status,
        "parent_id": c.parent_id,
        "user": user_dict(c.user),
        "video": video_dict(c.video),
    }


def task_dict(t, video=None):
    if t is None:
        return None
    cursor = t.cursor or {}
    live_count = int(cursor.get("primary_count") or 0)
    return {
        "id": t.id,
        "video_id": t.video_id,
        "video_title": (video.title or video.platform_video_id) if video else t.target_value,
        "target_type": t.target_type,
        "target_value": t.target_value,
        "status": t.status,
        "priority": t.priority,
        "cursor": t.cursor,
        "live_count": live_count,
        "retry_count": t.retry_count,
        "error_message": t.error_message,
        "created_at": _iso(t.created_at),
        "started_at": _iso(t.started_at),
        "finished_at": _iso(t.finished_at),
    }
