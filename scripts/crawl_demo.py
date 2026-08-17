"""批量采集演示：走「发现 → 入队 → 采集」完整链路。

注意：当前 ACTIVE_ADAPTER=mock，采集到的是确定性中文样例数据，非真实抖音数据。
真实采集需配置官方开放平台 access_token（app/crawler/douyin_open.py），
或走「视频管理 → 手动导入评论」。

用法：python scripts/crawl_demo.py [视频数]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import Base, SessionLocal, engine
from app.crawler import discovery, pipeline
from app.models import Comment, CommentVector, CrawlTask, Video

# 演示加速：关掉单目标节流（真实采集请保持默认 1.5s）。
pipeline.REQUEST_MIN_INTERVAL_SEC = 0


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    before_videos = db.query(Video).count()
    before_comments = db.query(Comment).filter(Comment.status == "active").count()
    db.close()

    print(f"发现候选视频（top_n={n}）...")
    db = SessionLocal()
    r = discovery.discover(db, sources=["hot", "keyword"], top_n=n)
    db.close()
    print(f"  收录 {r['discovered']} 个，入队 {r['queued']} 个")

    print("采集评论中...")
    processed = 0
    while True:
        db = SessionLocal()
        task = (db.query(CrawlTask)
                .filter(CrawlTask.status.in_(["queued", "running"]))
                .order_by(CrawlTask.priority.desc()).first())
        if task is None:
            db.close()
            break
        tid = task.id
        db.close()
        pipeline.run_task(tid)
        processed += 1

    db = SessionLocal()
    videos = db.query(Video).count()
    comments = db.query(Comment).filter(Comment.status == "active").count()
    vectors = db.query(CommentVector).count()
    done = db.query(Video).filter(Video.crawl_status == "done").count()
    pending = db.query(Video).filter(Video.crawl_status == "pending").count()
    db.close()

    print(f"\n完成：处理 {processed} 个任务")
    print(f"  视频  {before_videos} -> {videos}（+{videos - before_videos}）")
    print(f"  评论  {before_comments} -> {comments}（+{comments - before_comments}）")
    print(f"  向量  {vectors} 条")
    print(f"  状态：已完成 {done}，仍待采集 {pending}")
    print("  （以上为 mock 样例数据，非真实抖音数据）")


if __name__ == "__main__":
    main()
