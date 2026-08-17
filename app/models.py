from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    text,
)
from sqlalchemy.orm import relationship

from app.db import Base


def now():
    """统一使用无时区的 UTC，避免 SQLite 中 naive/aware 混用。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    platform_uid = Column(String(128), unique=True, index=True, nullable=False)
    nickname = Column(String(255), index=True)
    avatar_url = Column(Text)
    profile_snapshot = Column(JSON)
    is_author = Column(Boolean, default=False)
    first_seen_at = Column(DateTime, default=now)
    last_seen_at = Column(DateTime, default=now)

    videos = relationship("Video", back_populates="author")
    comments = relationship("Comment", back_populates="user")


class Video(Base):
    __tablename__ = "videos"

    id = Column(Integer, primary_key=True)
    platform_video_id = Column(String(128), unique=True, index=True, nullable=False)
    author_id = Column(Integer, ForeignKey("users.id"))
    title = Column(Text)
    description = Column(Text)
    source_url = Column(Text)
    category = Column(String(128), index=True)
    publish_time = Column(DateTime)
    like_count = Column(Integer, default=0)
    comment_count = Column(Integer, default=0)
    share_count = Column(Integer, default=0)
    collect_count = Column(Integer, default=0)
    heat_score = Column(Float, default=0.0)
    priority_tier = Column(String(8), default="B")
    crawl_status = Column(String(32), default="pending", index=True)
    is_complete = Column(Boolean, default=False)
    first_seen_at = Column(DateTime, default=now)
    last_synced_at = Column(DateTime)

    author = relationship("User", back_populates="videos")
    comments = relationship("Comment", back_populates="video")


class Comment(Base):
    __tablename__ = "comments"

    id = Column(Integer, primary_key=True)
    platform_comment_id = Column(String(128), unique=True, index=True, nullable=False)
    video_id = Column(Integer, ForeignKey("videos.id"), index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    parent_id = Column(Integer, ForeignKey("comments.id"), index=True)
    content = Column(Text)
    publish_time = Column(DateTime, index=True)
    like_count = Column(Integer, default=0)
    status = Column(String(32), default="active")
    ip_label = Column(String(64))
    first_seen_at = Column(DateTime, default=now)
    last_synced_at = Column(DateTime, default=now)

    video = relationship("Video", back_populates="comments")
    user = relationship("User", back_populates="comments")
    parent = relationship("Comment", remote_side=[id], backref="replies")


class CrawlTask(Base):
    __tablename__ = "crawl_tasks"
    # 同一视频只允许一个处于排队/运行中的采集任务，从数据库层防止并发重复入队。
    __table_args__ = (
        Index("uq_crawl_task_active_video", "video_id", unique=True,
              sqlite_where=text("status IN ('queued', 'running')"),
              postgresql_where=text("status IN ('queued', 'running')")),
    )

    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("videos.id"), index=True)
    target_type = Column(String(32))
    target_value = Column(Text)
    status = Column(String(32), default="queued", index=True)
    priority = Column(Integer, default=0)
    cursor = Column(JSON)
    retry_count = Column(Integer, default=0)
    error_message = Column(Text)
    created_at = Column(DateTime, default=now)
    started_at = Column(DateTime)
    finished_at = Column(DateTime)


class CrawlSnapshot(Base):
    __tablename__ = "crawl_snapshots"

    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("crawl_tasks.id"))
    target_type = Column(String(32))
    target_value = Column(Text)
    source = Column(String(32))
    raw_payload = Column(JSON)
    collected_at = Column(DateTime, default=now)


class VideoMetric(Base):
    __tablename__ = "video_metrics"

    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("videos.id"), index=True)
    like_count = Column(Integer, default=0)
    comment_count = Column(Integer, default=0)
    share_count = Column(Integer, default=0)
    collect_count = Column(Integer, default=0)
    recorded_at = Column(DateTime, default=now, index=True)
    source = Column(String(32))


class UserFeature(Base):
    __tablename__ = "user_features"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    sample_count = Column(Integer, default=0)
    top_keywords = Column(JSON)
    top_topics = Column(JSON)
    active_hours = Column(JSON)
    sentiment_dist = Column(JSON)
    avg_length = Column(Float, default=0.0)
    computed_at = Column(DateTime, default=now)


class CrawlCoverage(Base):
    __tablename__ = "crawl_coverage"

    id = Column(Integer, primary_key=True)
    scope_key = Column(String(64), unique=True)
    video_count = Column(Integer, default=0)
    comment_count = Column(Integer, default=0)
    is_complete = Column(Boolean, default=False)
    last_synced_at = Column(DateTime)


class SyncLog(Base):
    __tablename__ = "sync_logs"

    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("crawl_tasks.id"))
    success_count = Column(Integer, default=0)
    fail_count = Column(Integer, default=0)
    message = Column(Text)
    coverage_note = Column(Text)
    created_at = Column(DateTime, default=now)


class CommentVector(Base):
    __tablename__ = "comment_vectors"

    id = Column(Integer, primary_key=True)
    comment_id = Column(Integer, ForeignKey("comments.id"), unique=True, index=True)
    vector = Column(JSON)  # list[float]；切 PostgreSQL 后换 pgvector 的 Vector 类型
    dim = Column(Integer, default=0)
    model_version = Column(String(32), default="hash-256-v1")
    created_at = Column(DateTime, default=now)
