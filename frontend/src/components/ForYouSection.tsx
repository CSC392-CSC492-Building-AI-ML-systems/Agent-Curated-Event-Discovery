import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import {
  getRecommendedEvents,
  rejectRecommendedEvent,
} from "../api/recommendedEvents";
import { toEventideEvent } from "../api/adapters";
import DiscoverEventCard from "./DiscoverEventCard";
import EventDetails from "./EventDetails";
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
  const token = session?.access_token;
  const [recommended, setRecommended] = useState<(EventideEvent)[]>([]);
  const [selected, setSelected] = useState<EventideEvent | null>(null);
  useEffect(() => {
    // No one logged in
    if (!token) {
      setRecommended([]);
      return;
    }
    const eventsDict: Map<number, EventideEvent> = new Map();
    for (const event of events){
      eventsDict.set(event.id, event)
    }
    const controller = new AbortController();
    void getRecommendedEvents(token, { signal: controller.signal })
      .then((eventsRecommended) => {
        // load the recommended events
        const recommended = eventsRecommended.map(toEventideEvent);
        const recommendedMerged: (EventideEvent)[] = []; //recommended events merged with events from the DiscoverPage.tsx
        for (const event of recommended){
          const existingEvent = eventsDict?.get(event.id);
          
          if (existingEvent){
            existingEvent.recommendedReason = event.recommendedReason
            existingEvent.recommendedReasonDetail = event.recommendedReasonDetail
            existingEvent.recommendation = event.recommendation
            recommendedMerged.push(existingEvent);
          }else{
            recommendedMerged.push(event);
          }
        } 
        if (!controller.signal.aborted) setRecommended(recommendedMerged);
      })
      .catch(() => {
        // Failed load leaves the section empty
      });

    return () => controller.abort();
  }, [token, events]);

  function onReject(id: number) {
    if (!token) return;
    // The rejection is done instantly upon button click
    setRecommended((current) => current.filter((event) => event.id !== id));
    setSelected(null);
    void rejectRecommendedEvent(id, token).catch(() => {});
  }

  const renderRec = (event: EventideEvent) => (
    <DiscoverEventCard
      key={event.id}
      event={event}
      saved={saved.includes(event.id)}
      onSave={onSave}
      onOpen={setSelected}
      onReject={onReject}
      isRecommended={true}
      redirect={true}
    />
  );

  const visibleRecs = filterEvents(recommended, browse);

  if (checkingSession || !session) {
    return <div className="discover-empty">
            <p>
              Create an account or login to get personalized recommendations.
            </p>
            <Link className="pill" to="/signup">
              Create account
            </Link>
          </div>;
  }
  return (
    <>
    <section aria-labelledby="discover-for-you">
      <h2 id="discover-for-you">
        For You <span>✦ Curated events</span>
      </h2>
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
            <p>
              Your preferences are saved. Click around and save some events to help us learn your tastes and recommend events.
            </p>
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
