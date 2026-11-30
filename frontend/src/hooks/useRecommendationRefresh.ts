import { useEffect, useRef, useState } from "react";
import {
  getRecommendationRefresh,
  retryRecommendationRefresh,
} from "../api/recommendedEvents";
import type { RefreshStatus } from "../api/recommendedEvents";
import { useAuth } from "../contexts/AuthContext";

/** Poll only pending work; reads and visits never request paid generation. */
export default function useRecommendationRefresh(enabled: boolean) {
  const { session } = useAuth();
  const owner = session?.user.id;
  const token = session?.access_token;
  const [state, setState] = useState<{
    owner?: string;
    status: RefreshStatus | null;
    error: string | null;
  }>({ status: null, error: null });
  const [attempt, setAttempt] = useState(0);
  const retryRequested = useRef<string | undefined>(undefined);

  useEffect(() => {
    if (!enabled || !owner || !token) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const retry = retryRequested.current === owner;
    retryRequested.current = undefined;
    async function poll(first = false) {
      try {
        const status = await (
          first && retry ? retryRecommendationRefresh : getRecommendationRefresh
        )(token!, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setState({ owner, status, error: null });
        if (status.status === "updating")
          timer = setTimeout(() => {
            void poll();
          }, 2000);
      } catch {
        if (!controller.signal.aborted)
          setState((current) => ({
            owner,
            status: current.owner === owner ? current.status : null,
            error: "Unable to check recommendation updates. Please retry.",
          }));
      }
    }
    void poll(true);
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [owner, token, enabled, attempt]);

  useEffect(() => {
    if (!enabled || !owner) return;
    const checkOnFocus = () => setAttempt((value) => value + 1);
    window.addEventListener("focus", checkOnFocus);
    return () => window.removeEventListener("focus", checkOnFocus);
  }, [enabled, owner]);

  const current = enabled && state.owner === owner ? state : null;
  return {
    updating: current?.status?.status === "updating" && !current.error,
    completedVersion: current?.status?.completed_version ?? 0,
    error: current?.error ?? current?.status?.error,
    retry: () => {
      retryRequested.current = owner;
      setAttempt((value) => value + 1);
    },
  };
}
