"""手动导入评论：最稳定、合规的真实数据源（官方开放能力之外的首选）。

支持 JSON（评论对象数组）与 CSV（带表头）。复用 pipeline 的幂等 upsert，
并自动写入向量索引（_upsert_comment 内部已持久化向量）。
"""
import csv
import hashlib
import io
import json
from datetime import datetime

from app.crawler.base import CommentData, UserData, VideoData
from app.crawler.mock import MockAdapter
from app.crawler.pipeline import _update_coverage, _upsert_comment, _upsert_user, _upsert_video
from app.models import Comment, Video

_ADAPTER = MockAdapter()

CSV_FIELDS = [
    "platform_video_id", "video_title", "video_url", "content",
    "publish_time", "nickname", "platform_uid", "like_count", "parent_comment_id",
]


def _parse_time(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    s = str(value).strip()
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def parse_payload(fmt, data):
    if fmt == "json":
        obj = json.loads(data)
        if isinstance(obj, dict):
            obj = obj.get("comments") or obj.get("items") or []
        if not isinstance(obj, list):
            raise ValueError("JSON 需为评论对象数组，或含 comments 字段的对象")
        return obj
    if fmt == "csv":
        reader = csv.DictReader(io.StringIO((data or "").lstrip("﻿")))
        return [row for row in reader]
    raise ValueError(f"不支持的格式: {fmt}")


def _comment_id(row, video_id):
    cid = (row.get("platform_comment_id") or row.get("comment_id") or "").strip()
    if cid:
        return cid
    h = hashlib.md5(f"{video_id}|{row.get('content', '')}|{row.get('nickname', '')}".encode()).hexdigest()[:16]
    return f"manual_{h}"


def _resolve_video(db, row, default_video_url):
    vid = (row.get("platform_video_id") or row.get("video_id") or "").strip()
    url = (row.get("video_url") or row.get("source_url") or "").strip() or default_video_url
    title = (row.get("video_title") or row.get("title") or "").strip()

    key = vid or url or title
    if not key:
        return None
    target = _ADAPTER.parse_link(key)
    platform_id = target.value

    video = db.query(Video).filter(Video.platform_video_id == platform_id).first()
    if video is None:
        vd = VideoData(platform_video_id=platform_id, title=title or url or platform_id, source_url=url or "")
        video = _upsert_video(db, vd, None)
        video.crawl_status = "done"
        video.is_complete = True
    elif title and not video.title:
        video.title = title
    return video


def import_comments(db, fmt, data, default_video_url=None):
    rows = parse_payload(fmt, data)
    id_map = {}
    pending = []  # (comment.id, parent_platform_id)
    created = 0
    errors = []

    for i, row in enumerate(rows):
        content = (row.get("content") or "").strip()
        if not content:
            continue
        try:
            video = _resolve_video(db, row, default_video_url)
            if video is None:
                errors.append(f"第 {i + 1} 行：缺少视频标识（platform_video_id / video_url / video_title）")
                continue
            uid = (row.get("platform_uid") or "").strip()
            nick = (row.get("nickname") or "").strip()
            user = None
            if uid or nick:
                user = _upsert_user(db, UserData(
                    platform_uid=uid or f"manual_uid_{i}",
                    nickname=nick or uid or f"匿名{i}",
                ))
            cid = _comment_id(row, video.platform_video_id)
            parent_pid = (row.get("parent_comment_id") or "").strip() or None
            cdata = CommentData(
                platform_comment_id=cid,
                content=content,
                publish_time=_parse_time(row.get("publish_time")),
                like_count=int(row.get("like_count") or 0),
                user=user,
                parent_comment_id=parent_pid,
            )
            comment = _upsert_comment(db, cdata, video, user, None)
            id_map[cid] = comment.id
            if parent_pid:
                pending.append((comment.id, parent_pid))
            created += 1
        except (ValueError, TypeError) as exc:
            errors.append(f"第 {i + 1} 行：{exc}")
    db.commit()

    linked = 0
    for comment_id, parent_pid in pending:
        parent_id = id_map.get(parent_pid)
        if parent_id is None:
            parent_id = db.query(Comment.id).filter(Comment.platform_comment_id == parent_pid).scalar()
        if parent_id:
            db.query(Comment).filter(Comment.id == comment_id).update({"parent_id": parent_id})
            linked += 1
    db.commit()
    _update_coverage(db)

    return {"created": created, "linked_parents": linked, "errors": errors}
