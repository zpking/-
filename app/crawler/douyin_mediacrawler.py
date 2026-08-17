"""抖音真实采集适配器：通过 subprocess 复用 MediaCrawler。

MediaCrawler 与 archive 技术栈冲突（前者 Python 3.11 异步 + Playwright，
后者 Python 3.13 同步），因此这里不进程内集成，而是启动一个常驻 daemon 进程
（fetch.py --daemon），通过 stdin/stdout JSON-Lines 交换任务，浏览器 context
在 daemon 内持续复用，省去每次采集的冷启动开销。
USE_DAEMON=0 时回退到原 subprocess 模式。
"""
import atexit
import json
import logging
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from config import HEADLESS, MEDIACRAWLER_DIR, NODE_DIR, USE_DAEMON, UV_PATH

log = logging.getLogger("mediacrawler")

from .base import BaseAdapter, CommentData, LinkTarget, PageResult, UserData, VideoData

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

# ---------- daemon 状态（模块级，进程内唯一） ----------

_daemon_proc: subprocess.Popen | None = None
# 保护 daemon 进程的创建/重启，以及每次 write+read 周期的串行性
# （dy_user_data_dir persistent context 只支持单浏览器实例，任务必须串行）
_daemon_lock = threading.Lock()

# daemon stdout 由独立线程持续读入此队列，避免 readline() 永久阻塞 worker
_response_queue: queue.Queue = queue.Queue()
_reader_thread: threading.Thread | None = None


def _start_reader_thread() -> None:
    global _reader_thread
    if _reader_thread is not None and _reader_thread.is_alive():
        return

    def _reader():
        while True:
            proc = _daemon_proc
            if proc is None or proc.poll() is not None:
                time.sleep(0.1)
                continue
            try:
                line = proc.stdout.readline()
            except Exception:
                time.sleep(0.1)
                continue
            if line:
                _response_queue.put(line)

    _reader_thread = threading.Thread(target=_reader, daemon=True, name="daemon-stdout-reader")
    _reader_thread.start()


def _build_env() -> dict:
    env = os.environ.copy()
    if NODE_DIR:
        env["PATH"] = str(Path(NODE_DIR)) + os.pathsep + env.get("PATH", "")
    return env


def _ensure_daemon() -> None:
    """在 _daemon_lock 内调用。确保 daemon 进程存活并已就绪。"""
    global _daemon_proc
    if _daemon_proc is not None and _daemon_proc.poll() is None:
        return

    mediacrawler_dir = Path(MEDIACRAWLER_DIR)
    fetch_script = mediacrawler_dir / "scripts" / "fetch.py"
    uv = UV_PATH or "uv"
    cmd = [uv, "run", str(fetch_script), "--daemon"]
    if HEADLESS:
        cmd.append("--headless")

    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    _daemon_proc = subprocess.Popen(
        cmd,
        cwd=str(mediacrawler_dir),
        env=_build_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=None,   # 继承父进程 stderr，Playwright 日志直接可见
        text=True,
        encoding="utf-8",
        bufsize=1,
        creationflags=flags,
    )
    log.info("fetch daemon 启动中 (pid=%s)…", _daemon_proc.pid)
    _start_reader_thread()

    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        try:
            line = _response_queue.get(timeout=min(1.0, remaining))
        except queue.Empty:
            if _daemon_proc.poll() is not None:
                rc = _daemon_proc.poll()
                raise RuntimeError(f"fetch daemon 在就绪前退出 (rc={rc})")
            continue
        try:
            msg = json.loads(line.strip())
            if msg.get("ready"):
                log.info("fetch daemon 就绪 (pid=%s)", _daemon_proc.pid)
                return
        except json.JSONDecodeError:
            pass   # Playwright 启动日志，忽略
    raise TimeoutError("fetch daemon 未在 90s 内就绪")


