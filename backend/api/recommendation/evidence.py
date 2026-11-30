"""Account-scoped facts for explanations; never generated marketing claims."""

from .budget import budget_adjustment, budget_status
from .ranking import supporting_topics


def build_evidence(event: dict, user: dict, availability: str) -> dict:
    """Capture the local signals evaluated for this candidate before scoring."""
    budget = user["preferences"].get("budget")
    return {
        "schema_version": 1,
        "event_id": event["id"],
        "matched_interests": supporting_topics(
            event.get("tags", []), user["selected_interests"]
        ),
        "availability": availability,
        "budget": {
            "status": budget_status(event.get("price"), budget),
            "score_adjustment": budget_adjustment(event.get("price"), budget),
        },
        "temporal_status": event.get("recommendation_status", "unknown"),
        "content": {"score": None, "confidence": None},
        "ranking_path": "unscored",
    }
