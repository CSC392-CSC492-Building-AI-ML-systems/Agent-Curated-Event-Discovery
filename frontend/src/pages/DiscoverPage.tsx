import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import TagLink from "../components/TagLink";
import { Header } from "../components/NavBar";
import SearchBar from "../components/SearchBar";
import DiscoverEventCard from "../components/DiscoverEventCard";
import EventDetails from "../components/EventDetails";
import EventRequestState from "../components/EventRequestState";
import ForYouSection from "../components/ForYouSection";
import type { EventideEvent, EventPageProps } from "../interfaces/interfaces";
import "./DiscoverPage.css";
import filterEvents from "../utils/filterEvents";
import { useSearchTracking } from "../hooks/useSearchTracking";
import { INITIAL_FILTERS, MAX_PRICE, MIN_PRICE } from "../interfaces/constants";

const TRENDING_COUNT = 25;  // Change to modify the maximum number of trending events displayed
const STRIP_LIMIT = 15;  // 15 events displayed before "-> More" button

type DiscoverTab = "overview" | "trending" | "foryou" | "all";

const handlePosition = (value: number, maxPrice: number) => {
  const pct = (value - MIN_PRICE) / (maxPrice - MIN_PRICE);
  return `calc(${pct * 100}% + ${(0.5 - pct) * 18}px)`;
};

