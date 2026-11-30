import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { useCalendar } from "../contexts/calendarContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { getRecommendedEvents } from "../api/recommendedEvents";
import { toEventideEvent } from "../api/adapters";
import DiscoverEventCard from "./DiscoverEventCard";
import EventDetails from "./EventDetails";
import RecommendationFeedback from "./RecommendationFeedback";
import useRecommendationRefresh from "../hooks/useRecommendationRefresh";
import useRecommendationFeedback from "../hooks/useRecommendationFeedback";
import filterEvents from "../utils/filterEvents";
import type { EventideEvent, BrowseState } from "../interfaces/interfaces";

type Props = {
  events: EventideEvent[];
  saved: number[];
  onSave: (id: number) => void;
  browse: BrowseState;
  variant?: "strip" | "full";
  limit?: number;
  onMore?: () => void;
};

export default function ForYouSection({
  events,
  saved,
  onSave,
  browse,
  variant = "strip",
  limit = 15,
  onMore,
}: Props) {
  const { session, loading: checkingSession } = useAuth();
  const { preferences, loading, error, retry } = usePreferences();
  const refresh = useRecommendationRefresh(!!preferences?.onboarding_completed);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [recommendationError, setRecommendationError] = useState<string | null>(
    null,
  );
  const calendar = useCalendar();
  const calendarIds = new Set(calendar.events.map((event) => event.id));
  const token = session?.access_token;
  const feedback = useRecommendationFeedback();
  const [results, setResults] = useState<{
    token?: string;
    events: EventideEvent[];
  }>({ events: [] });
  const recommended = results.token === token ? results.events : [];
  const [selected, setSelected] = useState<EventideEvent | null>(null);
  useEffect(() => {
    // No one logged in
    if (!token) {
      setResults({ events: [] });
      return;
    }
    setRecommendationError(null);
    const eventsDict: Map<number, EventideEvent> = new Map();
    for (const event of events) {
      eventsDict.set(event.id, event);
    }
    const controller = new AbortController();
    void getRecommendedEvents(token, { signal: controller.signal })
      .then((eventsRecommended) => {
        // load the recommended events
        const recommended = eventsRecommended.map(toEventideEvent);
        const recommendedMerged: EventideEvent[] = []; //recommended events merged with events from the DiscoverPage.tsx
        for (const event of recommended) {
          const existingEvent = eventsDict?.get(event.id);

          if (existingEvent) {
            recommendedMerged.push({
              ...existingEvent,
              ...event,
              saves: existingEvent.saves,
            });
          } else {
            recommendedMerged.push(event);
          }
        }
        if (!controller.signal.aborted)
          setResults({ token, events: recommendedMerged });
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setRecommendationError(
            "Unable to load the latest recommendations. Please retry.",
          );
      });

    return () => controller.abort();
  }, [token, events, calendar.events, refresh.completedVersion, loadAttempt]);

  function onReject(id: number) {
    setSelected(null);
    void feedback.reject(id);
  }

  const renderRec = (event: EventideEvent) => {
    const entry = feedback.entries[event.id];
    return (
      <div key={event.id} className="recommendation-slot">
        <div
          className={entry ? "recommendation-slot-hidden" : undefined}
          aria-hidden={entry ? true : undefined}
          inert={!!entry}
        >
          <DiscoverEventCard
            event={event}
            saved={saved.includes(event.id)}
            onSave={onSave}
            onOpen={setSelected}
            onReject={onReject}
            isRecommended
            redirect
          />
        </div>
        {entry && (
          <RecommendationFeedback
            title={event.title}
            entry={entry}
            onUndo={() => {
              void feedback.undo(event.id);
            }}
            onReason={(reason) => {
              void feedback.setReason(event.id, reason);
            }}
          />
        )}
      </div>
    );
  };

  const visibleRecs = filterEvents(
    recommended.filter((event) => !calendarIds.has(event.id)),
    browse,
    Date.now(),
    {
      preserveOrder: true,
      includeOngoing: true,
    },
  );

  if (checkingSession || !session) return null;
  return (
    <>
      <section aria-labelledby="discover-for-you">
        <h2 id="discover-for-you">
          For You <span>✦ Curated events</span>
        </h2>
        {refresh.updating && <p role="status">Updating recommendations…</p>}
        {refresh.error && (
          <div role="alert">
            <p>{refresh.error}</p>
            <button type="button" className="pill" onClick={refresh.retry}>
              Retry recommendations
            </button>
          </div>
        )}
        {recommendationError && (
          <div role="alert">
            <p>{recommendationError}</p>
            <button
              type="button"
              className="pill"
              onClick={() => setLoadAttempt((value) => value + 1)}
            >
              Retry loading recommendations
            </button>
          </div>
        )}
        {feedback.error && (
          <p role="alert" className="recommendation-feedback-error">
            {feedback.error}
          </p>
        )}
        {error ? (
          <div className="discover-empty" role="alert">
            <p>Unable to load your preferences. {error}</p>
            <button className="pill" onClick={retry}>
              Retry
            </button>
          </div>
        ) : loading && !preferences ? (
          <p className="discover-empty" role="status">
            Loading your preferences…
          </p>
        ) : preferences?.onboarding_completed ? (
          visibleRecs.length ? (
            variant === "full" ? (
              <div className="discover-list">{visibleRecs.map(renderRec)}</div>
            ) : (
              <div className="discover-strip">
                {visibleRecs.slice(0, limit).map(renderRec)}
                {visibleRecs.length > limit && onMore && (
                  <button
                    type="button"
                    className="discover-more"
                    onClick={onMore}
                  >
                    → More
                  </button>
                )}
              </div>
            )
          ) : (
            <div className="discover-empty">
              <p>No matching recommendations are available right now.</p>
              <Link className="pill" to="/onboarding">
                Edit preferences
              </Link>
            </div>
          )
        ) : (
          <div className="discover-empty">
            <p>Complete the onboarding for personalized recommendations.</p>
            <Link className="pill" to="/onboarding">
              Start
            </Link>
          </div>
        )}
      </section>
      {selected && (
        <EventDetails
          event={selected}
          saved={saved.includes(selected.id)}
          onSave={onSave}
          onReject={onReject}
          onClose={() => setSelected(null)}
        />
      )}
    </>
  );
}
