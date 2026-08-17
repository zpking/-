"""全局配置。数据访问层用 SQLAlchemy 抽象，当前为 SQLite，
将来切 PostgreSQL 只需改 DATABASE_URL 并安装 psycopg。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
EXPORT_DIR = DATA_DIR / "exports"
WEB_DIR = BASE_DIR / "web"
DB_PATH = DATA_DIR / "archive.db"

for _d in (DATA_DIR, RAW_DIR, EXPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# SQLite 现在；PostgreSQL 示例：postgresql+psycopg://user:pass@localhost:5432/archive
# 可用环境变量覆盖，便于回归测试使用独立的临时数据库。
DATABASE_URL = os.environ.get("DATABASE_URL") or f"sqlite:///{DB_PATH}"

# 采集预算与限速
MAX_COMMENTS_PER_VIDEO = 500       # 单视频最多采集评论数
MAX_VIDEOS_PER_DAY = 50            # 每日采集预算（预留，调度器可用）
GLOBAL_CONCURRENCY = 1             # 全局并发上限（SQLite 建议保持 1）
REQUEST_MIN_INTERVAL_SEC = 0.5     # 单目标最小请求间隔

# 采集适配器：mock 为内置样例数据源；douyin-mediacrawler 通过 subprocess 复用 MediaCrawler 真实采集
ACTIVE_ADAPTER = "douyin-mediacrawler"

# MediaCrawler 采集桥接（douyin-mediacrawler 适配器使用）
# 以下三项均可通过同名环境变量覆盖，方便换机/多用户/CI 使用。
MEDIACRAWLER_DIR = os.environ.get("MEDIACRAWLER_DIR") or str(BASE_DIR / "crawler")
UV_PATH = os.environ.get("UV_PATH") or ""  # 留空则用系统 PATH 的 uv
NODE_DIR = os.environ.get("NODE_DIR") or ""  # 留空则用系统 PATH 的 node
# HEADLESS=1 时以无头模式运行 Playwright，适合无桌面服务器环境
HEADLESS = os.environ.get("HEADLESS", "0") == "1"

# daemon 模式：复用已启动的浏览器 context，省去每次采集的冷启动开销
# 设置 USE_DAEMON=0 可回退到原 subprocess 模式（调试用）
USE_DAEMON: bool = os.environ.get("USE_DAEMON", "1") == "1"

# 发现调度
DISCOVERY_AUTO = False          # 是否启动周期自动发现
DISCOVERY_INTERVAL_MIN = 30     # 自动发现间隔（分钟）
DISCOVERY_TOP_N = 20            # 每轮最多选取的候选视频数

# 向量索引
VECTOR_DIM = 256                # 哈希向量维度

# 服务
HOST = "127.0.0.1"
PORT = 8000
