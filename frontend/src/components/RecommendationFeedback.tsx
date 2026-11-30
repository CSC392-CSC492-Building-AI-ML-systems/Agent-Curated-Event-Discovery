import { useEffect, useRef, useState } from "react";
import type { RejectionReason } from "../api/recommendedEvents";
import type { FeedbackEntry } from "../hooks/useRecommendationFeedback";
import "./RecommendationFeedback.css";

const reasons: { value: RejectionReason; label: string }[] = [
  { value: "not_interested", label: "Not interested" },
  { value: "date", label: "Date doesn’t work" },
  { value: "location", label: "Location doesn’t work" },
  { value: "price", label: "Too expensive" },
];

export default function RecommendationFeedback({
  title,
  entry,
  onUndo,
  onReason,
}: {
  title: string;
  entry: FeedbackEntry;
  onUndo: () => void;
  onReason: (reason: RejectionReason) => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    panel.current?.focus();
  }, []);
  const [showReasons, setShowReasons] = useState(false);
  return (
    <div
      ref={panel}
      tabIndex={-1}
      className="recommendation-feedback"
      aria-label={`Feedback for ${title}`}
      aria-busy={entry.pending}
    >
      <p role="status">Recommendation removed.</p>
      <div className="row small-gap">
        <button
          type="button"
          className="pill"
          disabled={entry.pending}
          onClick={onUndo}
        >
          Undo
        </button>
        <button
          type="button"
          className="pill"
          aria-expanded={showReasons}
          onClick={() => setShowReasons((value) => !value)}
        >
          Tell us why
        </button>
      </div>
      {showReasons && (
        <div
          className="recommendation-reasons"
          role="group"
          aria-label="Optional rejection reason"
        >
          {reasons.map((reason) => (
            <button
              key={reason.value}
              type="button"
              className="pill"
              disabled={entry.pending}
              aria-pressed={entry.reason === reason.value}
              onClick={() => onReason(reason.value)}
            >
              {reason.label}
            </button>
          ))}
          {entry.reason && <p role="status">Thanks for your feedback.</p>}
        </div>
      )}
    </div>
  );
}
