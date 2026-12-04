# The App

## About Eventide
<img width="149" height="56" alt="Screenshot 2026-12-03 at 10 27 02 PM" src="https://github.com/user-attachments/assets/aaf35e96-9cb6-41a0-b5d1-9bd71ff3db10" />


Eventide is a **Toronto event-discovery web app**. It
ingests events from Togather API, filters and enriches them, and presents them to all users on the
Discover page. Users who sign in benefit from additional features such as personalized recommendations, calendar sync, etc.

### Tech Stack: 
- **App:** `React + Vite` frontend, a `Python FastAPI` backend, `Supabase` (Postgres/PostGIS)** database, and `Supabase Auth`**.
- **Deployment/Cron Jobs:** `Vercel`
- **LLM:** `jev` and `gemini-3.5-flash-lite`

### LLM Usage
- **Ingestion** (ingest.py) — Pulls raw events from the Togather API purely a fetching events and deduplication step (no model calls).
- **Scraping / Enrichment** (scrape.py, helpers.py):
   - `jev` — Used for event validation (event quality review stage). Raw Togather event data is sent to jev, which returns a true/false judgment on whether it's a real event (eliminating junk events), with a confidence threshold (~0.55) gating what proceeds. This minimizes expensive Gemini tokens usage as jev's cost is extremely low comparitively. 
   - `Gemini` — Used for event enrichment. The raw event and scraped web-page content is passed to Gemini to generate a JSON object.
- **Recommendation** (recommendation.py, recommended_event_description.py):
   - `jev` — Used for event relevance scoring/ranking. For each considered event, jev scores how well the event matches a user's interests, weighing their saved events, repeated clicks, and selected interests/tags. Resulting scores determine the events populated on the user's "For You" list. Availability, budget, and recency are computed locally, not by the LLM.
   - `Gemini` — Used for personalized event explanations. Generates the short, user-specific description text shown for a recommended event.

## User flow

For testing, verify the following flow:

#### 1. Sign up / log in
   <img width="1492" height="798" alt="Screenshot 2026-12-03 at 10 27 56 PM" src="https://github.com/user-attachments/assets/ebb8ecbe-3bc7-457a-9b78-fa5338c29b1a" />

#### 2. Onboarding: pick your age group, budget, and interest tags.
   <img width="1494" height="802" alt="Screenshot 2026-12-03 at 10 30 16 PM" src="https://github.com/user-attachments/assets/251062e1-c0cb-4ab8-a548-eaf264b54415" />
   <img width="1484" height="797" alt="Screenshot 2026-12-03 at 10 29 40 PM" src="https://github.com/user-attachments/assets/ade9db03-42da-4179-a809-62b64777a58b" />
   <img width="1491" height="797" alt="Screenshot 2026-12-03 at 10 30 33 PM" src="https://github.com/user-attachments/assets/d8be5dc7-d177-41df-8b7b-2bc4e5497f44" />

#### 3. Browse Discover: the Home, Trending, For You, and Upcoming / All Events tabs, with search and date/price/18+/tag filters.
   <img width="1494" height="800" alt="Screenshot 2026-12-03 at 10 31 28 PM" src="https://github.com/user-attachments/assets/9d72a263-4485-4ed9-b640-fa3b4711bcef" />
   <img width="1497" height="795" alt="Screenshot 2026-12-03 at 10 59 15 PM" src="https://github.com/user-attachments/assets/c1f7ac7c-5221-4ecc-9944-d7e0ab725ab0" />


#### 4. Save events (bookmark) and add them to your calendar (the `+` button). Calendar **export** or subscribe.
   <img width="1491" height="798" alt="Screenshot 2026-12-03 at 10 39 15 PM" src="https://github.com/user-attachments/assets/27feb2dc-1371-45f6-aef9-79e466248a67" />
   <img width="1494" height="798" alt="Screenshot 2026-12-03 at 10 46 33 PM" src="https://github.com/user-attachments/assets/2e3909c1-af0d-4a1c-9baa-86f358518ed5" />
   
#### 5. Watch "For You" (personalized) and "Trending" (most-saved) Events
- Updates as you interact with the app build-up your taste profile. Recommendations update every 10 minutes, up to a maximum of 50 updates per day. You will receive an initial set of recommendations after onboarding.
- After you have built a bigger taste profile, 20 interactions are required to trigger the algorithm. These thresholds are in place to save tokens and AI/API usage. If these thresholds are too long for testing, contact a group member and we can see about lowering them or running the algorithm manually.
<img width="1487" height="796" alt="Screenshot 2026-12-03 at 10 36 59 PM" src="https://github.com/user-attachments/assets/a605b1d5-ebb8-44b4-a6bd-2f340cc1105c" />