def _send_task(task_dict: dict, timeout: int = 600) -> dict:
    """向 daemon 发送一个任务并返回结果（线程安全，串行执行）。"""
    global _daemon_proc
    task_dict = {**task_dict, "id": str(uuid.uuid4())}
    line_out = json.dumps(task_dict, ensure_ascii=False) + "\n"

    with _daemon_lock:
        if _daemon_proc is None:
            _ensure_daemon()
        elif _daemon_proc.poll() is not None:
            log.warning("fetch daemon 已退出，正在重启…")
            _ensure_daemon()

        _daemon_proc.stdin.write(line_out)  # type: ignore[union-attr]
        _daemon_proc.stdin.flush()          # type: ignore[union-attr]

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            try:
                resp_line = _response_queue.get(timeout=min(2.0, remaining))
            except queue.Empty:
                if _daemon_proc.poll() is not None:
                    raise RuntimeError("fetch daemon pipe 意外关闭")
                continue
            try:
                resp = json.loads(resp_line.strip())
            except json.JSONDecodeError:
                continue   # Playwright 噪音，跳过
            if resp.get("id") == task_dict["id"]:
                if resp.get("ok"):
                    return resp["data"]
                raise RuntimeError(f"fetch daemon 任务失败: {resp.get('error')}")
        raise TimeoutError(f"fetch daemon 任务超时（{timeout}s）")


@atexit.register
def _shutdown_fetch_daemon() -> None:
    global _daemon_proc
    if _daemon_proc and _daemon_proc.poll() is None:
        _daemon_proc.terminate()
        try:
            _daemon_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _daemon_proc.kill()


