"""Small independent Jev questions with strict event-to-answer routing."""

from collections.abc import Mapping

from typesafe_sdk import Score

from .payload import compact_event
from .ranking import judgment_status

BATCH_SIZE = 3
SCORING_VERSION = "independent-batches-v1"
TARGET_INSTRUCTIONS = (
    "For user, evaluate only events.e{event_id}. "
    "Judge it independently of the other events. "
)


def cache_contract(question: dict, batch_size: int) -> dict:
    """Separate batched judgments from old scores without keying on companions."""
    return {
        "rubric": question,
        "scoring_version": SCORING_VERSION,
        "batch_size": batch_size,
        "target_instructions": TARGET_INSTRUCTIONS,
    }


def build_request(
    user: dict, events: list[dict], question: dict
) -> tuple[dict, dict, dict]:
    """Share the profile and explicitly identify each question's target event."""
    if not events or len(events) > BATCH_SIZE:
        raise ValueError("Expected one to three events")
    if len({event["id"] for event in events}) != len(events):
        raise ValueError("Duplicate event IDs")
    if len(events) == 1:
        event = events[0]
        return (
            {"user": user, "event": compact_event(event)},
            {"event_attendance": Score(**question)},
            {"event_attendance": event["id"]},
        )
    targets = {f"e{event['id']}": event["id"] for event in events}
    return (
        {
            "user": user,
            "events": {f"e{event['id']}": compact_event(event) for event in events},
        },
        {
            key: Score(
                **{
                    **question,
                    "instructions": TARGET_INSTRUCTIONS.format(event_id=event_id)
                    + question["instructions"],
                }
            )
            for key, event_id in targets.items()
        },
        targets,
    )


def parse_answers(
    response: object, targets: dict[str, int]
) -> dict[int, tuple[float, float]]:
    """Validate the entire response before returning any batch judgments."""
    answers = getattr(response, "answers", None)
    if not isinstance(answers, Mapping) or set(answers) != set(targets):
        raise ValueError("Jev answer IDs do not match requested events")
    judgments = {}
    for key, event_id in targets.items():
        answer = answers[key]
        score, confidence = float(answer.score), float(answer.confidence)
        judgment_status(score, confidence)
        judgments[event_id] = (score, confidence)
    return judgments
