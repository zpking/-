# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# 声明：本代码仅供学习和研究目的使用。使用者应遵守以下原则：
# 1. 不得用于任何商业用途。
# 2. 使用时应遵守目标平台的使用条款和robots.txt规则。
# 3. 不得进行大规模爬取或对平台造成运营干扰。
# 4. 应合理控制请求频率，避免给目标平台带来不必要的负担。
# 5. 不得用于任何非法或不当的用途。

"""抖音统一采集入口。

供 douyin-comment-archive 通过 subprocess 调用，按参数区分三种模式：
- 单视频（--target）：视频元数据 + 全部评论（含二级）
- 批量候选（--keywords / --authors / --hot）：一批视频元数据（不含评论）

用法：
    uv run scripts/fetch.py --target <视频URL或aweme_id> --output x.json
    uv run scripts/fetch.py --keywords 经济,楼市 --count 20 --output x.json
    uv run scripts/fetch.py --authors <sec_uid或主页链接> --count 20 --output x.json
    uv run scripts/fetch.py --hot --count 20 --output x.json
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

# 让 `import config` / `from media_platform...` 等绝对导入可用
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import config  # noqa: E402
from media_platform.douyin.core import DouYinCrawler  # noqa: E402
from media_platform.douyin.field import SearchSortType  # noqa: E402
from media_platform.douyin.help import (  # noqa: E402
    parse_creator_info_from_url,
    parse_video_info_from_url,
)
from media_platform.douyin.login import DouYinLogin  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402
from tools import utils  # noqa: E402

# 抖音没有公开的热榜接口，爆火视频用「综合流量大词 + 最多点赞排序」近似：
# 覆盖泛流量领域，每个词取第一页结果，按点赞量全局降序，取点赞最高的 top-N。
HOT_KEYWORDS = ["热点", "新闻", "搞笑", "美食", "情感", "知识", "社会", "娱乐", "科技", "财经"]


# ---------- 字段归一化 ----------

def _normalize_video(aweme_detail: dict) -> dict:
    author = aweme_detail.get("author") or {}
    statistics = aweme_detail.get("statistics") or {}
    aweme_id = aweme_detail.get("aweme_id")
    return {
        "aweme_id": aweme_id,
        "title": aweme_detail.get("desc", ""),
        "desc": aweme_detail.get("desc", ""),
        "aweme_url": f"https://www.douyin.com/video/{aweme_id}",
        "nickname": author.get("nickname", ""),
        "sec_uid": author.get("sec_uid", ""),
        "user_id": author.get("uid", ""),
        "liked_count": statistics.get("digg_count", 0),
        "comment_count": statistics.get("comment_count", 0),
        "share_count": statistics.get("share_count", 0),
        "create_time": aweme_detail.get("create_time"),
    }


def _normalize_comment(comment_item: dict) -> dict:
    user = comment_item.get("user") or {}
    return {
        "comment_id": comment_item.get("cid"),
        "content": comment_item.get("text", ""),
        "nickname": user.get("nickname", ""),
        "user_id": user.get("uid", ""),
        "sec_uid": user.get("sec_uid", ""),
        "like_count": comment_item.get("digg_count") or 0,
        "parent_comment_id": comment_item.get("reply_id", "0"),
        "create_time": comment_item.get("create_time"),
        "ip_label": comment_item.get("ip_label", ""),
    }


def _extract_aweme(post_item: dict):
    if post_item.get("aweme_info"):
        return post_item["aweme_info"]
    mix_items = (post_item.get("aweme_mix_info") or {}).get("mix_items") or []
    return mix_items[0] if mix_items else None


# ---------- 浏览器装配 ----------

async def _setup_browser(crawler: DouYinCrawler, playwright):
    chromium = playwright.chromium
    crawler.browser_context = await crawler.launch_browser(
        chromium, None, user_agent=None, headless=config.HEADLESS
    )
    await crawler.browser_context.add_init_script(path="libs/stealth.min.js")
    crawler.context_page = await crawler.browser_context.new_page()
    await crawler.context_page.goto(crawler.index_url)

    crawler.dy_client = await crawler.create_douyin_client(None)
    if not await crawler.dy_client.pong(browser_context=crawler.browser_context):
        login_obj = DouYinLogin(
            login_type=config.LOGIN_TYPE,
            login_phone="",
            browser_context=crawler.browser_context,
            context_page=crawler.context_page,
            cookie_str=config.COOKIES,
        )
        await login_obj.begin()
        await crawler.dy_client.update_cookies(browser_context=crawler.browser_context)
    return crawler.dy_client


# ---------- 单视频采集 ----------

async def _fetch_single(client, target: str) -> dict:
    video_info = parse_video_info_from_url(target)
    if video_info.url_type == "short":
        resolved_url = await client.resolve_short_url(target)
        if not resolved_url:
            raise RuntimeError(f"短链接解析失败: {target}")
        video_info = parse_video_info_from_url(resolved_url)
    aweme_id = video_info.aweme_id

    aweme_detail = await client.get_video_by_id(aweme_id)
    if not aweme_detail:
        raise RuntimeError(f"未获取到视频详情: {aweme_id}")

    comments = []
    try:
        comments = await client.get_aweme_all_comments(
            aweme_id=aweme_id,
            crawl_interval=config.CRAWLER_MAX_SLEEP_SEC,
            is_fetch_sub_comments=config.ENABLE_GET_SUB_COMMENTS,
            callback=None,
            max_count=config.CRAWLER_MAX_COMMENTS_COUNT_SINGLENOTES,
        )
    except Exception as e:  # noqa: BLE001
        utils.logger.error(f"[fetch] 评论采集失败: {e}")

    return {
        "video": _normalize_video(aweme_detail),
        "comments": [_normalize_comment(c) for c in comments if isinstance(c, dict)],
    }


# ---------- 批量候选采集 ----------

async def _search_keywords(client, keywords, count):
    out, seen = [], set()
    for kw in keywords:
        offset = 0
        while len(out) < count and offset <= 200:
            try:
                res = await client.search_info_by_keyword(keyword=kw, offset=offset)
            except Exception as e:  # noqa: BLE001
                utils.logger.error(f"[fetch] 关键词搜索失败 {kw}: {e}")
                break
            data = res.get("data")
            if not data:
                break
            for item in data:
                aweme = _extract_aweme(item)
                if not aweme:
                    continue
                aid = str(aweme.get("aweme_id") or "")
                if not aid or aid in seen:
                    continue
                seen.add(aid)
                out.append(_normalize_video(aweme))
                if len(out) >= count:
                    break
            if len(out) >= count:
                break
            offset += 15
    return out[:count]


async def _search_hot(client, count):
    out, seen = [], set()
    for kw in HOT_KEYWORDS:
        try:
            res = await client.search_info_by_keyword(
                keyword=kw, offset=0, sort_type=SearchSortType.MOST_LIKE
            )
        except Exception as e:  # noqa: BLE001
            utils.logger.error(f"[fetch] 热榜搜索失败 {kw}: {e}")
            continue
        for item in (res.get("data") or []):
            aweme = _extract_aweme(item)
            if not aweme:
                continue
            aid = str(aweme.get("aweme_id") or "")
            if not aid or aid in seen:
                continue
            seen.add(aid)
            out.append(_normalize_video(aweme))
    out.sort(key=lambda v: int(v.get("liked_count") or 0), reverse=True)
    return out[:count]


async def _fetch_authors(client, authors, count):
    out, seen = [], set()
    for author in authors:
        try:
            info = parse_creator_info_from_url(author)
            sec_uid = info.sec_user_id
        except Exception as e:  # noqa: BLE001
            utils.logger.error(f"[fetch] 作者解析失败 {author}: {e}")
            continue
        if not sec_uid:
            continue
        max_cursor = ""
        while len(out) < count:
            try:
                res = await client.get_user_aweme_posts(sec_uid, max_cursor)
            except Exception as e:  # noqa: BLE001
                utils.logger.error(f"[fetch] 作者视频拉取失败 {sec_uid}: {e}")
                break
            aweme_list = res.get("aweme_list") or []
            if not aweme_list:
                break
            for aweme in aweme_list:
                aid = str(aweme.get("aweme_id") or "")
                if aid and aid not in seen:
                    seen.add(aid)
                    out.append(_normalize_video(aweme))
                    if len(out) >= count:
                        break
            if len(out) >= count:
                break
            if not res.get("has_more"):
                break
            max_cursor = res.get("max_cursor") or ""
            if not max_cursor:
                break
    return out[:count]


async def _fetch_candidates(client, keywords, authors, count, hot):
    videos, seen = [], set()
    if hot:
        for v in await _search_hot(client, count):
            if v["aweme_id"] not in seen:
                seen.add(v["aweme_id"])
                videos.append(v)
    if keywords:
        for v in await _search_keywords(client, keywords, count):
            if v["aweme_id"] not in seen:
                seen.add(v["aweme_id"])
                videos.append(v)
    if authors:
        for v in await _fetch_authors(client, authors, count):
            if v["aweme_id"] not in seen:
                seen.add(v["aweme_id"])
                videos.append(v)
    return {"videos": videos[:count]}


# ---------- 统一入口 ----------

def _write_response(obj: dict) -> None:
    """向 stdout 写一行 JSON（daemon 模式专用）。"""
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


async def run(target, keywords, authors, count, hot):
    crawler = DouYinCrawler()
    try:
        async with async_playwright() as playwright:
            client = await _setup_browser(crawler, playwright)
            if target:
                return await _fetch_single(client, target)
            return await _fetch_candidates(client, keywords, authors, count, hot)
    finally:
        try:
            await crawler.close()
        except Exception:  # noqa: BLE001
            pass


async def _run_daemon(headless: bool) -> None:
    """常驻 daemon：初始化一次浏览器，循环从 stdin 读任务，结果写 stdout。"""
    config.PLATFORM = "dy"
    config.ENABLE_GET_MEIDAS = False
    config.ENABLE_CDP_MODE = False
    config.MAX_CONCURRENCY_NUM = 1
    config.HEADLESS = headless
    config.CRAWLER_TYPE = "search"
    config.ENABLE_GET_COMMENTS = False
    config.ENABLE_GET_SUB_COMMENTS = False

    crawler = DouYinCrawler()
    loop = asyncio.get_event_loop()
    async with async_playwright() as playwright:
        client = await _setup_browser(crawler, playwright)
        _write_response({"ready": True})

        while True:
            raw = await loop.run_in_executor(None, sys.stdin.readline)
            if not raw:  # stdin 关闭（父进程退出）→ 自行退出
                break
            raw = raw.strip()
            if not raw:
                continue
            try:
                task = json.loads(raw)
            except json.JSONDecodeError as exc:
                _write_response({"id": "", "ok": False, "error": f"bad json: {exc}"})
                continue

            task_id = task.get("id", "")
            try:
                t = task.get("type", "single")
                if t == "single":
                    config.CRAWLER_TYPE = "detail"
                    config.ENABLE_GET_COMMENTS = True
                    config.ENABLE_GET_SUB_COMMENTS = True
                    data = await _fetch_single(client, task["target"])
                else:
                    config.CRAWLER_TYPE = "search"
                    config.ENABLE_GET_COMMENTS = False
                    config.ENABLE_GET_SUB_COMMENTS = False
                    data = await _fetch_candidates(
                        client,
                        task.get("keywords") or [],
                        task.get("authors") or [],
                        task.get("count", 20),
                        task.get("hot", False),
                    )
                _write_response({"id": task_id, "ok": True, "data": data})
            except Exception as exc:  # noqa: BLE001
                _write_response({"id": task_id, "ok": False, "error": repr(exc)})
                # 浏览器级崩溃不可恢复，退出让父进程自动重启 daemon
                if "TargetClosedError" in type(exc).__name__ or "Target closed" in str(exc):
                    break


def main() -> None:
    parser = argparse.ArgumentParser(description="抖音统一采集入口（单视频 / 批量候选）")
    parser.add_argument("--target", default="", help="视频URL或aweme_id（提供则单视频采集）")
    parser.add_argument("--keywords", default="", help="逗号分隔关键词")
    parser.add_argument("--authors", default="", help="逗号分隔作者sec_uid或主页链接")
    parser.add_argument("--count", type=int, default=20, help="批量候选最多返回条数")
    parser.add_argument("--hot", action="store_true", help="按最多点赞抓取爆火视频")
    parser.add_argument("--headless", action="store_true", help="无头模式运行浏览器（无桌面环境使用）")
    parser.add_argument("--daemon", action="store_true", help="常驻模式，通过 stdin/stdout JSON-Lines 接收任务")
    parser.add_argument("--output", default="", help="结果JSON输出路径（非 daemon 模式必填）")
    args = parser.parse_args()

    if args.daemon:
        # daemon 模式：重配 stdout/stdin 为 utf-8 行缓冲，防止 Windows 缓冲导致 readline 挂起
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        sys.stdin.reconfigure(encoding="utf-8")
        asyncio.run(_run_daemon(headless=args.headless))
        return

    if not args.output:
        parser.error("非 daemon 模式下 --output 为必填参数")

    config.PLATFORM = "dy"
    config.ENABLE_GET_MEIDAS = False
    config.ENABLE_CDP_MODE = False
    config.MAX_CONCURRENCY_NUM = 1
    config.HEADLESS = args.headless

    target = args.target.strip() or None
    if target:
        config.CRAWLER_TYPE = "detail"
        config.ENABLE_GET_COMMENTS = True
        config.ENABLE_GET_SUB_COMMENTS = True
    else:
        config.CRAWLER_TYPE = "search"
        config.ENABLE_GET_COMMENTS = False
        config.ENABLE_GET_SUB_COMMENTS = False

    keywords = [k.strip() for k in args.keywords.split(",") if k.strip()]
    authors = [a.strip() for a in args.authors.split(",") if a.strip()]

    result = asyncio.run(run(target, keywords, authors, args.count, args.hot))

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(str(out_path))


if __name__ == "__main__":
    main()
