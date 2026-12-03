from browserbase import Browserbase
from dotenv import load_dotenv
import os
from backend.api.models.event import TogatherEvent
from sqlalchemy import select, update, func, and_
from backend.api.db.database_sync import SessionLocal
from .event_insertion import insert_event
from .helpers import enhance_description, valid_event
from datetime import datetime

load_dotenv()
bb = Browserbase(api_key=os.environ["BROWSERBASE_API_KEY"])


def get_events(limit: int=400):
    """
    Pull Togather events from the DB and group togather duplicates that have the same 'name', 'description', and 'location'
    but different start/end dates (making them different events of the same type).

    :param upper limit on the number of events read from the database that you want returned in the list.
    :return List of deduplicated Togather events
    """
    with SessionLocal() as session:
        # only get events that have a description, startdate, enddate, url, startdate >= current_date
        stmt = select(TogatherEvent).where(
            and_(
                TogatherEvent.description.is_not(None),
                TogatherEvent.startdate.is_not(None),
                func.date(TogatherEvent.startdate) >= func.current_date(),
                TogatherEvent.enddate.is_not(None),
                TogatherEvent.url.is_not(None),
                TogatherEvent.scrapeddate.is_(None),
            )
        )
        events = session.execute(stmt).scalars().all()

    grouped_events = {}
    for event in events:
        key = (event.name, event.description, event.locationname)
        if key not in grouped_events:
            grouped_events[key] = {"ids": {},
                                  "name": event.name,
                                  "description": event.description,
                                  "locationname": event.locationname,
                                  "locationaddress": event.locationaddress,
                                  "locationpostalcode": event.locationpostalcode,
                                  "longitude": event.longitude,
                                  "latitude": event.latitude,
                                  "url": event.url,
                                  "dates": []}
        date_pair = {"startdate": event.startdate, "enddate": event.enddate}
        if date_pair not in grouped_events[key]["dates"]:
            grouped_events[key]["dates"].append(date_pair)
        # convert from '2027-01-05T11:30:00-05:00'
        dt = datetime.fromisoformat(event.startdate)
        startdate = dt.strftime("%Y-%m-%d")   # '2027-01-05'
        starttime = dt.strftime("%H:%M:%S")   # '11:30:00'
        dt = datetime.fromisoformat(event.enddate)
        enddate = dt.strftime("%Y-%m-%d")   # '2027-01-05'
        endtime = dt.strftime("%H:%M:%S")   # '12:30:00'
        datetime_key = tuple([startdate, starttime, enddate, endtime])
        if datetime_key not in grouped_events[key]["ids"]:
            grouped_events[key]["ids"][datetime_key] = []
        grouped_events[key]["ids"][datetime_key].append(event.id)
    return list(grouped_events.values())[:limit]


def scrape():
    date_string = datetime.now().strftime("%Y-%m-%d")
    events = get_events()
    for event in events:
        print("EVENT NAME: ", event["name"], ", EVENT DATES: ", event["dates"])
        if valid_event(event):  # Only proceed if <event> is assessed as likely to be an event
            if event["locationname"] is None:
                event["locationname"] = ""
            url = event["url"]
            
            try: 
                fetch_response = bb.fetch_api.create(url=url, format='markdown', allow_redirects=True)
                if fetch_response.status_code == 200: 
                    cleaned_event = enhance_description(event, fetch_response.content, url)
                    if cleaned_event is not None:
                        insert_event(cleaned_event)
                        with SessionLocal() as session:
                            # Update all the Togather event ids that were compressed into <event> at once as being "scraped"
                            all_ids = [tid for ids in event["ids"].values() for tid in ids]
                            stmt = (update(TogatherEvent).where(TogatherEvent.id.in_(all_ids)).values(scrapeddate=date_string))
                            session.execute(stmt)
                            session.commit()
                else:
                    search_response = bb.search.web(
                        query=f"{event['name']}, {event['locationname']}",
                        num_results=5,
                    )
                    for result in search_response.results:
                        try:
                            fetch_response = bb.fetch_api.create(url=result.url, format='markdown')
                            if fetch_response.status_code == 200:
                                cleaned_event = enhance_description(event, fetch_response.content, result.url)
                                if cleaned_event is not None:
                                    insert_event(cleaned_event)
                                    with SessionLocal() as session:
                                        # Update all the Togather event ids that were compressed into <event> at once as being "scraped"
                                        all_ids = [tid for ids in event["ids"].values() for tid in ids]
                                        stmt = (update(TogatherEvent).where(TogatherEvent.id.in_(all_ids)).values(scrapeddate=date_string))
                                        session.execute(stmt)
                                        session.commit()
                                    break
                        except Exception as e:
                            print(result)
                            print(e)
                            return -1
            except Exception as e:
                print(url)
                print(e)
                return -1

if __name__ == "__main__":
    scrape()
