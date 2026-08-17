"""CSV / JSON 导出。CSV 加 UTF-8 BOM 以兼容 Excel。"""
import csv
import io
import json

from app.schemas import comment_dict


def _rows(items):
    for c in items:
        yield {
            "comment_id": c.platform_comment_id,
            "content": c.content or "",
            "publish_time": c.publish_time.isoformat() if c.publish_time else "",
            "like_count": c.like_count,
            "status": c.status,
            "parent_id": c.parent_id,
            "user_uid": c.user.platform_uid if c.user else "",
            "nickname": c.user.nickname if c.user else "",
            "video_id": c.video.platform_video_id if c.video else "",
            "video_title": c.video.title if c.video else "",
        }


def to_json(items):
    return json.dumps([comment_dict(c) for c in items], ensure_ascii=False, indent=2)


def to_csv(items):
    buf = io.StringIO()
    fieldnames = [
        "comment_id", "content", "publish_time", "like_count", "status", "parent_id",
        "user_uid", "nickname", "video_id", "video_title",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for row in _rows(items):
        writer.writerow(row)
    return "﻿" + buf.getvalue()
