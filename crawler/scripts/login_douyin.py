# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# 声明：本代码仅供学习和研究目的使用。使用者应遵守以下原则：
# 1. 不得用于任何商业用途。
# 2. 使用时应遵守目标平台的使用条款和robots.txt规则。
# 3. 不得进行大规模爬取或对平台造成运营干扰。
# 4. 应合理控制请求频率，避免给目标平台带来不必要的负担。
# 5. 不得用于任何非法或不当的用途。

"""抖音扫码登录：恢复登录态（手动运行，会弹出可见浏览器窗口）。

登录态失效时，archive 的采集（fetch.py）会在 subprocess 里等扫码，
但二维码图片窗口在后台进程里看不到，导致卡住。运行本脚本会弹出一个
可见的浏览器窗口显示抖音登录页 + 二维码，用手机抖音扫码后，登录态
自动保存到 browser_data/dy_user_data_dir，之后采集就不用再扫码了。

用法：
    uv run scripts/login_douyin.py
"""

import asyncio
import sys
from pathlib import Path

# 让 `import config` / `from media_platform...` 等绝对导入可用
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import config  # noqa: E402
from media_platform.douyin.core import DouYinCrawler  # noqa: E402
from media_platform.douyin.login import DouYinLogin  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402


async def login() -> None:
    crawler = DouYinCrawler()
    try:
        async with async_playwright() as playwright:
            chromium = playwright.chromium
            crawler.browser_context = await crawler.launch_browser(
                chromium, None, user_agent=None, headless=False
            )
            await crawler.browser_context.add_init_script(path="libs/stealth.min.js")
            crawler.context_page = await crawler.browser_context.new_page()
            await crawler.context_page.goto(crawler.index_url)

            crawler.dy_client = await crawler.create_douyin_client(None)
            if await crawler.dy_client.pong(browser_context=crawler.browser_context):
                print("[login] 已登录，无需扫码")
                return

            print("[login] 请在弹出的浏览器窗口中用手机抖音扫码登录...")
            login_obj = DouYinLogin(
                login_type="qrcode",
                login_phone="",
                browser_context=crawler.browser_context,
                context_page=crawler.context_page,
                cookie_str="",
            )
            await login_obj.begin()
            await crawler.dy_client.update_cookies(browser_context=crawler.browser_context)
            print("[login] 登录成功，登录态已保存到 browser_data/dy_user_data_dir")
    finally:
        try:
            await crawler.close()
        except Exception:  # noqa: BLE001
            pass


def main() -> None:
    config.PLATFORM = "dy"
    config.HEADLESS = False
    config.LOGIN_TYPE = "qrcode"
    asyncio.run(login())


if __name__ == "__main__":
    main()
