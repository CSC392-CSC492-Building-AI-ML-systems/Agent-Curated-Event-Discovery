import TagLink from "./TagLink";
import CalendarEventButton from "./CalendarEventButton";
import { formatEventDate } from "../utils/eventDate";
import React, { useEffect, useRef } from "react";
import type { EventideEvent } from "../interfaces/interfaces";
import { useNavigate } from "react-router-dom";
import closeIcon from "../assets/images/close-icon.svg";
import SaveIcon from '../assets/images/save-icon.svg?react';
import SaveIconFilled from '../assets/images/save-icon-filled.svg?react';

export default function EventDetails({
  event,
  saved,
  onSave,
  onReject,
  onClose,
  popup = true,
  compact,
}: {
  event: EventideEvent;
  saved: boolean;
  onSave: (id: number) => void;
  // Only recommended events pass this, so the reject button stays off other events.
  onReject?: (id: number) => void;
  onClose: () => void;
  popup?: boolean;
  style?: React.CSSProperties;
  compact?: boolean;
}) {
  console.log(`onClose: ${onClose}`)
  const dialog = useRef<HTMLDialogElement>(null);
  const navigate = useNavigate();
  const navigateToEvent = () => {
      navigate(`/events/${event.id}`, { state: { origin: { path: "/discover" } } });
  };

  const content = (
    <>
      {event.imageUrl && <img src={event.imageUrl} alt="" loading="lazy" />}

      <h2 id="discover-detail-title">{event.title}</h2>

      <p className="event-date">
        {formatEventDate(event.startDate, event.startTimeKnown)} · {event.venue.name || "Location to be announced"}
      </p>

      <p>{event.description}</p>
      <p className="event-page-back"onClick={navigateToEvent}>
        View More Details →
      </p>
      <div className="discover-tags">
        {event.tags.map((tag) => (
          <TagLink key={tag.id} tag={tag} onNavigate={onClose} />
        ))}
      </div>
      <div className="column small-gap">
        <button
          type="button"
          className="pill"
          aria-pressed={saved}
          onClick={() => onSave(event.id)}
          style={{display: "flex", justifyContent: "center", alignItems: "center", gap: "10px"}}
        >
          {saved? <SaveIconFilled height="20px" width="20px"/>: <SaveIcon height="20px" width="20px"/> }<p style={{margin: 0}}>{saved ? "Saved" : "Save event"}</p>
        </button>
        <CalendarEventButton event={event} variant="label" />
        {onReject && (
          <button
            type="button"
            className="pill"
            onClick={() => onReject(event.id)}
          >
            ✕ Reject
          </button>
        )}
      </div>
    </>
  );

  useEffect(() => {
    if (!popup) return;
    const element = dialog.current;
    if (!element) return;
    element.showModal();
    return () => {
      if (element.open) element.close();
    };
  }, [popup]);

  if (!popup) {
    return (
      <div className={`discover-dialog ${compact? "compact": ""}`}>
        {content}
      </div>
    );
  }

  return (
    <dialog
      ref={dialog}
      className="discover-dialog"
      aria-labelledby="discover-detail-title"
      onCancel={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <button
        type="button"
        className="discover-dialog-close"
        aria-label="Close event details"
        onClick={onClose}
      >
        <img className="close-icon" src={closeIcon} alt="" />
      </button>

      {content}
    </dialog>
  );
}
