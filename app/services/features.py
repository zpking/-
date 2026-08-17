"""用户画像：仅基于本地已收录评论的可验证行为特征。

只展示可验证的行为属性（样本量、活跃时段、关键词、情绪分布、平均长度），
不推断真实身份、联系方式、精确位置等敏感信息。
"""
from collections import Counter

import jieba

from app.models import Comment

_STOP = set("的了是在我有你他她就都不也这那和与及或一个什么怎么为什么因为所以但是然而如果那么等等很还就都".replace(" ", ""))

_POS = {"好", "棒", "喜欢", "推荐", "值", "香", "支持", "赞", "厉害", "优秀", "买", "冲", "种草", "清晰", "专业", "爱", "性价比高"}
_NEG = {"差", "失望", "坑", "垃圾", "不值", "贵", "后悔", "劝退", "翻车", "水", "烂", "黑", "劝", "智商税"}


def _keywords(texts, top=10):
    counter = Counter()
    for t in texts:
        for w in jieba.lcut(t):
            w = w.strip()
            if len(w) < 2 or w in _STOP or w.isdigit():
                continue
            counter[w] += 1
    return [{"word": w, "count": c} for w, c in counter.most_common(top)]


def _sentiment(text):
    toks = jieba.lcut(text or "")
    pos = sum(1 for w in toks if w in _POS)
    neg = sum(1 for w in toks if w in _NEG)
    if pos > neg:
        return "positive"
    if neg > pos:
        return "negative"
    return "neutral"


_FACTIONS = [
    ("liberal", "自由派", ["目田", "自由", "小政府", "市场化", "私有化", "宪政", "民主", "法治", "人权", "言论自由", "权力制衡", "减税", "私有"]),
    ("establishment", "建制派", ["拥护", "体制", "大局", "稳定压倒", "制度优势", "集中力量", "官方", "统一领导", "正能量", "听党", "跟党走", "感恩"]),
    ("nationalist", "民族主义", ["爱国", "祖国", "中华", "民族复兴", "强国", "抵制", "崇洋媚外", "小粉红", "自干五", "战狼", "洋垃圾", "汉奸"]),
    ("left", "左派", ["公平", "分配", "贫富", "资本", "剥削", "996", "打工人", "无产阶级", "工人", "劳动者", "共同富裕", "分蛋糕", "阶级", "垄断"]),
    ("right", "右派", ["传统", "秩序", "权威", "道德", "祖宗", "精英", "优胜劣汰", "丛林", "强者", "自由市场", "个人奋斗"]),
    ("pessimist", "悲观派", ["没救了", "完蛋", "绝望", "麻木", "躺平", "摆烂", "输麻", "蚌埠", "重开", "下辈子", "无所谓", "烂透", "润"]),
]

_FACTION_LABEL = {key: label for key, label, _kws in _FACTIONS}


def _faction(text):
    text = text or ""
    best_key, best_score = "neutral", 0
    for key, _label, kws in _FACTIONS:
        score = sum(1 for kw in kws if kw in text)
        if score > best_score:
            best_key, best_score = key, score
    return best_key


def _faction_label(text):
    return _FACTION_LABEL.get(_faction(text), "无倾向")


def _faction_dist(texts):
    return dict(Counter(_faction_label(t) for t in texts))


def compute_user_features(db, user_id):
    comments = db.query(Comment).filter(Comment.user_id == user_id, Comment.status == "active").all()
    texts = [c.content for c in comments if c.content]
    hours = Counter()
    senti = Counter()
    factions = Counter()
    for c in comments:
        if c.publish_time:
            hours[c.publish_time.hour] += 1
        senti[_sentiment(c.content)] += 1
        factions[_faction_label(c.content)] += 1

    total = max(1, len(texts))
    avg_len = sum(len(t) for t in texts) / total
    return {
        "sample_count": len(comments),
        "top_keywords": _keywords(texts),
        "active_hours": sorted([{"hour": h, "count": c} for h, c in hours.items()], key=lambda x: -x["count"]),
        "sentiment_dist": dict(senti),
        "faction_dist": dict(factions),
        "faction": factions.most_common(1)[0][0] if factions else "无倾向",
        "avg_length": round(avg_len, 1),
    }
