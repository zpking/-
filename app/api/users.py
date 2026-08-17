from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Comment, CrawlCoverage, User, Video
from app.schemas import comment_dict, user_dict
from app.services import features

router = APIRouter()


@router.get("")
def search_users(q: str = None, page: int = 1, page_size: int = 20, db: Session = Depends(get_db)):
    query = db.query(User)
    if q:
        like = f"%{q.replace('%', '\\%').replace('_', '\\_')}%"
        query = query.filter(or_(User.nickname.like(like, escape="\\"), User.platform_uid.like(like, escape="\\")))
    total = query.count()
    items = query.order_by(User.last_seen_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [user_dict(u) for u in items], "total": total}


@router.get("/{user_id}")
def get_user(user_id: int, db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "用户不存在")

    comments = (
        db.query(Comment)
        .filter(Comment.user_id == user_id, Comment.status == "active")
        .order_by(Comment.publish_time.desc())
        .all()
    )
    videos = db.query(Video).join(Comment, Comment.video_id == Video.id).filter(Comment.user_id == user_id).distinct().all()
    cov = db.query(CrawlCoverage).filter(CrawlCoverage.scope_key == "global").first()

    return {
        "user": user_dict(u),
        "features": features.compute_user_features(db, user_id),
        "comment_count": len(comments),
        "appeared_videos": [
            {"id": v.id, "title": v.title, "platform_video_id": v.platform_video_id} for v in videos
        ],
        "timeline": [comment_dict(c) for c in comments],
        "coverage_note": (
            f"仅基于本地已收录的 {cov.video_count if cov else 0} 个视频，"
            f"发现该用户 {len(comments)} 条评论，不代表其完整评论历史"
        ),
    }
