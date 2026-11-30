import { requestJson } from "./client";
import type { ApiEvent, RequestOptions } from "./types";

export type RejectionReason = "not_interested" | "date" | "location" | "price";
type FeedbackResponse = {
  event_id: number;
  rejected: boolean;
  reason: RejectionReason | null;
};

export function getRecommendedEvents(
  accessToken: string,
  options: RequestOptions = {},
) {
  return requestJson<ApiEvent[]>("/users/me/recommended-events", {
    ...options,
    accessToken,
  });
}

export function rejectRecommendedEvent(
  eventId: number,
  accessToken: string,
  options: RequestOptions = {},
  reason?: RejectionReason,
) {
  return requestJson<FeedbackResponse>(
    `/users/me/recommended-events/${eventId}/rejected`,
    {
      ...options,
      method: "PUT",
      accessToken,
      ...(reason === undefined ? {} : { body: { reason } }),
    },
  );
}

export function undoRecommendedRejection(
  eventId: number,
  accessToken: string,
  options: RequestOptions = {},
) {
  return requestJson<FeedbackResponse>(
    `/users/me/recommended-events/${eventId}/rejected`,
    { ...options, method: "DELETE", accessToken },
  );
}

export type RefreshStatus = {
  status: "idle" | "updating" | "failed";
  requested_version: number;
  completed_version: number;
  error: string | null;
};

export function getRecommendationRefresh(
  accessToken: string,
  options: RequestOptions = {},
) {
  return requestJson<RefreshStatus>("/users/me/recommendation-refresh", {
    ...options,
    accessToken,
  });
}

export function retryRecommendationRefresh(
  accessToken: string,
  options: RequestOptions = {},
) {
  return requestJson<RefreshStatus>("/users/me/recommendation-refresh", {
    ...options,
    accessToken,
    method: "POST",
  });
}
