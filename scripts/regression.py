"""端到端回归测试：在独立临时数据库上跑通整条链路。

覆盖：建表 → mock 采集（含向量持久化）→ 手动导入（JSON/CSV）→
发现调度 → 向量检索/重建 → 搜索。不触碰 data/archive.db。

用法：python scripts/regression.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 在任何 app 模块导入之前，把数据库指向临时文件。
_tmpdir = tempfile.mkdtemp(prefix="douyin-archive-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmpdir) / 'test.db'}"

from app.db import Base, SessionLocal, engine  # noqa: E402
from app import models  # noqa: E402,F401
from app.crawler import discovery  # noqa: E402
from app.crawler import pipeline  # noqa: E402
from app.models import Comment, CommentVector, CrawlCoverage, CrawlTask, Video  # noqa: E402
from app.services import importer, search, vectorstore  # noqa: E402

# 回归测试加速：关掉采集节流。
pipeline.REQUEST_MIN_INTERVAL_SEC = 0


def _fresh_db():
    Base.metadata.create_all(bind=engine)
    return SessionLocal()


def section(name):
    print(f"\n=== {name} ===")


def check(label, cond):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {label}")
    if not cond:
        raise AssertionError(label)


def main():
    # 1. 建表
    section("建表")
    Base.metadata.create_all(bind=engine)
    check("create_all 成功", len(Base.metadata.tables) >= 10)

    # 2. mock 采集 + 向量持久化
    section("mock 采集")
    db = _fresh_db()
    video = Video(platform_video_id="1000001", crawl_status="pending")
    db.add(video)
    db.flush()
    video_id = video.id
    task = CrawlTask(video_id=video_id, target_type="video", target_value="1000001",
                     status="queued", priority=100)
    db.add(task)
    db.commit()
    task_id = task.id
    db.close()

    pipeline.run_task(task_id)

    db = _fresh_db()
    v = db.get(Video, video_id)
    check("视频采集状态为 done 或 partial", v.crawl_status in ("done", "partial"))
    n_comments = db.query(Comment).filter(Comment.video_id == video_id, Comment.status == "active").count()
    check(f"采集到评论 > 0（实际 {n_comments}）", n_comments > 0)
    n_vectors = db.query(CommentVector).join(Comment, CommentVector.comment_id == Comment.id) \
        .filter(Comment.video_id == video_id).count()
    check(f"向量已持久化（实际 {n_vectors}，与评论数 {n_comments} 对齐）", n_vectors == n_comments)

    # 3. 手动导入 JSON
    section("手动导入 JSON")
    payload = [
        {"platform_video_id": "2000001", "video_title": "手动导入测试视频", "content": "这个价格真的没有竞争力",
         "nickname": "导入用户A", "platform_uid": "imp_a", "like_count": 3},
        {"platform_video_id": "2000001", "video_title": "手动导入测试视频", "content": "谁买谁后悔，我入手三天就退了",
         "nickname": "导入用户B", "platform_uid": "imp_b", "like_count": 1},
    ]
    r = importer.import_comments(db, "json", json.dumps(payload))
    check(f"JSON 导入 2 条（created={r['created']}）", r["created"] == 2 and not r["errors"])
    cov = db.query(CrawlCoverage).filter(CrawlCoverage.scope_key == "global").first()
    active = db.query(Comment).filter(Comment.status == "active").count()
    check(f"导入后覆盖统计刷新（cov={cov.comment_count if cov else None}，active={active}）",
          cov is not None and cov.comment_count == active)

    # 4. 手动导入 CSV（含父子链接）
    section("手动导入 CSV")
    csv_data = (
        "platform_video_id,video_title,content,publish_time,nickname,platform_uid,like_count,parent_comment_id\n"
        "3000001,CSV视频,首发价偏高 618 应该会降,2026-08-16T10:00:00,父评论,imp_c,5,\n"
        "3000001,CSV视频,同意 我也在等降价,2026-08-16T11:00:00,子评论,imp_d,2,csv_parent_1\n"
    )
    r2 = importer.import_comments(db, "csv", csv_data)
    check(f"CSV 导入 2 条（created={r2['created']}）", r2["created"] == 2 and not r2["errors"])
    db.close()

    # 4.5 重复导入幂等
    section("重复导入幂等")
    db = _fresh_db()
    comments_before = db.query(Comment).count()
    vecs_before = vectorstore.vector_count(db)
    importer.import_comments(db, "json", json.dumps(payload))
    comments_after = db.query(Comment).count()
    vecs_after = vectorstore.vector_count(db)
    check(f"重复导入评论数不变（{comments_before} → {comments_after}）", comments_after == comments_before)
    check(f"重复导入向量数不变（{vecs_before} → {vecs_after}）", vecs_after == vecs_before)
    db.close()

    # 5. 发现调度
    section("发现调度")
    db = _fresh_db()
    before = db.query(Video).count()
    r3 = discovery.discover(db, sources=["hot", "keyword"], top_n=5)
    after = db.query(Video).count()
    check(f"发现并收录候选视频（discovered={r3['discovered']}，queued={r3['queued']}）", r3["discovered"] >= 1 and after > before)
    tiered = db.query(Video).filter(Video.heat_score > 0, Video.priority_tier.isnot(None)).count()
    check(f"候选视频带热度/分层（实际 {tiered}）", tiered >= 1)
    db.close()

    # 5.5 重复发现幂等
    section("重复发现幂等")
    db = _fresh_db()
    active_before = db.query(CrawlTask).filter(CrawlTask.status.in_(["queued", "running"])).count()
    discovery.discover(db, sources=["hot", "keyword"], top_n=5)
    active_after = db.query(CrawlTask).filter(CrawlTask.status.in_(["queued", "running"])).count()
    check(f"重复发现不产生重复活动任务（{active_before} → {active_after}）", active_after == active_before)
    db.close()

    # 5.7 发现候选 id 可被 parse_link 往返还原
    section("发现候选 id 往返一致")
    from app.crawler.mock import MockAdapter
    adapter = MockAdapter()
    cands = adapter.discover_candidates("hot", count=3)
    ok_roundtrip = all(adapter.parse_link(c.platform_video_id).value == c.platform_video_id for c in cands)
    check("discover_candidates 的 id 能被 parse_link 还原（避免发现→采集错位）", ok_roundtrip)

    # 6. 向量检索 / 重建
    section("向量检索与重建")
    db = _fresh_db()
    targets = db.query(Comment).filter(Comment.status == "active").all()
    ids = [c.id for c in targets]
    target_text = "这个价格还不如直接买上一代"
    sim = vectorstore.similar_by_vectors(db, target_text, ids, top_n=5)
    check(f"相似检索返回结果（top={len(sim)}，最高分={sim[0][1]:.3f}）", len(sim) >= 1 and sim[0][1] > 0)
    total_vecs = vectorstore.vector_count(db)
    rebuilt = vectorstore.rebuild_all(db)
    check(f"向量重建（重建 {rebuilt} 条，重建前 {total_vecs} 条）", rebuilt == total_vecs and rebuilt > 0)

    # 6.5 重建清除 inactive 评论向量
    section("重建清除失效向量")
    victim = db.query(Comment).filter(Comment.status == "active").first()
    victim_id = victim.id
    victim.status = "inactive"
    db.commit()
    vectorstore.rebuild_all(db)
    residue = db.query(CommentVector).filter(CommentVector.comment_id == victim_id).count()
    check(f"inactive 评论向量被清除（残留 {residue}）", residue == 0)

    # 7. 搜索
    section("搜索")
    items, total = search.search_comments(db, q="价格", page=1, page_size=20, sort="time_desc")
    check(f"关键词搜索命中（total={total}）", total >= 1 and len(items) >= 1)
    db.close()

    print("\n全部通过")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"\n回归失败：{exc}")
        sys.exit(1)
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(1)
