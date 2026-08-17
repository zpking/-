import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401  确保模型注册到 Base.metadata
from app.api import comments, data, discovery, imports, tasks, users, videos
from app.crawler.discovery import start_scheduler
from app.db import Base, engine
from app.worker import start_worker
from config import WEB_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    start_worker()
    start_scheduler()
    yield


app = FastAPI(title="抖音评论归档检索工具", version="0.1.0", lifespan=lifespan)

app.include_router(videos.router, prefix="/api/videos", tags=["videos"])
app.include_router(comments.router, prefix="/api/comments", tags=["comments"])
app.include_router(users.router, prefix="/api/users", tags=["users"])
app.include_router(tasks.router, prefix="/api/tasks", tags=["tasks"])
app.include_router(imports.router, prefix="/api/imports", tags=["imports"])
app.include_router(discovery.router, prefix="/api/discovery", tags=["discovery"])
app.include_router(data.router, prefix="/api", tags=["data"])

app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