export default function DiscoverPage({
  events,
  saved,
  onSave,
  followed,
  browse,
  setBrowse,
  loading,
  error,
  retry,
}: EventPageProps) {
  
  const { search, range, sort, tags } = browse;
  const location = useLocation();
  const [tempMin, setTempMin] = useState(MIN_PRICE)
  const [tempMax, setTempMax] = useState(MAX_PRICE)
  const [maxPrice, setMaxPrice] = useState(MAX_PRICE)
  const [selected, setSelected] = useState<EventideEvent | null>(null);
  const [tab, setTab] = useState<DiscoverTab>("overview");
  const [now] = useState(() => Date.now());
  const tagsRef = useRef<HTMLDetailsElement>(null);

  /* Close the dropdown if the user clicks outside the toggle */
  useEffect(() => {
    const closeOnOutside = (event: PointerEvent) => {
      if (tagsRef.current && !tagsRef.current.contains(event.target as Node)) {
        tagsRef.current.open = false;
      }
    };
    document.addEventListener("pointerdown", closeOnOutside);
    return () => document.removeEventListener("pointerdown", closeOnOutside);
  }, []);
  const { track } = useSearchTracking(search);

  useEffect(() => {
    let updatedMaxPrice = 0;
    if (events.length > 0){
      for (const event of events){
        if (event.price && event.price > updatedMaxPrice){
          updatedMaxPrice = event.price;
        }
      }
      setMaxPrice(updatedMaxPrice);
      setTempMax(updatedMaxPrice)
    }
  }, [events]);

  useEffect(() => {
    const frame = requestAnimationFrame(() =>
      window.scrollTo(0, location.state?.returnScroll || 0),
    );

    return () => cancelAnimationFrame(frame);
  }, [location.key, location.state]);

  const allTags = [
    ...new Map(
      events.flatMap((event) => event.tags).map((tag) => [tag.id, tag]),
    ).values(),
  ].sort((a, b) => a.name.localeCompare(b.name));

  const query = search.trim().toLowerCase();

  const visible = filterEvents(events, browse, now);

  const trending = visible
    .filter(
      (event) =>
        event.saves >= 1 &&
        (!event.startDate || Date.parse(event.startDate) >= now),
    )
    .sort((a, b) => b.saves - a.saves)
    .slice(0, TRENDING_COUNT);

  const renderCard = (event: EventideEvent, compact = false) => (
    <DiscoverEventCard
      key={event.id}
      event={event}
      compact={compact}
      saved={saved.includes(event.id)}
      onSave={onSave}
      onOpen={setSelected}
      redirect={true}
    />
  );

  const renderStrip = (list: EventideEvent[], more: DiscoverTab) => (
    <div className="discover-strip">
      {list.slice(0, STRIP_LIMIT).map((event) => renderCard(event))}
      {list.length > STRIP_LIMIT && (
        <button
          type="button"
          className="discover-more"
          onClick={() => setTab(more)}
        >
          → More
        </button>
      )}
    </div>
  );

  return (
    <div className="discover-page">
      <div className="discover-wrap">
        <Header savedCount={saved.length} />
        <main className="column small-gap">
          <SearchBar
            search={search}
            setSearch={(search: string) => setBrowse({ ...browse, search })}
            onSearch={() => track(search)}
            placeholder="Search events, topics, places"
          />
          <div className="discover-toolbar">
            <label>
              Dates{" "}
              <select
                value={range}
                onChange={(e) =>
                  setBrowse({ ...browse, range: e.target.value })
                }
              >
                <option value="7">Next 7 days</option>
                <option value="30">Next 30 days</option>
                <option value="all">All upcoming</option>
                <option value="all-dates">All dates</option>
              </select>
            </label>
            <label>
              Sort by{" "}
              <select
                value={sort}
                onChange={(e) => setBrowse({ ...browse, sort: e.target.value })}
              >
                <option value="upcoming">Upcoming</option>
                <option value="title">Title A–Z</option>
              </select>
            </label>

            <details ref={tagsRef} className="discover-tags-dropdown">
              <summary>Tags{tags.length ? ` · ${tags.length}` : ""}</summary>
              <div
                className="discover-tags-menu"
                role="group"
                aria-label="Filter by topic"
              >
                {allTags.map((tag) => {
                  const checked = tags.some((t) => t.id === tag.id);
                  return (
                    <label key={tag.id}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setBrowse((prev) => ({
                            ...prev,
                            tags: checked
                              ? prev.tags.filter((t) => t.id !== tag.id)
                              : [...prev.tags, tag],
                          }))
                        }
                      />
                      #{tag.name}
                    </label>
                  );
                })}
              </div>
            </details>

            <label>
              Price
              <div className="column small-gap" style={{width: "120px"}}>
                <div style={{display: "block"}}>
                  <div className="discover-page-slider-progress">
                    <div className="coloured-progress" style={{ left: `${((tempMin - MIN_PRICE) / (maxPrice - MIN_PRICE)) * 100}%`, right: `${100 - ((tempMax - MIN_PRICE) / (maxPrice - MIN_PRICE)) * 100}%` }}></div>
                  </div>
                  <div className="discover-page-slider-range">
                    <span className="slider-price-label" style={{ left: handlePosition(tempMin, maxPrice) }}>
                      ${tempMin}
                    </span>
                    <span className="slider-price-label" style={{ left: handlePosition(tempMax, maxPrice) }}>
                      ${tempMax}
                    </span>
                    <input type="range" id="minPrice" min={MIN_PRICE} max={maxPrice} list="tickmarks" value={tempMin} onChange={(event) => {if (Number(event.target.value) <= tempMax - 10) setTempMin(Number(event.target.value))}} onPointerUp={() => setBrowse({ ...browse, price: [tempMin, browse.price[1]] })} onKeyUp={() => setBrowse({ ...browse, price: [tempMin, browse.price[1]] })}/>
                    <input type="range" id="maxPrice" min={MIN_PRICE} max={maxPrice} list="tickmarks" value={tempMax} onChange={(event) => {if (Number(event.target.value) >= tempMin + 10) setTempMax(Number(event.target.value))}} onPointerUp={() => setBrowse({ ...browse, price: [browse.price[0], tempMax] })} onKeyUp={() => setBrowse({ ...browse, price: [browse.price[0], tempMax] })}/>
                  </div>
                </div>
              </div>
            </label>
            <label>
              Allow 18+
              <label className="switch">
                <input type="checkbox" onChange={(e)=>{setBrowse({...browse, eighteenPlus: e.target.checked})}}/>
                <span className="slider round"></span>
              </label>
            </label>

            <div className="discover-view">
              <span className={"pill active"} aria-current="page">
                List
              </span>
              <Link className="pill" to="/map">
                Map
              </Link>
            </div>
          </div>

          <div className="discover-tabs" role="tablist" aria-label="Discover sections">
            {(
              [
                ["overview", "Home"],
                ["trending", "Trending"],
                ["foryou", "For You"],
                ["all", range === "all-dates" ? "All Events" : "Upcoming"],
              ] as [DiscoverTab, string][]
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={tab === key}
                className={`discover-tab ${tab === key ? "active" : ""}`}
                onClick={() => setTab(key)}
              >
                {label}
              </button>
            ))}
          </div>

          <EventRequestState loading={loading} error={error} retry={retry}/>

          {!loading && !error && (
            <>
              {(tab === "overview" || tab === "trending") && (
                <section aria-labelledby="discover-trending">
                  <h2 id="discover-trending">
                    Trending <span>✦ Most saved</span>
                  </h2>
                  {trending.length > 0 ? (
                    tab === "overview" ? (
                      renderStrip(trending, "trending")
                    ) : (
                      <div className="discover-list">
                        {trending.map((event) => renderCard(event))}
                      </div>
                    )
                  ) : (
                    <div className="discover-empty">
                      <h3>
                        {events.length
                          ? "No trending events match"
                          : "No events available"}
                      </h3>

                      <p>
                        {events.length
                          ? "An event needs at least one save to trend. Try a wider date range, a different search, or fewer topics."
                          : "There are no events to display yet."}
                      </p>

                      <button
                        className="pill"
                        onClick={() => {
                          setBrowse(INITIAL_FILTERS);
                        }}
                      >
                        Browse all events
                      </button>
                    </div>
                  )}
                </section>
              )}

              <div hidden={tab !== "overview" && tab !== "foryou"}>
                <ForYouSection
                  events={events}
                  saved={saved}
                  onSave={onSave}
                  browse={browse}
                  variant={tab === "foryou" ? "full" : "strip"}
                  limit={STRIP_LIMIT}
                  onMore={() => setTab("foryou")}
                />
              </div>

              {(tab === "overview" || tab === "all") && (
                <section aria-labelledby="discover-upcoming">
                  <div className="discover-section-heading">
                    <h2 id="discover-upcoming">
                      {query
                        ? `Results for “${search.trim()}”`
                        : range === "all-dates"
                          ? "All events"
                          : "Upcoming"}
                    </h2>

                    <span role="status">
                      {visible.length} {visible.length === 1 ? "event" : "events"}
                    </span>
                  </div>

                  {visible.length > 0 ? (
                    tab === "overview" ? (
                      renderStrip(visible, "all")
                    ) : (
                      <div className="discover-list">
                        {visible.map((event) => renderCard(event))}
                      </div>
                    )
                  ) : (
                    <div className="discover-empty">
                      <h3>
                        {events.length
                          ? "No events match"
                          : "No events available"}
                      </h3>

                      <p>
                        {events.length
                          ? "Try a wider date range, a different search, or fewer topics."
                          : "There are no events to display yet."}
                      </p>

                      <button
                        className="pill"
                        onClick={() => {
                          setBrowse(INITIAL_FILTERS);
                        }}
                      >
                        Browse all events
                      </button>
                    </div>
                  )}
                </section>
              )}

              {tab === "overview" && !query && (
                <section aria-labelledby="discover-following">
                  <h2 id="discover-following">
                    Following{" "}
                    <span className="discover-tags">
                      {followed.map((tag) => (
                        <TagLink key={tag.id} tag={tag} />
                      ))}
                    </span>
                  </h2>
                  {followed.length ? (
                    followed.map((tag) => {
                      const matches = visible.filter((event) =>
                        event.tags.some((eventTag) => eventTag.id == tag.id),
                      );

                      return (
                        matches.length > 0 && (
                          <div key={tag.name}>
                            <h3 className="discover-topic-heading">
                              <TagLink tag={tag} />
                            </h3>
                            <div className="discover-grid">
                              {matches
                                .slice(0, 3)
                                .map((event) => renderCard(event, true))}
                            </div>
                          </div>
                        )
                      );
                    })
                  ) : (
                    <p className="discover-empty">
                      Open a tag on an event and follow it to see its events
                      here.
                    </p>
                  )}
                </section>
              )}
            </>
          )}
        </main>
        {selected && (
          <EventDetails
            event={selected}
            saved={saved.includes(selected.id)}
            onSave={onSave}
            onClose={() => setSelected(null)}
          />
        )}
      </div>
    </div>
  );
}
