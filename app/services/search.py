"""Composable comment search over the local archive."""
from datetime import datetime, time, timedelta

from sqlalchemy import or_

from app.models import Comment, User, Video


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_dt(value, end=False):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"无效日期: {value}") from exc
    # HTML date 输入是当天；结束日期应包含整天。
    if end and len(value) == 10:
        return datetime.combine(parsed.date() + timedelta(days=1), time.min)
    return parsed


def search_comments(db, q=None, user=None, video_id=None, date_from=None, date_to=None,
                    page=1, page_size=20, sort="time_desc"):
    page = max(1, int(page))
    page_size = min(200, max(1, int(page_size)))
    query = db.query(Comment).join(User, Comment.user_id == User.id).join(Video, Comment.video_id == Video.id)
    query = query.filter(Comment.status == "active")
    if q:
        like = f"%{_escape_like(q)}%"
        query = query.filter(Comment.content.like(like, escape="\\"))
    if user:
        like = f"%{_escape_like(user)}%"
        query = query.filter(or_(User.nickname.like(like, escape="\\"), User.platform_uid.like(like, escape="\\")))
    if video_id:
        query = query.filter(Comment.video_id == video_id)
    dt_from = _parse_dt(date_from)
    dt_to = _parse_dt(date_to, end=True)
    if dt_from:
        query = query.filter(Comment.publish_time >= dt_from)
    if dt_to:
        query = query.filter(Comment.publish_time < dt_to)
    if sort == "likes_desc":
        query = query.order_by(Comment.like_count.desc(), Comment.publish_time.desc(), Comment.id.desc())
    else:
        query = query.order_by(Comment.publish_time.desc(), Comment.id.desc())
    total = query.count()
    items = query.offset((page - 1) * page_size).limit(page_size).all()
    return items, total