from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Comment, CrawlCoverage
from app.schemas import comment_dict
from app.services import search, vectorstore

router = APIRouter()


@router.get("")
def list_comments(q: str = None, user: str = None, video_id: int = None,
                   date_from: str = None, date_to: str = None, page: int = Query(1, ge=1),
                   page_size: int = Query(20, ge=1, le=200), sort: str = "time_desc",
                   db: Session = Depends(get_db)):
    try:
        items, total = search.search_comments(db, q=q, user=user, video_id=video_id,
                                               date_from=date_from, date_to=date_to,
                                               page=page, page_size=page_size, sort=sort)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    cov = db.query(CrawlCoverage).filter(CrawlCoverage.scope_key == "global").first()
    count = cov.comment_count if cov else 0
    return {"items": [comment_dict(c) for c in items], "total": total, "page": page,
            "page_size": page_size, "has_more": page * page_size < total,
            "coverage_note": f"仅基于本地已收录的 {count} 条评论，不代表完整历史"}


@router.get("/{comment_id}/similar")
def similar_comments(comment_id: int, top_n: int = Query(10, ge=1, le=50), db: Session = Depends(get_db)):
    target = db.get(Comment, comment_id)
    if target is None or target.status != "active":
        raise HTTPException(404, "评论不存在")
    siblings = db.query(Comment).filter(Comment.video_id == target.video_id, Comment.id != comment_id,
                                        Comment.parent_id.is_(None), Comment.status == "active").all()
    vectorstore.ensure_vectors(db, [target] + siblings)
    results = vectorstore.similar_by_vectors(db, target.content, [s.id for s in siblings], top_n=top_n)
    by_id = {s.id: s for s in siblings}
    return {"target": comment_dict(target),
            "similar": [{"comment": comment_dict(by_id[cid]), "similarity": round(score, 4)}
                        for cid, score in results]}