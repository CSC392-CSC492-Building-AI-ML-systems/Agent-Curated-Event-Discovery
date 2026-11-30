# Agent-Curated-Event-Discovery
We built a full stack web app which uses a curated taste profile along with an LLM to give personalized recommendations on what events users should attend in Toronto based on their interests.


## Dependencies:
- git
- [NodeJS and NPM](https://docs.npmjs.com/downloading-and-installing-node-js-and-npm)
- [Python](https://www.python.org/downloads/)

## Frontend 

To run the frontend follow the steps below:
1. Clone this repo
``` bash 
git clone https://github.com/CSC392-CSC492-Building-AI-ML-systems/Agent-Curated-Event-Discovery.git
```
2. Run the following and open the localhost link:
```
cd frontend
npm install
```
3. Populate `\Agent-Curated-Event-Discovery\frontend\.env` with the following API keys:
```
VITE_MAPBOX_TOKEN=
VITE_API_BASE_URL=
VITE_SUPABASE_URL=
VITE_SUPABASE_PUBLISHABLE_KEY=
```
4. Finally, run the application
```
npm run dev
```
5. To run the Playwright tests, run the following:
``` 
npx playwright test
npx playwright show-report
```


### Backend
The frontend queries a FastAPI REST backend, to manipulate event and user information. The backend must allow the frontend's
origin through CORS for browser requests to work. The backend allows `http://localhost:5173` and `http://127.0.0.1:5173` by default.
For another frontend port, set `FRONTEND_ORIGINS` to a comma-separated list of allowed origins when starting the backend. Restart the backend after changes.

To run the backend follow the steps below:
1. Create a Python virtual environment and install dependencies.
```
cd backend
python -m venv .env
.env\Scripts\activate
pip install -r requirements.txt
```
2. Populate `\Agent-Curated-Event-Discovery\backend\.env` with the following API keys:
```ts
GEMINI_API_KEY=
GOOGLE_MAPS_API_KEY= 
BROWSERBASE_API_KEY=
DATABASE_URL=
DATABASE_URL_SYNC=
TYPESAFE_API_KEY=
SUPABASE_URL=
CALENDAR_FEED_BASE_URL=http://localhost:8000
```
3. Finally, run the main file with FastAPI 
```
cd api
python -m fastapi run main.py
```

## Testing

For frontend testing, we use Playwright, with a test directory at `\Agent-Curated-Event-Discovery\frontend`

Inside that directory, you can run several commands:

  npx playwright test
    Runs the end-to-end tests.

  npx playwright test --ui
    Starts the interactive UI mode.

  npx playwright test --project=chromium
    Runs the tests only on Desktop Chrome.

  npx playwright test example
    Runs the tests in a specific file.

  npx playwright test --debug
    Runs the tests in debug mode.

  npx playwright codegen
    Auto generate tests with Codegen.

To run all tests, use:

    npx playwright test

Visit https://playwright.dev/docs/intro for more information.


For backend testing, we use PyTest, with the test directory at `\Agent-Curated-Event-Discovery\backend\tests`.
To run all PyTests, activate your virtual environment, then use this command:
```
cd backend
pytest tests
```

### Environment File Frontend Requirements Agent-Curated-Event-Discovery/frontend/.env
```ts
VITE_MAPBOX_TOKEN=
VITE_API_BASE_URL=http://localhost:8000
VITE_SUPABASE_URL=
VITE_SUPABASE_PUBLISHABLE_KEY=
```

### Environment File Backend Requirements Agent-Curated-Event-Discovery/.env 
```ts
GEMINI_API_KEY=
GOOGLE_MAPS_API_KEY= 
BROWSERBASE_API_KEY=
DATABASE_URL=
DATABASE_URL_SYNC=
TYPESAFE_API_KEY=
SUPABASE_URL=
CALENDAR_FEED_BASE_URL=http://localhost:8000
```