class MediaCrawlerAdapter(BaseAdapter):
    name = "douyin-mediacrawler"

    def __init__(self):
        self._cache = None
        self._cached_video_id = None

    # ---------- 链接解析 ----------

    @staticmethod
    def _extract_aweme_id(url: str):
        url = (url or "").strip()
        if re.fullmatch(r"\d+", url):
            return url
        m = re.search(r"video/(\d+)", url)
        if m:
            return m.group(1)
        m = re.search(r"modal_id=(\d+)", url)
        if m:
            return m.group(1)
        return None

    @staticmethod
    def _resolve_redirect(url: str):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.geturl()
        except Exception:
            return None

    def parse_link(self, url: str) -> LinkTarget:
        aweme_id = self._extract_aweme_id(url)
        if aweme_id:
            return LinkTarget(type="video", value=aweme_id)
        if "douyin.com" in (url or "") or "iesdouyin.com" in (url or ""):
            resolved = self._resolve_redirect(url)
            if resolved and resolved != (url or ""):
                aweme_id = self._extract_aweme_id(resolved)
                if aweme_id:
                    return LinkTarget(type="video", value=aweme_id)
        raise ValueError(f"无法解析为视频链接: {url}")

    # ---------- 采集 ----------

    def _ensure_fetched(self, platform_video_id: str) -> dict:
        if self._cache is None or self._cached_video_id != platform_video_id:
            self._cache = self._run_fetch(platform_video_id)
            self._cached_video_id = platform_video_id
        return self._cache

    def is_busy(self) -> bool:
        return _daemon_lock.locked()

    # ---------- subprocess fallback（USE_DAEMON=0） ----------

    def _run_script_subprocess(self, extra_args: list) -> dict:
        mediacrawler_dir = Path(MEDIACRAWLER_DIR)
        script = mediacrawler_dir / "scripts" / "fetch.py"
        if not script.exists():
            raise RuntimeError(f"未找到 MediaCrawler 脚本: {script}")
        tmp = Path(tempfile.mkdtemp(prefix="mc_fetch_"))
        out_file = tmp / "result.json"
        uv = UV_PATH or "uv"
        cmd = [uv, "run", str(script), *extra_args, "--output", str(out_file)]
        proc = subprocess.Popen(
            cmd, cwd=str(mediacrawler_dir), env=_build_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
        lines: list[str] = []
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                stripped = line.rstrip()
                log.info("[mc] %s", stripped)
                lines.append(stripped)
            proc.wait(timeout=600)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait()
            raise RuntimeError("MediaCrawler 采集超时（600s）")
        if proc.returncode != 0:
            raise RuntimeError(f"MediaCrawler 采集失败 (exit {proc.returncode}):\n" + "\n".join(lines[-30:]))
        if not out_file.exists():
            raise RuntimeError("MediaCrawler 未生成结果文件")
        return json.loads(out_file.read_text(encoding="utf-8"))

    # ---------- fetch 分发 ----------

    def _run_fetch(self, platform_video_id: str) -> dict:
        if USE_DAEMON:
            return _send_task({"type": "single", "target": str(platform_video_id)})
        args = ["--target", str(platform_video_id)]
        if HEADLESS:
            args.append("--headless")
        with _daemon_lock:
            return self._run_script_subprocess(args)

    def _run_candidates(self, keywords, authors, count) -> dict:
        if USE_DAEMON:
            return _send_task({"type": "candidates",
                               "keywords": list(keywords or []),
                               "authors": list(authors or []),
                               "count": count})
        args = ["--count", str(count)]
        if keywords:
            args += ["--keywords", ",".join(keywords)]
        if authors:
            args += ["--authors", ",".join(authors)]
        if HEADLESS:
            args.append("--headless")
        with _daemon_lock:
            return self._run_script_subprocess(args)

    def _run_hot(self, count) -> dict:
        if USE_DAEMON:
            return _send_task({"type": "candidates", "hot": True, "count": count})
        args = ["--hot", "--count", str(count)]
        if HEADLESS:
            args.append("--headless")
        with _daemon_lock:
            return self._run_script_subprocess(args)

    # ---------- 字段映射 ----------

    @staticmethod
    def _to_datetime(ts):
        if ts is None:
            return None
        try:
            return datetime.fromtimestamp(int(ts), tz=timezone.utc).replace(tzinfo=None)
        except (ValueError, TypeError, OSError):
            return None

    @staticmethod
    def _to_int(value):
        try:
            return int(value)
        except (ValueError, TypeError):
            return 0

    @staticmethod
    def _to_user(item: dict):
        if not (item.get("nickname") or item.get("sec_uid") or item.get("user_id")):
            return None
        return UserData(
            platform_uid=str(item.get("sec_uid") or item.get("user_id") or ""),
            nickname=item.get("nickname") or "",
        )

    def _to_comment(self, c: dict) -> CommentData:
        parent = c.get("parent_comment_id")
        parent = None if (parent is None or str(parent) == "0") else str(parent)
        return CommentData(
            platform_comment_id=str(c.get("comment_id")),
            content=c.get("content") or "",
            publish_time=self._to_datetime(c.get("create_time")),
            like_count=self._to_int(c.get("like_count")),
            user=self._to_user(c),
            parent_comment_id=parent,
            ip_label=c.get("ip_label") or "",
        )

    # ---------- BaseAdapter 接口 ----------

    def fetch_video(self, target: LinkTarget) -> VideoData:
        data = self._ensure_fetched(target.value)
        v = data.get("video") or {}
        return VideoData(
            platform_video_id=str(v.get("aweme_id")),
            title=v.get("title") or "",
            description=v.get("desc") or "",
            source_url=v.get("aweme_url") or "",
            publish_time=self._to_datetime(v.get("create_time")),
            like_count=self._to_int(v.get("liked_count")),
            comment_count=self._to_int(v.get("comment_count")),
            share_count=self._to_int(v.get("share_count")),
            author=self._to_user(v),
        )

    def fetch_comments(self, platform_video_id: str, cursor=None) -> PageResult:
        data = self._ensure_fetched(platform_video_id)
        items = [
            self._to_comment(c)
            for c in (data.get("comments") or [])
            if str(c.get("parent_comment_id") or "0") == "0"
        ]
        return PageResult(items=items, next_cursor=None, has_more=False)

    def fetch_replies(self, platform_comment_id: str, cursor=None) -> PageResult:
        if self._cache is None:
            return PageResult(items=[], next_cursor=None, has_more=False)
        items = [
            self._to_comment(c)
            for c in (self._cache.get("comments") or [])
            if str(c.get("parent_comment_id") or "") == str(platform_comment_id)
        ]
        return PageResult(items=items, next_cursor=None, has_more=False)

    def discover_candidates(self, source: str, count: int = 20, keywords=None, authors=None) -> list:
        if source == "keyword":
            if not keywords:
                return []
            data = self._run_candidates(keywords=list(keywords), authors=[], count=count)
        elif source == "author":
            if not authors:
                return []
            data = self._run_candidates(keywords=[], authors=list(authors), count=count)
        elif source == "hot":
            data = self._run_hot(count=count)
        else:
            return []

        result = []
        for v in (data or {}).get("videos") or []:
            vd = VideoData(
                platform_video_id=str(v.get("aweme_id") or ""),
                title=v.get("title") or "",
                description=v.get("desc") or "",
                source_url=v.get("aweme_url") or "",
                publish_time=self._to_datetime(v.get("create_time")),
                like_count=self._to_int(v.get("liked_count")),
                comment_count=self._to_int(v.get("comment_count")),
                share_count=self._to_int(v.get("share_count")),
                author=self._to_user(v),
            )
            if vd.platform_video_id:
                result.append(vd)
        return result
