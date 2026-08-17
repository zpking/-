"""持久化评论向量索引：哈希向量 + 余弦相似度。

当前用 SQLite 的 JSON 列存向量、numpy 做暴力余弦检索；
切 PostgreSQL 后，本模块的存储/检索实现可替换为 pgvector（ANN），对外接口保持不变。
"""
import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer

from app.models import CommentVector
from app.services.similarity import _tokenize
from config import VECTOR_DIM

MODEL_VERSION = "hash-256-v1"

_vectorizer = HashingVectorizer(
    tokenizer=_tokenize,
    token_pattern=None,
    lowercase=False,
    n_features=VECTOR_DIM,
    alternate_sign=False,
)


def embed(text: str) -> list:
    """单条文本 -> L2 归一化的定长哈希向量（固定维度，与语料无关）。"""
    vec = _vectorizer.transform([text or ""]).toarray()[0].astype(np.float32)
    return vec.tolist()


def upsert_vector(db, comment_id: int, text: str):
    text = (text or "").strip()
    if not text:
        return None
    vec = embed(text)
    row = db.query(CommentVector).filter(CommentVector.comment_id == comment_id).first()
    if row is None:
        row = CommentVector(comment_id=comment_id, vector=vec, dim=len(vec), model_version=MODEL_VERSION)
        db.add(row)
    else:
        row.vector = vec
        row.dim = len(vec)
        row.model_version = MODEL_VERSION
    db.flush()
    return row


def ensure_vectors(db, comments):
    """为缺失向量的评论补齐并持久化。"""
    ids = [c.id for c in comments if c.id is not None]
    if not ids:
        return
    existing = {
        r.comment_id
        for r in db.query(CommentVector.comment_id).filter(CommentVector.comment_id.in_(ids)).all()
    }
    for c in comments:
        if c.id not in existing:
            upsert_vector(db, c.id, c.content)
    db.commit()


def similar_by_vectors(db, target_text: str, comment_ids, top_n: int = 10, min_score: float = 0.0):
    """返回 [(comment_id, score), ...]，按余弦相似度降序。"""
    target_text = (target_text or "").strip()
    if not target_text or not comment_ids:
        return []
    target_vec = np.array(embed(target_text), dtype=np.float32)
    rows = db.query(CommentVector).filter(CommentVector.comment_id.in_(list(comment_ids))).all()
    if not rows:
        return []
    mat = np.array([r.vector for r in rows], dtype=np.float32)
    scores = mat @ target_vec  # 向量已 L2 归一化，点积即余弦
    order = scores.argsort()[::-1]
    out = []
    for i in order:
        if len(out) >= top_n:
            break
        s = float(scores[i])
        if s > min_score:
            out.append((rows[i].comment_id, s))
    return out


def rebuild_all(db):
    """重建全量向量索引，返回处理的评论数。

    删除与重建在同一事务内提交：中途失败会整体回滚，保留旧向量，
    不会留下「已删除但未重建」的半成品。inactive/已删除评论的向量随之清除。
    """
    from app.models import Comment

    db.query(CommentVector).delete()
    comments = db.query(Comment).filter(Comment.status == "active").all()
    for c in comments:
        upsert_vector(db, c.id, c.content)
    db.commit()
    return len(comments)


def vector_count(db):
    return db.query(CommentVector).count()
