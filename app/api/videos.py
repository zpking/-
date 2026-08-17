from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawler.base import LinkTarget
from app.crawler.pipeline import _adapter as pipeline_adapter
from app.db import get_db
from app.models import Comment, CommentVector, CrawlSnapshot, CrawlTask, SyncLog, User, Video, VideoMetric
from app.schemas import ImportRequest, comment_dict, video_dict
from app.services import features, similarity
from app.worker import enqueue

router = APIRouter()
_PRIORITY = {"S": 400, "A": 300, "B": 200, "C": 100}


def _adapter():
    return pipeline_adapter()


def _task_priority(video):
    return _PRIORITY.get(video.priority_tier, 100) + int(video.heat_score or 0)


def _cascade_delete_video(db: Session, video: Video) -> None:
    task_ids = [t.id for t in db.query(CrawlTask.id).filter(CrawlTask.video_id == video.id).all()]
    comment_ids = [c.id for c in db.query(Comment.id).filter(Comment.video_id == video.id).all()]
    if comment_ids:
        db.query(CommentVector).filter(CommentVector.comment_id.in_(comment_ids)).delete(synchronize_session=False)
    db.query(Comment).filter(Comment.video_id == video.id).delete(synchronize_session=False)
    if task_ids:
        db.query(CrawlSnapshot).filter(CrawlSnapshot.task_id.in_(task_ids)).delete(synchronize_session=False)
        db.query(SyncLog).filter(SyncLog.task_id.in_(task_ids)).delete(synchronize_session=False)
    db.query(CrawlTask).filter(CrawlTask.video_id == video.id).delete(synchronize_session=False)
    db.query(VideoMetric).filter(VideoMetric.video_id == video.id).delete(synchronize_session=False)
    db.delete(video)


@router.delete("/cleanup")
def cleanup_zero_comment_videos(db: Session = Depends(get_db)):
    has_comments = select(Comment.video_id).where(Comment.status == "active")
    targets = db.query(Video).filter(
        Video.crawl_status == "done",
        ~Video.id.in_(has_comments),
    ).all()
    for v in targets:
        _cascade_delete_video(db, v)
    db.commit()
    return {"deleted": len(targets)}


@router.delete("/{video_id}")
def delete_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "视频不存在")
    _cascade_delete_video(db, video)
    db.commit()
    return {"deleted": 1}



@router.post("/import")
def import_videos(body: ImportRequest, db: Session = Depends(get_db)):
    adapter = _adapter()
    created = 0
    skipped = 0
    task_ids = []
    for raw in body.links:
        try:
            target: LinkTarget = adapter.parse_link(raw)
        except ValueError as exc:
            raise HTTPException(400, f"无法解析链接「{raw}」: {exc}") from exc
        video = db.query(Video).filter(Video.platform_video_id == target.value).first()
        if video is None:
            video = Video(platform_video_id=target.value, source_url=raw, crawl_status="pending")
            db.add(video)
            db.flush()
            created += 1
        active = db.query(CrawlTask).filter(
            CrawlTask.video_id == video.id,
            CrawlTask.status.in_(["queued", "running"]),
        ).first()
        if active:
            skipped += 1
            continue
        task = CrawlTask(video_id=video.id, target_type=target.type, target_value=target.value,
                         status="queued", priority=_task_priority(video))
        db.add(task)
        db.flush()
        task_ids.append(task.id)

    db.commit()
    for tid in task_ids:
        task = db.get(CrawlTask, tid)
        enqueue(tid, task.priority if task else 0)
    return {"created": created, "skipped": skipped, "task_ids": task_ids}


@router.get("")
def list_videos(
    status: str = None,
    category: str = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    q = db.query(Video)
    if status:
        q = q.filter(Video.crawl_status == status)
    if category:
        q = q.filter(Video.category == category)
    total = q.count()
    items = q.order_by(Video.heat_score.desc(), Video.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [video_dict(v) for v in items], "total": total, "page": page, "page_size": page_size}


@router.get("/{video_id}")
def get_video(video_id: int, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if v is None:
        raise HTTPException(404, "视频不存在")
    return video_dict(v)


@router.post("/{video_id}/collect")
def collect_video(video_id: int, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if v is None:
        raise HTTPException(404, "视频不存在")
    active = db.query(CrawlTask).filter(CrawlTask.video_id == v.id,
                                        CrawlTask.status.in_(["queued", "running"])).first()
    if active:
        return {"task_id": active.id, "reused": True}
    task = CrawlTask(video_id=v.id, target_type="video", target_value=v.platform_video_id,
                     status="queued", priority=_task_priority(v))
    v.crawl_status = "pending"
    db.add(task)
    db.commit()
    enqueue(task.id, task.priority)
    return {"task_id": task.id, "reused": False}


@router.get("/{video_id}/analysis")
def analyze_video(video_id: int, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if v is None:
        raise HTTPException(404, "视频不存在")

    top_comments = db.query(Comment).filter(
        Comment.video_id == video_id, Comment.parent_id.is_(None), Comment.status == "active"
    ).order_by(Comment.publish_time.desc()).all()
    texts = [c.content or "" for c in top_comments]
    clusters = []
    for group in similarity.cluster_texts(texts):
        idxs = group["indices"]
        group_texts = [texts[i] for i in idxs]
        clusters.append({"label": group["label"], "size": len(idxs),
                         "keywords": features._keywords(group_texts, top=5),
                         "sample": [{"id": top_comments[i].id, "content": texts[i]} for i in idxs[:5]]})

    active_users = db.query(User.id, User.nickname, User.platform_uid, Comment.content).join(
        Comment, Comment.user_id == User.id
    ).filter(Comment.video_id == video_id, Comment.status == "active").all()
    counter = Counter((uid, nick, puid) for uid, nick, puid, _content in active_users)
    top_users = [{"user_id": k[0], "nickname": k[1], "platform_uid": k[2], "count": c}
                 for k, c in counter.most_common(10)]
    all_count = db.query(Comment).filter(Comment.video_id == video_id, Comment.status == "active").count()
    ip_rows = db.query(Comment.ip_label).filter(
        Comment.video_id == video_id, Comment.status == "active",
        Comment.ip_label.isnot(None), Comment.ip_label != "",
    ).all()
    ip_dist = dict(Counter(r[0] for r in ip_rows).most_common(20))
    return {"video": video_dict(v), "comment_total": all_count,
            "top_keywords": features._keywords(texts, top=15),
            "sentiment_dist": dict(Counter(features._sentiment(t) for t in texts)),
            "faction_dist": features._faction_dist(texts),
            "ip_dist": ip_dist,
            "active_users": top_users, "clusters": clusters}