from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import importer

router = APIRouter()


class ImportCommentsRequest(BaseModel):
    format: str = "json"  # json | csv
    data: str
    video_url: str = None  # 可选：行内缺少视频信息时的默认归属视频


@router.get("/template")
def csv_template():
    return {"csv_header": ",".join(importer.CSV_FIELDS),
            "example_row": "1234567890,示例视频标题,https://www.douyin.com/video/1234567890,这条评论讲得很实在,2026-08-16T10:00:00,清风用户,u_123,15,"}


@router.post("/comments")
def import_comments(body: ImportCommentsRequest, db: Session = Depends(get_db)):
    try:
        return importer.import_comments(db, body.format, body.data, default_video_url=body.video_url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
