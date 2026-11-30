import { useEffect, useRef, useState } from "react";
import { useAuth } from "../contexts/AuthContext";
import {
  rejectRecommendedEvent,
  undoRecommendedRejection,
} from "../api/recommendedEvents";
import type { RejectionReason } from "../api/recommendedEvents";

export type FeedbackEntry = {
  pending: boolean;
  reason: RejectionReason | null;
};
type State = {
  owner: string | undefined;
  entries: Record<number, FeedbackEntry>;
  error: string;
};

/** Serialise each card's mutations and keep feedback scoped to the active account. */
export default function useRecommendationFeedback() {
  const { session } = useAuth();
  const owner = session?.user.id;
  const [state, setState] = useState<State>({ owner, entries: {}, error: "" });
  const requests = useRef(new Map<string, AbortController>());
  const entries = state.owner === owner ? state.entries : {};

  useEffect(() => {
    const active = requests.current;
    return () => {
      active.forEach((controller) => controller.abort());
      active.clear();
    };
  }, [owner]);

  async function mutate(
    id: number,
    action: "reject" | "undo" | "reason",
    reason?: RejectionReason,
  ) {
    if (!owner || !session?.access_token) return;
    const key = `${owner}/${id}`;
    if (requests.current.has(key)) return;
    const previous = entries[id];
    if (action !== "reject" && !previous) return;
    const controller = new AbortController();
    requests.current.set(key, controller);
    setState((current) => ({
      owner,
      error: "",
      entries: {
        ...(current.owner === owner ? current.entries : {}),
        [id]: { reason: previous?.reason ?? null, pending: true },
      },
    }));
    try {
      const response =
        action === "undo"
          ? await undoRecommendedRejection(id, session.access_token, {
              signal: controller.signal,
            })
          : await rejectRecommendedEvent(
              id,
              session.access_token,
              { signal: controller.signal },
              reason,
            );
      if (controller.signal.aborted) return;
      setState((current) => {
        if (current.owner !== owner) return current;
        const next = { ...current.entries };
        if (action === "undo") delete next[id];
        else next[id] = { reason: response.reason ?? null, pending: false };
        return { ...current, entries: next };
      });
    } catch {
      if (controller.signal.aborted) return;
      setState((current) => {
        if (current.owner !== owner) return current;
        const next = { ...current.entries };
        if (previous) next[id] = { ...previous, pending: false };
        else delete next[id];
        return {
          ...current,
          entries: next,
          error:
            action === "reject"
              ? "Unable to remove recommendation. Please try again."
              : action === "undo"
                ? "Unable to restore recommendation. Please retry Undo."
                : "Unable to save feedback. Please try again.",
        };
      });
    } finally {
      if (requests.current.get(key) === controller)
        requests.current.delete(key);
    }
  }

  return {
    entries,
    error: state.owner === owner ? state.error : "",
    reject: (id: number) => mutate(id, "reject"),
    undo: (id: number) => mutate(id, "undo"),
    setReason: (id: number, reason: RejectionReason) =>
      mutate(id, "reason", reason),
  };
}
