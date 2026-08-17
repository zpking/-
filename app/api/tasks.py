from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import CrawlTask, Video
from app.schemas import task_dict
from app.worker import enqueue

router = APIRouter()


@router.get("")
def list_tasks(status: str = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
               db: Session = Depends(get_db)):
    q = db.query(CrawlTask)
    if status:
        q = q.filter(CrawlTask.status == status)
    total = q.count()
    items = q.order_by(CrawlTask.priority.desc(), CrawlTask.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    video_map = {}
    if items:
        vids = {t.video_id for t in items if t.video_id}
        for v in db.query(Video).filter(Video.id.in_(vids)).all():
            video_map[v.id] = v
    return {"items": [task_dict(t, video_map.get(t.video_id)) for t in items], "total": total, "page": page, "page_size": page_size}


@router.post("/{task_id}/pause")
def pause_task(task_id: int, db: Session = Depends(get_db)):
    t = db.get(CrawlTask, task_id)
    if t is None:
        raise HTTPException(404, "任务不存在")
    if t.status in ("queued", "running"):
        t.status = "paused"
        t.error_message = "用户手动暂停"
        db.commit()
    return task_dict(t)


@router.post("/{task_id}/resume")
def resume_task(task_id: int, db: Session = Depends(get_db)):
    t = db.get(CrawlTask, task_id)
    if t is None:
        raise HTTPException(404, "任务不存在")
    if t.status in ("paused", "failed"):
        t.status = "queued"
        t.error_message = None
        db.commit()
        enqueue(t.id, t.priority)
    return task_dict(t)


@router.delete("/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db)):
    t = db.get(CrawlTask, task_id)
    if t is None:
        raise HTTPException(404, "任务不存在")
    if t.status == "running":
        raise HTTPException(409, "运行中的任务不能删除，请先暂停")
    db.delete(t)
    db.commit()
    return {"deleted": task_id}