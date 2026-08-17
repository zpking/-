"""内置 mock 适配器：生成确定性的中文样例数据，让整条链路可端到端跑通。

真实抖音适配器应替换此实现（保持 BaseAdapter 接口不变）。
"""
import hashlib
import random
import re
from datetime import datetime, timedelta, timezone

from .base import BaseAdapter, CommentData, LinkTarget, PageResult, UserData, VideoData

_TITLES = [
    "2026 旗舰手机横评：这代到底值不值？",
    "三千元价位段，这台笔记本凭什么卖爆？",
    "实测：这个扫地机器人真的能解放双手吗",
    "老车主说真话：这辆车两年后的真实体验",
    "全网都在吹的降噪耳机，我来泼点冷水",
    "价格战背后：这台车到底减配了什么",
    "从零搭建个人知识库，一个月后的复盘",
    "这可能是今年最被低估的一台相机",
]

_CATEGORIES = ["数码", "汽车", "家电", "影音", "软件", "生活"]

_COMMENT_POOL = [
    "这个价格还不如直接买上一代",
    "同价位上一代更划算，别交智商税",
    "这个定价真的没有竞争力",
    "我宁愿买老款，新款升级幅度太小",
    "不是不好，只是不值这个价",
    "哈哈哈哈太真实了",
    "支持博主，讲得很清楚，已三连",
    "已下单，等收货再来反馈",
    "这波操作可以，学到了",
    "up主翻车了属于是",
    "评论区比视频精彩多了",
    "就这？我还以为多厉害",
    "蹲一个后续，等降价再入",
    "说实话有点失望，期待了很久",
    "性价比很高，推荐入手",
    "价格劝退，告辞",
    "谁买谁后悔，我入手三天就退了",
    "颜值党表示可以冲",
    "理性讨论，这个参数确实一般",
    "up主下次能不能测一下入门款",
    "蹲个真实用户反馈，别全是水军",
    "这个评测角度不错，比那些充值的好",
    "电池续航是硬伤，重度使用扛不住",
    "做工对得起这个价，细节到位",
    "系统优化一般，偶尔卡顿",
    "预算有限的话，这个可以当备选",
    "看完直接劝退，还是等下一代吧",
    "首发价偏高，618 应该会降",
    "这颜值我爱了，下单不犹豫",
    "有没有已经用上的朋友说说发热？",
]

_USER_PREFIX = ["清风", "麦田", "山月", "孤舟", "南巷", "北岛", "拾光", "浮生", "青柠", "白露"]


def _seed(text: str) -> int:
    return int(hashlib.md5(text.encode("utf-8")).hexdigest(), 16)


def _naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MockAdapter(BaseAdapter):
    name = "mock"

    def parse_link(self, url: str) -> LinkTarget:
        url = (url or "").strip()
        m = re.search(r"video/(\d+)", url)
        if m:
            return LinkTarget(type="video", value=m.group(1))
        if re.fullmatch(r"\d+", url):
            return LinkTarget(type="video", value=url)
        # 非标准链接用稳定哈希生成一个伪 video id
        return LinkTarget(type="video", value=hashlib.md5(url.encode()).hexdigest()[:16])

    def _author(self, seed: int) -> UserData:
        rnd = random.Random(seed)
        name = rnd.choice(_USER_PREFIX) + rnd.choice(["科技", "测评", "数码", "生活"])
        return UserData(platform_uid=f"author_{seed % 10**9}", nickname=name)

    def fetch_video(self, target: LinkTarget) -> VideoData:
        seed = _seed(target.value)
        rnd = random.Random(seed)
        title = rnd.choice(_TITLES)
        n_comments = rnd.randint(30, 120)
        return VideoData(
            platform_video_id=target.value,
            title=title,
            description="示例视频描述（mock 数据源，用于演示采集链路）。",
            source_url=f"https://www.douyin.com/video/{target.value}",
            category=rnd.choice(_CATEGORIES),
            publish_time=_naive_now() - timedelta(days=rnd.randint(1, 300)),
            like_count=rnd.randint(1000, 500000),
            comment_count=n_comments,
            share_count=rnd.randint(50, 20000),
            collect_count=rnd.randint(100, 30000),
            author=self._author(seed),
        )

    def _comment_user(self, seed: int, idx: int) -> UserData:
        rnd = random.Random(seed + idx)
        nick = rnd.choice(_USER_PREFIX) + rnd.choice(["", "用户", "酱", "君"]) + str(rnd.randint(0, 999))
        return UserData(platform_uid=f"u_{seed % 10**9}_{idx}", nickname=nick)

    def _gen_comment(self, seed: int, idx: int) -> CommentData:
        rnd = random.Random(seed + idx)
        content = rnd.choice(_COMMENT_POOL)
        user = self._comment_user(seed, idx)
        return CommentData(
            platform_comment_id=f"c_{seed % 10**9}_{idx}",
            content=content,
            publish_time=_naive_now() - timedelta(minutes=rnd.randint(1, 60 * 24 * 7)),
            like_count=rnd.randint(0, 5000),
            user=user,
        )

    def fetch_comments(self, platform_video_id: str, cursor: str = None) -> PageResult:
        seed = _seed(platform_video_id)
        rnd = random.Random(seed)
        total = rnd.randint(30, 120)
        offset = int(cursor) if cursor else 0
        page_size = 20
        items = [self._gen_comment(seed, i) for i in range(offset, min(offset + page_size, total))]
        next_offset = offset + page_size
        return PageResult(
            items=items,
            next_cursor=str(next_offset) if next_offset < total else None,
            has_more=next_offset < total,
        )

    def fetch_replies(self, platform_comment_id: str, cursor: str = None) -> PageResult:
        seed = _seed(platform_comment_id)
        rnd = random.Random(seed)
        total = rnd.randint(0, 3)
        offset = int(cursor) if cursor else 0
        items = []
        for i in range(offset, total):
            base = self._gen_comment(seed, 1000 + i)
            base.platform_comment_id = f"r_{platform_comment_id}_{i}"
            base.parent_comment_id = platform_comment_id
            items.append(base)
        return PageResult(items=items, next_cursor=None, has_more=False)

    def discover_candidates(self, source, count=20, keywords=None, authors=None):
        """生成确定性候选视频，模拟热榜/关键词/作者池来源。"""
        out = []
        for i in range(count):
            seed = _seed(f"{source}:{i}")
            rnd = random.Random(seed)
            vid = str(_seed(f"{source}:{i}") % 10**12)
            out.append(
                VideoData(
                    platform_video_id=vid,
                    title=rnd.choice(_TITLES),
                    description="发现候选（mock 数据源）",
                    source_url=f"https://www.douyin.com/video/{vid}",
                    category=rnd.choice(_CATEGORIES),
                    publish_time=_naive_now() - timedelta(days=rnd.randint(1, 60)),
                    like_count=rnd.randint(1000, 800000),
                    comment_count=rnd.randint(50, 5000),
                    share_count=rnd.randint(100, 50000),
                    collect_count=rnd.randint(100, 50000),
                    author=self._author(seed),
                )
            )
        return out
