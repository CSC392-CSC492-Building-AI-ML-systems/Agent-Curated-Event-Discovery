import { Link } from "react-router-dom";
import DiscoverEventCard from "../../components/DiscoverEventCard";
import type { EventideEvent } from "../../interfaces/interfaces";
import { useEffect, useState } from "react";
import EventDetails from "../../components/EventDetails";
import SaveIcon from '../../assets/images/save-icon.svg?react';

type SavesPageProps = {
    events: EventideEvent[]; //my saved events\
    saved: number[];
    onSave: (id: number) => void;
}
function SavesPage({events, saved, onSave}: SavesPageProps){
    const [selected, setSelected] = useState<EventideEvent | null>(null);
    const [upcoming, setUpcoming] = useState<EventideEvent[]>([])
    const [past, setPast] = useState<EventideEvent[]>([])
    const [savedEvents, setSavedEvents] = useState<EventideEvent[]>([])
    const [view, setView] = useState<"upcoming"|"past">("upcoming");
    useEffect(()=>{
      const mine = events
      .filter((event) => saved.includes(event.id))
      .sort((a, b) => {
        const dateA = Date.parse(a.startDate || "");
        const dateB = Date.parse(b.startDate || "");

        return (
          (Number.isNaN(dateA) ? Infinity : dateA) -
          (Number.isNaN(dateB) ? Infinity : dateB)
        );
      });
      setSavedEvents(mine);
    }, [events, saved])

    useEffect(()=>{
      const today =  new Date().toISOString().split("T")[0];
      const newUpcoming = savedEvents
      .filter((event) => !event.startDate || event.startDate >= today)
      setUpcoming(newUpcoming);
      const newPast = savedEvents
      .filter((event) => event.startDate && event.startDate < today)
      setPast(newPast);
    }, [savedEvents])
    const mine = view === "upcoming"? upcoming: past;
    return <>{(!savedEvents.length ? 
            (
            <section className="discover-empty your-events-empty">
                <h2>Your Events</h2>
                <p style={{display: "inline"}}>Nothing saved yet. Tap </p><SaveIcon style={{display: "inline", verticalAlign: "middle"}} width="15px" height="15px"/><p style={{display: "inline"}}> on any event in Discover to keep it here.</p>
                <Link style={{display: "flex", width: "fit-content", justifySelf:"center"}} className="pill" to="/"> Discover events </Link>
            </section>
            ):
            <section aria-labelledby="your-events-list-title">
                <div className="discover-section-heading">
                  <div className="row med-gap saved-view-buttons">
                    <div style={{left: view === "upcoming"? '2px': 'calc(50%)', width: 'calc(50% - 2px)'}}/>
                    <button onClick={()=>{setView('upcoming')}}>Upcoming</button>
                    <button onClick={()=>{setView('past')}}>Past</button>
                  </div>
                  <span role="status">
                    {mine.length} saved {mine.length === 1 ? "event" : "events"}
                  </span>
                </div>
                {mine.length? <div className="discover-list">
                  {mine.map((event: EventideEvent) => (
                    <DiscoverEventCard
                      key={event.id}
                      event={event}
                      saved
                      onSave={onSave}
                      onOpen={setSelected}
                      redirect={false}
                    />
                  ))}
                </div>:
                <section className="discover-empty your-events-empty">
                    <p style={{display: "inline"}}>No {view} events.</p>
                </section>
                }
            </section>
            )}
            
            {selected && (
            <EventDetails
                event={selected}
                saved={saved.includes(selected.id)}
                onSave={onSave}
                onClose={() => setSelected(null)}
            />
            )}
        </>
}

export default SavesPage;