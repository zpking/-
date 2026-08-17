# 抖音评论归档检索工具

本地运行的抖音公开视频评论采集、归档与检索系统。导入视频链接后自动采集评论，支持全文搜索、用户画像、视频分析、相似评论聚类，数据全部存本地。

> 仅采集公开可访问内容，不绕过任何平台安全机制。

## 功能概览

- **采集**：粘贴视频链接批量导入，后台自动采集评论（含回复、IP属地）；支持按关键词/作者批量发现视频；实时进度条显示采集状态
- **搜索**：全文搜索评论，按用户/视频/时间筛选，关键词高亮
- **分析**：视频维度——高频关键词、情感分布、IP属地分布、评论主题聚类；用户维度——评论时间线、活跃时段、派别倾向
- **相似评论**：TF-IDF + 余弦相似度，一键找出语义相近评论
- **导出**：JSON / CSV，支持按搜索条件过滤导出

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.13 · FastAPI · SQLAlchemy 2.0 · SQLite |
| 采集 | Python 3.11 · Playwright · MediaCrawler（子目录 `crawler/`）|
| 前端 | Vue 3（CDN，无构建步骤）|

两个 Python 版本共存：archive 主程序用 3.13，MediaCrawler 用自己的 `uv` 虚拟环境（3.11 + Playwright），通过 daemon 进程通信，浏览器 context 持续复用。

## 快速开始

### 1. 环境依赖

- Python 3.13+
- [uv](https://docs.astral.sh/uv/)（用于管理 crawler/ 的独立虚拟环境）
- Node.js（execjs 依赖，用于抖音签名）

### 2. 安装

```bash
git clone <repo-url>
cd douyin-comment-archive

# 主程序依赖
python -m venv .venv
# Windows
.venv\Scripts\activate
pip install -r requirements.txt

# crawler 依赖（在 crawler/ 子目录下用 uv 安装）
cd crawler
uv sync
cd ..
```

### 3. 登录抖音

首次使用需要扫码登录，登录态会持久化到 `crawler/browser_data/`：

```bash
cd crawler
uv run scripts/login_douyin.py
```

### 4. 启动

```bash
# Windows 双击
start.bat

# 或手动
python run.py
```

浏览器打开 <http://127.0.0.1:8000>

### 5. 使用流程

1. 「视频管理」粘贴视频链接 → 「导入并采集」
2. 顶部状态条实时显示采集进度
3. 采集完成后到「评论搜索」搜索、分析

## 目录结构

```
douyin-comment-archive/
├── app/
│   ├── api/          # FastAPI 路由（videos, tasks, comments, users…）
│   ├── crawler/      # 采集适配器（base / mock / pipeline / douyin_mediacrawler）
│   ├── services/     # 检索、相似度、画像、导出、特征提取
│   ├── models.py     # SQLAlchemy 数据模型
│   ├── schemas.py    # 请求模型与序列化
│   ├── worker.py     # 后台采集队列（优先级队列，断点续传）
│   └── db.py         # 数据库引擎与会话
├── crawler/          # MediaCrawler 子项目（Python 3.11 + Playwright）
│   ├── scripts/
│   │   ├── fetch.py          # 采集入口（单视频 / 批量候选 / daemon 模式）
│   │   └── login_douyin.py   # 扫码登录
│   ├── media_platform/douyin/  # 抖音 API 客户端
│   └── pyproject.toml
├── web/              # Vue 3 前端（无构建，纯静态）
├── config.py         # 全局配置（路径、限速、预算均可通过环境变量覆盖）
├── run.py            # 启动入口
└── start.bat         # Windows 一键启动
```

## 配置

`config.py` 中的关键参数均支持同名环境变量覆盖：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `MEDIACRAWLER_DIR` | `./crawler` | MediaCrawler 路径 |
| `UV_PATH` | `uv`（系统PATH）| uv 可执行文件路径 |
| `NODE_DIR` | `node`（系统PATH）| Node.js 路径 |
| `MAX_COMMENTS_PER_VIDEO` | `500` | 单视频最多采集评论数 |
| `REQUEST_MIN_INTERVAL_SEC` | `0.5` | 请求节流间隔（秒）|
| `USE_DAEMON` | `1` | 1=复用浏览器 daemon，0=每次新建 subprocess |

## 合规说明

- 仅采集公开页面可见内容
- 访问被拒绝时任务自动暂停，不做强行重试
- 默认只监听 `127.0.0.1`，数据不出本机
- 本项目嵌入的 `crawler/` 子目录基于 [MediaCrawler](https://github.com/NanmiCoder/MediaCrawler)，遵循其 NON-COMMERCIAL LEARNING LICENSE 1.1，**不得用于商业用途**
