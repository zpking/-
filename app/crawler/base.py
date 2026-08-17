"""采集适配器抽象接口。

把平台相关逻辑隔离在适配器之后，接口变化只影响适配器实现，
不影响采集流水线、存储与查询。真实抖音数据源后续在此接入，
仅允许使用官方开放能力 / 手动导入 / 正常访问的公开页面数据。
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class LinkTarget:
    type: str  # video | user | topic | keyword
    value: str  # 平台对象 ID 或规范化后的标识


@dataclass
class UserData:
    platform_uid: str
    nickname: str
    avatar_url: str = ""
    profile_snapshot: dict = field(default_factory=dict)


@dataclass
class VideoData:
    platform_video_id: str
    title: str
    description: str = ""
    source_url: str = ""
    category: str = ""
    publish_time: Optional[datetime] = None
    like_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    collect_count: int = 0
    author: Optional[UserData] = None


@dataclass
class CommentData:
    platform_comment_id: str
    content: str
    publish_time: Optional[datetime] = None
    like_count: int = 0
    user: Optional[UserData] = None
    parent_comment_id: Optional[str] = None
    ip_label: str = ""


@dataclass
class PageResult:
    items: list
    next_cursor: Optional[str] = None
    has_more: bool = False


class BaseAdapter(ABC):
    name: str = "base"

    @abstractmethod
    def parse_link(self, url: str) -> LinkTarget:
        """解析用户粘贴的链接/ID，得到稳定的平台对象标识。"""

    @abstractmethod
    def fetch_video(self, target: LinkTarget) -> VideoData:
        """获取视频元数据。"""

    @abstractmethod
    def fetch_comments(self, platform_video_id: str, cursor: Optional[str] = None) -> PageResult:
        """分页获取视频一级评论。cursor 为断点续传游标。"""

    @abstractmethod
    def fetch_replies(self, platform_comment_id: str, cursor: Optional[str] = None) -> PageResult:
        """分页获取某条评论的回复。"""

    def discover_candidates(self, source: str, count: int = 20, keywords=None, authors=None) -> list:
        """返回候选视频（热榜/关键词/作者池）。默认无来源，返回空列表。"""
        return []

    def is_busy(self) -> bool:
        """是否正在采集。用于发现前检测并发，避免底层资源（如浏览器 profile）锁冲突。"""
        return False
