"""每周反馈回流。只出报告，不自动改 prompt。"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from eva_core.db.protocol import Repository

UTC = ZoneInfo("UTC")
# 周报统计的反馈条数上限。防止反馈堆积后一次统计把内存吃满。
FEEDBACK_REPORT_LIMIT = 5000
REASONS = [
    "价格报错",
    "价格不该报",
    "交期不实",
    "认证说错",
    "语气不当",
    "敬语错误",
    "漏答客户问题",
    "答非所问",
    "太长",
    "CTA 不清",
    "术语翻错",
    "单位换算错",
    "不该自动回复",
    "其他",
]


def rubric_score(text: str, language: str) -> float:
    """结构评分，不是已校准的人工裁判。"""
    score = 3.0
    if language.split("-")[0] and language.split("-")[0] in text.lower() or len(text) > 40:
        score += 0.4
    if any(token in text.lower() for token in ("?", "？", "bitte", "please", "confirma", "确认")):
        score += 0.4
    if len(text.split()) > 20 or len(text) > 80:
        score += 0.3
    return min(5.0, score)


def build_weekly_report(repo: Repository, now: datetime | None = None) -> dict[str, object]:
    """生成周报。

    只依赖 `Repository` 协议（契约 R-01），内存与 Postgres 实现都能跑。
    """
    clock = now or datetime.now(UTC)
    counts: Counter[str] = Counter()
    cross: Counter[tuple[str, str, str]] = Counter()
    # 反馈量可能很大，周报只统计一个周期内的数据，按上限取（契约 R-02）。
    feedback = repo.list_feedback(limit=FEEDBACK_REPORT_LIMIT)
    for item in feedback:
        if item.reject_reason:
            counts[item.reject_reason] += 1
            cross[(item.language, item.intent, item.reject_reason)] += 1
    top = counts.most_common(3)
    added = 0
    for item in feedback:
        if item.action != "edit" or not item.draft_final:
            continue
        score = rubric_score(item.draft_final, item.language)
        if score < 3.5:
            continue
        repo.save_few_shot(
            {
                "language": item.language,
                "intent": item.intent,
                "tier": "B",
                "input_summary": "脱敏摘要",
                "draft_final": item.draft_final,
                "reviewer": item.reviewer,
                "quality_score": score,
                "prompt_version": item.prompt_version,
                "created_at": clock.isoformat(),
            }
        )
        added += 1
    suggestions = []
    for reason, count in top:
        suggestions.append(f"{reason} 出现 {count} 次，建议人工检查对应语种的草稿，不要自动改 prompt。")
    if not top:
        suggestions.append("本周没有驳回理由，无法判断改进方向。")
    return {
        "generated_at": clock.isoformat(),
        "top3": [{"reason": reason, "count": count} for reason, count in top],
        "by_language_intent": [
            {"language": lang, "intent": intent, "reason": reason, "count": count}
            for (lang, intent, reason), count in cross.most_common(10)
        ],
        "few_shot_added": added,
        "suggestions": suggestions,
        "allowed_reasons": REASONS,
    }
