"""Local similarity and topic clustering with a deterministic TF-IDF fallback."""
import jieba
from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer


def _tokenize(text):
    return [word for word in jieba.lcut(text or "") if word.strip()]


def build_matrix(texts):
    vectorizer = TfidfVectorizer(tokenizer=_tokenize, token_pattern=None, lowercase=False)
    try:
        return vectorizer, vectorizer.fit_transform(texts)
    except ValueError:
        return None, None


def cluster_texts(texts, n_clusters=None):
    if len(texts) < 2:
        return []
    vectorizer, matrix = build_matrix(list(texts))
    if vectorizer is None or matrix is None:
        return []
    k = min(5, len(texts)) if n_clusters is None else min(max(1, n_clusters), len(texts))
    if k < 2:
        return [{"label": 0, "indices": list(range(len(texts)))}]
    try:
        km = KMeans(n_clusters=k, n_init=10, random_state=0).fit(matrix)
    except ValueError:
        return []
    groups = {}
    for index, label in enumerate(km.labels_):
        groups.setdefault(int(label), []).append(index)
    return [{"label": label, "indices": indexes} for label, indexes in
            sorted(groups.items(), key=lambda item: -len(item[1]))]