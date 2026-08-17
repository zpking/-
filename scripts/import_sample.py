"""手动导入批量样例：演示「评论 JSON 导出 → 导入 → 检索/画像/相似」链路。

这是仿真数据（模拟一份从抖音导出的评论清单），用于演示手动导入的格式与效果；
真实使用时把 payload 换成你实际导出的评论即可。

用法：python scripts/import_sample.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal
from app.models import Comment, CommentVector, User, Video
from app.services import features, importer, search, vectorstore

PAYLOAD = [
    # —— 视频 A：小米15 Pro 评测 ——
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "platform_comment_id": "c_a1",
     "content": "续航比上一代强不少，重度用一天还剩30%", "nickname": "数码阿哲", "platform_uid": "u_a1",
     "like_count": 128, "publish_time": "2026-08-14T14:30:00"},
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "content": "这个价格有点劝退，等双十一再说", "nickname": "等等党小李", "platform_uid": "u_a2",
     "like_count": 45, "publish_time": "2026-08-14T15:10:00"},
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "content": "拍照夜景确实顶，徕卡调色很讨喜", "nickname": "爱拍的老王", "platform_uid": "u_a3",
     "like_count": 320, "publish_time": "2026-08-14T16:00:00"},
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "content": "屏幕还是差口气，阳光下亮度不够", "nickname": "挑剔星人", "platform_uid": "u_a4",
     "like_count": 12, "publish_time": "2026-08-14T17:20:00"},
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "content": "已经入手两周，整体很满意", "nickname": "数码阿哲", "platform_uid": "u_a1",
     "like_count": 56, "publish_time": "2026-08-15T09:00:00"},
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "content": "系统广告还是多了点", "nickname": "干净控", "platform_uid": "u_a7",
     "like_count": 22, "publish_time": "2026-08-15T10:30:00"},
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "content": "确实，我基本一天一充", "nickname": "路过的E", "platform_uid": "u_a5",
     "like_count": 8, "publish_time": "2026-08-15T11:00:00",
     "parent_comment_id": "c_a1"},
    {"platform_video_id": "7300000000000000001", "video_title": "小米15 Pro 深度评测：值不值得买？",
     "content": "你是标准版还是Pro？", "nickname": "纠结的F", "platform_uid": "u_a6",
     "like_count": 3, "publish_time": "2026-08-15T11:40:00",
     "parent_comment_id": "c_a1"},

    # —— 视频 B：比亚迪秦L 油耗 ——
    {"platform_video_id": "7300000000000000002", "video_title": "比亚迪秦L 实测油耗到底多少",
     "platform_comment_id": "c_b1",
     "content": "这个油耗真的离谱，城市通勤4.2L", "nickname": "省油小能手", "platform_uid": "u_b1",
     "like_count": 210, "publish_time": "2026-08-13T20:00:00"},
    {"platform_video_id": "7300000000000000002", "video_title": "比亚迪秦L 实测油耗到底多少",
     "content": "亏电油耗才是重点，混动看这个", "nickname": "老司机", "platform_uid": "u_b2",
     "like_count": 95, "publish_time": "2026-08-13T20:30:00"},
    {"platform_video_id": "7300000000000000002", "video_title": "比亚迪秦L 实测油耗到底多少",
     "content": "内饰做工一般，塑料感明显", "nickname": "细节控", "platform_uid": "u_b3",
     "like_count": 18, "publish_time": "2026-08-13T21:10:00"},
    {"platform_video_id": "7300000000000000002", "video_title": "比亚迪秦L 实测油耗到底多少",
     "content": "这个价位能有这油耗，还要啥自行车", "nickname": "理性购车", "platform_uid": "u_b4",
     "like_count": 340, "publish_time": "2026-08-14T08:00:00"},
    {"platform_video_id": "7300000000000000002", "video_title": "比亚迪秦L 实测油耗到底多少",
     "content": "高速呢？你测过没", "nickname": "问号君", "platform_uid": "u_b5",
     "like_count": 6, "publish_time": "2026-08-14T09:00:00",
     "parent_comment_id": "c_b1"},
]

# 给没有显式 platform_comment_id 的行补齐稳定 id（真实导出里通常自带）
for i, row in enumerate(PAYLOAD):
    row.setdefault("platform_comment_id", f"c_{i:03d}")


def main():
    import json

    db = SessionLocal()
    r = importer.import_comments(db, "json", json.dumps(PAYLOAD, ensure_ascii=False))
    print(f"导入：新增 {r['created']} 条，补链父评论 {r['linked_parents']} 条，错误 {len(r['errors'])}")

    n_comments = db.query(Comment).filter(Comment.status == "active").count()
    n_vectors = db.query(CommentVector).count()
    n_videos = db.query(Video).count()
    n_users = db.query(User).count()
    print(f"库内：视频 {n_videos}，评论 {n_comments}，用户 {n_users}，向量 {n_vectors}")

    # 搜索
    for kw in ("续航", "油耗", "价格"):
        items, total = search.search_comments(db, q=kw, page=1, page_size=5)
        print(f"\n搜索「{kw}」命中 {total} 条，示例：{items[0].content if items else '—'}")

    # 用户画像（同一用户 数码阿哲 有 2 条评论）
    user = db.query(User).filter(User.platform_uid == "u_a1").first()
    feats = features.compute_user_features(db, user.id)
    print(f"\n用户「{user.nickname}」画像：{feats['sample_count']} 条评论，"
          f"平均长度 {feats['avg_length']}，高频词 {[k['word'] for k in feats['top_keywords'][:5]]}")

    # 相似评论（视频 A 内找「续航」那条的相似）
    target = db.query(Comment).filter(Comment.platform_comment_id == "c_a1").first()
    siblings = db.query(Comment).filter(Comment.video_id == target.video_id, Comment.id != target.id,
                                        Comment.parent_id.is_(None), Comment.status == "active").all()
    vectorstore.ensure_vectors(db, [target] + siblings)
    sims = vectorstore.similar_by_vectors(db, target.content, [s.id for s in siblings], top_n=3)
    by_id = {s.id: s for s in siblings}
    print(f"\n「{target.content}」的相似评论：")
    for cid, score in sims:
        print(f"  {score:.3f}  {by_id[cid].content}")

    db.close()


if __name__ == "__main__":
    main()
