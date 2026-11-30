"""Pure ranking policy shared by generation and offline benchmark replay."""

import math

CONFIDENCE_FLOOR = 0.5
MATCH_FLOOR = 1.8
BORDERLINE_FLOOR = 1.5
# These attributes do not establish a subject preference on their own.
NON_TOPIC_TAGS = frozenset({"free", "student", "students", "18+"})


def supporting_topics(tags: list[str], selected_interests: list[str]) -> list[str]:
    """Find selected topic matches, excluding broad price/audience attributes."""
    selected = {name.strip().casefold() for name in selected_interests} - NON_TOPIC_TAGS
    return sorted({tag.strip() for tag in tags if tag.strip().casefold() in selected})


def judgment_status(
    score: float,
    confidence: float,
    *,
    confidence_floor: float = CONFIDENCE_FLOOR,
    match_floor: float = MATCH_FLOOR,
    supported: bool = False,
    borderline_floor: float = BORDERLINE_FLOOR,
) -> str:
    """Validate a judgment and identify its path through the ranking policy."""
    if not math.isfinite(score) or not 0 <= score <= 4:
        raise ValueError("Invalid event score")
    if not math.isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError("Invalid confidence")
    # Apply on both sides of the confidence cutoff to avoid another 0.49/0.50 cliff.
    if supported and borderline_floor <= score < match_floor:
        return "supported_borderline"
    if confidence < confidence_floor:
        return "uncertain_fallback"
    return "confident_match" if score >= match_floor else "confident_low_match"


def order_candidates(
    candidate_ids: list[int],
    judgments: dict[int, tuple[float, float]],
    limit: int,
    *,
    confidence_floor: float = CONFIDENCE_FLOOR,
    match_floor: float = MATCH_FLOOR,
    priorities: dict[int, int] | None = None,
    supported_ids: set[int] | None = None,
    borderline_floor: float = BORDERLINE_FLOOR,
    score_adjustments: dict[int, float] | None = None,
) -> list[int]:
    """Order matches before fallbacks within each optional availability tier."""
    if limit < 1 or len(set(candidate_ids)) != len(candidate_ids):
        raise ValueError("A positive limit and unique candidates are required")
    supported_ids = supported_ids or set()
    score_adjustments = score_adjustments or {}
    if any(not math.isfinite(value) for value in score_adjustments.values()):
        raise ValueError("Score adjustments must be finite")
    matches, borderline, fallback = [], [], []
    for position, event_id in enumerate(candidate_ids):
        if event_id not in judgments:
            fallback.append(event_id)
            continue
        score, confidence = judgments[event_id]
        status = judgment_status(
            score,
            confidence,
            confidence_floor=confidence_floor,
            match_floor=match_floor,
            supported=event_id in supported_ids,
            borderline_floor=borderline_floor,
        )
        if status == "uncertain_fallback":
            fallback.append(event_id)
        elif status == "confident_match":
            matches.append(
                (event_id, score + score_adjustments.get(event_id, 0), position)
            )
        elif status == "supported_borderline":
            borderline.append(
                (event_id, score + score_adjustments.get(event_id, 0), position)
            )
    matches.sort(key=lambda item: (-item[1], item[2]))
    borderline.sort(key=lambda item: (-item[1], item[2]))
    ordered = [event_id for event_id, _, _ in matches + borderline] + fallback
    if priorities:
        ordered.sort(key=lambda event_id: priorities.get(event_id, 0))
    return ordered[:limit]
