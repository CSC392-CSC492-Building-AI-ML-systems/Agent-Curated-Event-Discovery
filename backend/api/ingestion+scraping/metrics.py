"""
THIS SCRIPT IS JUST FOR CHECKING TOGATHERAPI METRICS

Some metrics I got:
count_changes(days_since_today=7, silent=True)
2026-11-21 has 245 events created
2026-11-22 has 33 events created
2026-11-23 has 194 events created
2026-11-24 has 222 events created
2026-11-25 has 130 events created
2026-11-26 has 308 events created
2026-11-27 has 195 events created
2026-11-28 has 114 events created
2026-11-21 has 5 events updated
2026-11-23 has 2 events updated
2026-11-24 has 10 events updated
2026-11-25 has 9 events updated
2026-11-26 has 7 events updated
2026-11-27 has 3 events updated
2026-11-28 has 4 events updated

check_updates(days_since_today=7, silent=True)
The following fields get updated: {'name'}
"""
import requests
from datetime import date
from dateutil.relativedelta import relativedelta

def fetch_page(url: str, params: dict = {}):
    response = requests.get(url, params=params, timeout=5)
    response.raise_for_status()
    return response.json()

def count_changes(days_since_today: int=7, silent: bool=False):
    # Count number of 'creates'
    today = date.today()
    since = today + relativedelta(days=-days_since_today)
    params = {}

    check_actions = ["create", "update", "delete"]
    for action in check_actions:
        events_changed = {}
        page_number = 0
        after = "first"
        params["action"] = action
        params["since"] = since.isoformat() + "T00:00:00Z"
        while after:
            if not silent:
                print(f"page {page_number}")

            data = fetch_page("https://staging.toronto.togather.foundation/api/v1/feeds/changes", params=params)

            events = data.get("changes", [])
            if not silent:
                print(f"got {len(events)} events")

            for event in events:
                id = event.get("id")
                changed_at = event.get("changed_at")
                changed_at = changed_at.split("T")[0]
                if changed_at not in events_changed:
                    events_changed[changed_at] = [id]
                else:
                    events_changed[changed_at].append(id)

            after = data.get("next_cursor")
            params["since"] = after
            page_number += 1

        for date_, events in events_changed.items():
            print(f"{date_} has {len(events)} events {action}d")

def check_updates(days_since_today: int=7, silent: bool=False):
    # Count number of 'creates'
    today = date.today()
    since = today + relativedelta(days=-days_since_today)
    params = {}
    params["since"] = since.isoformat() + "T00:00:00Z"

    page_number = 0
    after = "first"
    all_changed_fields = set()
    while after:
        if not silent:
            print(f"page {page_number}")

        data = fetch_page("https://staging.toronto.togather.foundation/api/v1/feeds/changes", params=params)

        events = data.get("changes", [])
        if not silent:
            print(f"got {len(events)} events")

        for event in events:
            changed_fields = event.get("changed_fields")
            for field in changed_fields:
                all_changed_fields.add(field)

        after = data.get("next_cursor")
        params["since"] = after
        page_number += 1
    print(f"The following fields get updated: {all_changed_fields}")
    

if __name__ == "__main__":
    # count_changes(days_since_today=7, silent=True)
    check_updates(days_since_today=7, silent=True)
