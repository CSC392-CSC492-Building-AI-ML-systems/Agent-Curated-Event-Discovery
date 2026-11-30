"""Opt-in local ranking reports; never record credentials or complete user payloads."""

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .batching import BATCH_SIZE, SCORING_VERSION
from .budget import BUDGET_ADJUSTMENT_WEIGHT
from .ranking import BORDERLINE_FLOOR, CONFIDENCE_FLOOR, MATCH_FLOOR

MODEL = "jev-latest"
PROMPT_VERSION = "interest-rubric-related-evidence-v4"


def new_report() -> dict:
    """Create metadata without account identity, raw history, or credentials."""
    return {
        "schema_version": 2,
        "created_at": datetime.now(UTC).isoformat(),
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "scoring_version": SCORING_VERSION,
        "batch_size": BATCH_SIZE,
        "batches": [],
        "ranking_policy_version": "availability-series-temporal-borderline-budget-v2",
        "budget_adjustment_weight": BUDGET_ADJUSTMENT_WEIGHT,
        "confidence_floor": CONFIDENCE_FLOOR,
        "match_floor": MATCH_FLOOR,
        "borderline_floor": BORDERLINE_FLOOR,
        "timezone": "America/Toronto",
        "status": "started",
        "requests_attempted": 0,
        "responses_received": 0,
        "cache": {"enabled": True, "hits": 0, "misses": 0},
        "usage": {
            "input_tokens": None,
            "output_tokens": None,
            "input_tokens_responses": 0,
            "output_tokens_responses": 0,
            "complete": False,
        },
        "candidates": [],
        "final_order": None,
    }


def record_response_usage(report: dict, response: object) -> dict:
    """Sum SDK-reported counts, keeping unavailable counts distinct from zero."""
    report["responses_received"] += 1
    usage = getattr(response, "usage", None)
    counts = {}
    for field in ("input_tokens", "output_tokens"):
        value = getattr(usage, field, None)
        # Older SDKs may omit usage; invalid counters must not break ranking.
        value = value if type(value) is int and value >= 0 else None
        counts[field] = value
        if value is not None:
            report["usage"][field] = (report["usage"][field] or 0) + value
            report["usage"][f"{field}_responses"] += 1
    report["usage"]["complete"] = all(
        report["usage"][f"{field}_responses"] == report["requests_attempted"]
        for field in counts
    )
    return counts


def write_report(path: Path, report: dict) -> None:
    """Atomically replace a report using a file readable only by its owner."""
    payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as output:
            temporary = output.name
            output.write(payload)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
