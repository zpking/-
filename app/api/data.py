from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    Comment,
    CommentVector,
    CrawlCoverage,
    CrawlSnapshot,
    CrawlTask,
    SyncLog,
    User,
    UserFeature,
    Video,
    VideoMetric,
)
from app.services import export, search, stats, vectorstore

router = APIRouter()


@router.get("/stats")
def get_stats(db: Session = Depends(get_db)):
    return stats.coverage(db)


@router.get("/export/comments")
def export_comments(
    format: str = "json",
    q: str = None,
    user: str = None,
    video_id: int = None,
    date_from: str = None,
    date_to: str = None,
    db: Session = Depends(get_db),
):
    # 导出不设分页上限（自用场景），但限制排序稳定性
    items, _ = search.search_comments(
        db, q=q, user=user, video_id=video_id, date_from=date_from, date_to=date_to, page=1, page_size=100000
    )
    if format == "csv":
        return Response(
            content=export.to_csv(items),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="comments.csv"'},
        )
    return Response(
        content=export.to_json(items),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="comments.json"'},
    )


@router.post("/vectors/rebuild")
def rebuild_vectors(db: Session = Depends(get_db)):
    """重建全量评论向量索引（模型或维度变化后调用）。"""
    count = vectorstore.rebuild_all(db)
    return {"rebuilt": count}


@router.delete("/data")
def delete_all_data(db: Session = Depends(get_db)):
    """彻底删除本地已收录数据（向量、原始快照、任务、评论、视频、用户、画像）。"""
    for model in (CommentVector, Comment, CrawlSnapshot, VideoMetric, UserFeature, SyncLog, CrawlTask, Video, User, CrawlCoverage):
        db.query(model).delete()
    db.commit()
    return {"deleted": True}
