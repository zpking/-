"""Video heat scoring from metric snapshots.

The score is deliberately explainable and bounded to 0..100. Missing history is
handled as zero growth so a newly imported video is not promoted accidentally.
"""
from datetime import datetime, timedelta

from sqlalchemy import desc

from app.models import VideoMetric


def _growth(current, previous):
    if previous is None:
        return 0.0
    if previous <= 0:
        return 1.0 if current > 0 else 0.0
    return max(0.0, min(1.0, (current - previous) / previous))


def calculate_heat(db, video, now=None):
    now = now or datetime.utcnow()
    metrics = (
        db.query(VideoMetric)
        .filter(VideoMetric.video_id == video.id)
        .order_by(desc(VideoMetric.recorded_at))
        .limit(2)
        .all()
    )
    latest = metrics[0] if metrics else None
    previous = metrics[1] if len(metrics) > 1 else None
    if latest is None:
        return 0.0, "B"

    comment_growth = _growth(latest.comment_count, previous.comment_count if previous else None)
    like_growth = _growth(latest.like_count, previous.like_count if previous else None)
    recent_comments = latest.comment_count
    if previous and latest.recorded_at and previous.recorded_at:
        elapsed = max((latest.recorded_at - previous.recorded_at).total_seconds() / 3600, 1 / 60)
        recent_comments = latest.comment_count / elapsed
    recent_activity = min(1.0, recent_comments / 20.0)
    interactions = latest.like_count + latest.comment_count * 3 + latest.share_count * 5 + latest.collect_count * 2
    total_interaction = min(1.0, interactions / 1_000_000)
    age_days = max((now - (video.publish_time or now)).total_seconds() / 86400, 0)
    freshness = max(0.0, min(1.0, 1.0 - age_days / 30.0))

    score = 100 * (
        comment_growth * 0.35
        + like_growth * 0.25
        + recent_activity * 0.20
        + total_interaction * 0.10
        + freshness * 0.10
    )
    tier = "S" if score >= 75 else "A" if score >= 50 else "B" if score >= 25 else "C"
    return round(score, 2), tier


def refresh_video_heat(db, video):
    score, tier = calculate_heat(db, video)
    video.heat_score = score
    video.priority_tier = tier
    return score, tier