#### 6. Mark Calendar Availability
   <img width="1489" height="800" alt="Screenshot 2026-12-03 at 10 52 02 PM" src="https://github.com/user-attachments/assets/933d41c9-d0bb-4bfb-b7ae-fef64e40fd81" />
   
#### 7. Get **notifications** for upcoming saved events
   <img width="1489" height="796" alt="Screenshot 2026-12-03 at 10 40 16 PM" src="https://github.com/user-attachments/assets/6d6a9f1f-4785-4e9f-a25d-37df1aaf99a7" />

#### 8. Follow Friends
   <img width="1494" height="608" alt="Screenshot 2026-12-03 at 10 48 51 PM" src="https://github.com/user-attachments/assets/b17941da-b5ac-4dee-b7b8-b775ff1dc6f2" />
<img width="1487" height="796" alt="Screenshot 2026-12-03 at 10 53 35 PM" src="https://github.com/user-attachments/assets/1ebaea7d-bde4-4611-ab3e-d40e5a400fbb" />

## Main Features

- **Discover Tabs** — Discoverable events including All Events / Upcoming, For You (Recommended), and Trending Events.
- **Search & Filters** — Apply across Trending, For You, and Upcoming / All Events tabs in the Discover page.
- **Save / Unsave** - Track events you are interested in by saving (this also informs your recommendation algorithm).
- **For You** — Personalized event recommendations based on your onboarding data and usage data.
- **Trending** — Top 25 most popular events.
- **Calendar** — Add events, see conflict warnings, `.ics` export, and a private
  iCal subscription link.
- **Notifications Bell** — Alerts "Today / Tomorrow / 1 Week Away" for your saved
  events, with an unread badge.
- **List and Map View** — See Toronto events through the list view or the interactive map.
- **Friends** — Add and follow frends
- **Profile** — Control preferences, availability, account security.

# Trouble Shooting
- To test our application, check out the app at the deployed URL. Local run instructions are provided below, but you'll have to contact a group
member for the API keys.
- Note that analytics features are required for the recommendation algorithm to work.
- If you have an analytics blocker or ad blocker enabled, these requests may be blocked. The app itself still works, but the personalization
and AI recommendation features will not. You can check whether this is the case by going to your browser's developer tools and checking
whether analytics requests are returning `ERR_BLOCKED_BY_CLIENT`.

# Running Locally
## Prerequisites

- `git`
- Node.js + npm (frontend)
- Python 3.11+ (backend)
- A Supabase project (database + auth)

## 1. Clone

```bash
git clone https://github.com/CSC392-CSC492-Building-AI-ML-systems/Agent-Curated-Event-Discovery.git
```

## 2. Environment files

Create `frontend/.env`:

```
VITE_MAPBOX_TOKEN=
VITE_API_BASE_URL=http://localhost:8000
VITE_SUPABASE_URL=
VITE_SUPABASE_PUBLISHABLE_KEY=
```

Create `.env` in the repo root (backend):

```
GEMINI_API_KEY=
GOOGLE_MAPS_API_KEY=
BROWSERBASE_API_KEY=
DATABASE_URL=
DATABASE_URL_SYNC=
TYPESAFE_API_KEY=
SUPABASE_URL=
CALENDAR_FEED_BASE_URL=http://localhost:8000
```

## 3. Run the backend

```bash
python -m pip install -r backend/requirements.txt
cd backend
uvicorn api.main:app --reload --port 8000
```

The database tables come from the scripts in `backend/database/migrations/` —
apply them in the Supabase SQL editor. The frontend expects the API at
`http://localhost:8000`.

## 4. Run the frontend

```bash
cd frontend
npm install
npm run dev
```

## 5. Populate data (ingestion, scraping, recommendations)

These scripts to run from the **repo root**. They need the backend
`.env` keys (`DATABASE_URL_SYNC`, `GEMINI_API_KEY`, `GOOGLE_MAPS_API_KEY`,
`BROWSERBASE_API_KEY`, `TYPESAFE_API_KEY`). Run them in this order:

1. **Ingest** raw events from the Togather API into the `togatherevent` table:

```bash
python -m backend.api.ingestion_and_scraping.ingest
```

2. **Scrape / Enrich** valid and quality events ingested from the Togather API into the `event` table (uses Gemini + Browserbase).
   
    **Note:** paced for the Gemini free tier:

```bash
python -m backend.api.ingestion_and_scraping.scrape
```

3. **Generate Personalized Recommendations** for a user.

```bash
python -m backend.api.recommendation.recommendation

# For More Dev Documentation
/docs/README.md
