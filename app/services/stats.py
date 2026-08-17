"""Collection coverage and scheduling summary."""
from sqlalchemy import func

from app.models import Comment, CrawlCoverage, CrawlTask, User, Video


def coverage(db):
    videos = db.query(Video).count()
    complete_videos = db.query(Video).filter(Video.is_complete.is_(True)).count()
    comments = db.query(Comment).filter(Comment.status == "active").count()
    users = db.query(User).count()
    pending = db.query(CrawlTask).filter(CrawlTask.status.in_(["queued", "running"])).count()
    cov = db.query(CrawlCoverage).filter(CrawlCoverage.scope_key == "global").first()
    tiers = dict(db.query(Video.priority_tier, func.count(Video.id)).group_by(Video.priority_tier).all())
    return {"videos": videos, "complete_videos": complete_videos, "comments": comments, "users": users,
            "pending_tasks": pending, "tiers": tiers,
            "last_synced_at": cov.last_synced_at.isoformat() if cov and cov.last_synced_at else None,
            "coverage_note": f"本地已收录 {complete_videos} 个已完成视频、{comments} 条评论；不代表平台完整历史"}