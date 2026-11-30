// Facts captured with a recommendation, separate from generated explanation text.
export interface RecommendationEvidence {
  schema_version: 1;
  event_id: number;
  matched_interests: string[];
  availability: "fits" | "unknown" | "conflicts" | "no_preference";
  budget: {
    status: "no_preference" | "unknown_price" | "invalid_price" | "within_budget" | "above_budget";
    score_adjustment: number;
  };
  temporal_status: "upcoming" | "ongoing" | "unknown";
  content: { score: number | null; confidence: number | null };
  ranking_path:
    | "confident_match"
    | "supported_borderline"
    | "uncertain_fallback"
    | "retrieval_fallback_no_matches"
    | "retrieval_fallback_scoring_failure";
}
