"""抖音开放平台（open.douyin.com）采集适配器骨架。

说明：
- 真实自动化采集只应走官方开放能力。此处搭好接口结构与鉴权占位，
  需你在开放平台注册应用、拿到 client_key / client_secret 后配置。
- 注释中的接口路径仅作示意，具体路径与权限以官方最新文档为准，使用前务必核对。
- 不实现验证码绕过、设备指纹伪造、账号池、代理池等任何规避机制。
"""
import re

from .base import BaseAdapter, LinkTarget


class DouyinOpenAdapter(BaseAdapter):
    name = "douyin-open"

    def __init__(self, client_key=None, client_secret=None, access_token=None):
        self.client_key = client_key
        self.client_secret = client_secret
        self.access_token = access_token

    def _require_auth(self):
        if not self.access_token:
            raise RuntimeError(
                "未配置 access_token：请先在 open.douyin.com 注册应用，"
                "用 client_key/client_secret 换取 token（client_credential 或用户授权）"
            )

    def parse_link(self, url):
        m = re.search(r"video/(\d+)", url or "")
        if m:
            return LinkTarget(type="video", value=m.group(1))
        if re.fullmatch(r"\d+", (url or "").strip()):
            return LinkTarget(type="video", value=(url or "").strip())
        raise ValueError(f"无法解析为视频链接: {url}")

    def fetch_video(self, target):
        self._require_auth()
        # GET /video/data/  params: {access_token, item_ids:[target.value]}
        raise NotImplementedError("接入官方 /video/data/ 接口（需核对最新文档）")

    def fetch_comments(self, platform_video_id, cursor=None):
        self._require_auth()
        # GET /item/comment/list/  params: {access_token, item_id, cursor, count}
        raise NotImplementedError("接入官方 /item/comment/list/ 接口（需核对最新文档）")

    def fetch_replies(self, platform_comment_id, cursor=None):
        self._require_auth()
        # GET /item/comment/reply/list/  params: {access_token, comment_id, cursor, count}
        raise NotImplementedError("接入官方评论回复接口（需核对最新文档）")

    def discover_candidates(self, source, count=20, keywords=None, authors=None):
        # 开放平台不提供“全网热榜”通用接口；候选以关键词/授权账号视频列表为准。
        raise NotImplementedError("开放平台热榜能力有限，请以授权账号的视频列表作为候选来源")
