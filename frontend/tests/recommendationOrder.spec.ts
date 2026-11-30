import { expect, test } from "@playwright/test";
import { toEventideEvent } from "../src/api/adapters";
import filterEvents from "../src/utils/filterEvents";
import { formatRecommendationDate } from "../src/utils/eventDate";
import type { BrowseState } from "../src/interfaces/interfaces";
import type { RecommendationEvidence } from "../src/interfaces/recommendationEvidence";
import { makeEvent, setupScheduling } from "./fixtures/scheduling";

const browse: BrowseState = {
  search: "",
  range: "all-dates",
  sort: "upcoming",
  tags: [],
  price: [0, 1000],
  eighteenPlus: false,
};

test("recommendation evidence survives adaptation without replacing event content", () => {
  const evidence: RecommendationEvidence = {
    schema_version: 1,
    event_id: 1,
    matched_interests: ["Art"],
    availability: "unknown",
    budget: { status: "unknown_price", score_adjustment: 0 },
    temporal_status: "ongoing",
    content: { score: 3.9, confidence: 0.9 },
    ranking_path: "confident_match",
  };
  const original = makeEvent(1, { recommendation_evidence: evidence });
  const adapted = toEventideEvent(original);
  expect(adapted.recommendationEvidence).toEqual(evidence);
  expect(adapted.description).toBe(original.description);
  expect(
    toEventideEvent(makeEvent(2, { recommendation_evidence: null }))
      .recommendationEvidence,
  ).toBeNull();
});

test("recommendation filters preserve rank while ordinary browsing still sorts", () => {
  const events = [
    makeEvent(3, { name: "Z workshop", startdate: "2026-12-03" }),
    makeEvent(1, { name: "A workshop", startdate: "2026-12-01" }),
    makeEvent(2, { name: "M concert", startdate: "2026-12-02" }),
  ].map(toEventideEvent);
  const ids = (values: typeof events) => values.map((event) => event.id);
  expect(
    ids(filterEvents(events, browse, Date.now(), { preserveOrder: true })),
  ).toEqual([3, 1, 2]);
  expect(
    ids(
      filterEvents(events, { ...browse, search: "workshop" }, Date.now(), {
        preserveOrder: true,
      }),
    ),
  ).toEqual([3, 1]);
  expect(ids(filterEvents(events, browse))).toEqual([1, 2, 3]);
  expect(ids(filterEvents(events, { ...browse, sort: "title" }))).toEqual([
    1, 2, 3,
  ]);
  expect(ids(events)).toEqual([3, 1, 2]);
});

test("For You displays the server's ranking even when date order differs", async ({
  page,
  context,
}) => {
  const state = await setupScheduling(page, context);
  state.calendar.clear();
  state.events = [
    makeEvent(3, { name: "Ranked first", startdate: "2026-11-05" }),
    makeEvent(1, { name: "Ranked second", startdate: "2026-11-03" }),
  ];
  await page.route("**/test-api/users/me/recommended-events", (route) =>
    route.fulfill({ json: state.events }),
  );
  await page.route("**/test-api/users/me/preferences", (route) =>
    route.fulfill({
      json: {
        age_group: null,
        budget: null,
        interest_tag_ids: [],
        onboarding_completed: true,
      },
    }),
  );
  await page.goto("/");
  const section = page.locator('section[aria-labelledby="discover-for-you"]');
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "Ranked first",
    "Ranked second",
  ]);
});

test("ongoing recommendations survive date filters and show the end date", () => {
  const now = Date.parse("2026-11-26T22:00:00Z");
  const event = toEventideEvent(
    makeEvent(1, {
      name: "Art exhibition",
      startdate: "2026-10-24",
      enddate: "2026-12-20",
      starttime: null,
      endtime: null,
      recommendation_status: "ongoing",
    }),
  );
  expect(
    filterEvents([event], { ...browse, range: "30" }, now, {
      preserveOrder: true,
      includeOngoing: true,
    }),
  ).toEqual([event]);
  expect(filterEvents([event], { ...browse, range: "30" }, now)).toEqual([]);
  expect(formatRecommendationDate(event)).toMatch(/^Ongoing until.*Dec 20/);
  const endsToday = { ...event, endDate: "2026-11-26T05:00:00Z" };
  expect(
    filterEvents([endsToday], { ...browse, range: "30" }, now, {
      includeOngoing: true,
    }),
  ).toEqual([endsToday]);
  expect(
    filterEvents(
      [{ ...endsToday, endTimeKnown: true }],
      { ...browse, range: "30" },
      now,
      { includeOngoing: true },
    ),
  ).toEqual([]);
});

test("For You retains ongoing metadata when merging cached browsing events", async ({
  page,
  context,
}) => {
  const state = await setupScheduling(page, context);
  state.calendar.clear();
  const exhibition = makeEvent(1, {
    name: "Art exhibition",
    startdate: "2026-10-24",
    enddate: "2026-12-20",
    starttime: null,
    endtime: null,
  });
  state.events = [exhibition];
  await page.route("**/test-api/users/me/recommended-events", (route) =>
    route.fulfill({
      json: [{ ...exhibition, recommendation_status: "ongoing" }],
    }),
  );
  await page.route("**/test-api/users/me/preferences", (route) =>
    route.fulfill({
      json: {
        age_group: null,
        budget: null,
        interest_tag_ids: [],
        onboarding_completed: true,
      },
    }),
  );
  await page.goto("/");
  const section = page.locator('section[aria-labelledby="discover-for-you"]');
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "Art exhibition",
  ]);
  await expect(section.getByText(/^Ongoing until.*Dec 20/)).toBeVisible();
});

test("calendar additions hide recommendations and removal restores stored eligibility", async ({
  page,
  context,
}) => {
  const state = await setupScheduling(page, context);
  state.events = [
    makeEvent(1, { name: "Already planned" }),
    makeEvent(2, { name: "Saved suggestion" }),
  ];
  state.saved.add(2);
  await page.route("**/test-api/users/me/preferences", (route) =>
    route.fulfill({
      json: {
        age_group: null,
        budget: null,
        interest_tag_ids: [],
        onboarding_completed: true,
      },
    }),
  );
  await page.route("**/test-api/users/me/recommended-events", (route) =>
    route.fulfill({
      json: state.events.filter((event) => !state.calendar.has(event.id)),
    }),
  );
  await page.goto("/");
  const section = page.locator('section[aria-labelledby="discover-for-you"]');
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "Saved suggestion",
  ]);
  state.failCalendar = true;
  await section
    .getByRole("button", {
      name: "Add to calendar: Saved suggestion",
      exact: true,
    })
    .click();
  await expect(
    page.getByText("Calendar update failed. Please retry.", { exact: true }),
  ).toBeVisible();
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "Saved suggestion",
  ]);
  state.failCalendar = false;
  await section
    .getByRole("button", {
      name: "Add to calendar: Saved suggestion",
      exact: true,
    })
    .click();
  await expect(section.getByRole("heading", { level: 3 })).toHaveCount(0);
  expect(state.calendar.has(2)).toBe(true);
  expect(state.saved.has(2)).toBe(true);
  await page.reload();
  await expect(
    section.getByText("No matching recommendations are available right now."),
  ).toBeVisible();
  // The ordinary browsing card remains available for calendar removal.
  await page
    .getByRole("button", {
      name: "Remove from calendar: Saved suggestion",
      exact: true,
    })
    .click();
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "Saved suggestion",
  ]);
  expect(state.saved.has(2)).toBe(true);
});

test("confirmed calendar state filters a stale recommendation response", async ({
  page,
  context,
}) => {
  const state = await setupScheduling(page, context);
  state.events = [
    makeEvent(1, { name: "Already planned" }),
    makeEvent(2, { name: "Eligible suggestion" }),
  ];
  await page.route("**/test-api/users/me/preferences", (route) =>
    route.fulfill({
      json: {
        age_group: null,
        budget: null,
        interest_tag_ids: [],
        onboarding_completed: true,
      },
    }),
  );
  await page.route("**/test-api/users/me/recommended-events", (route) =>
    route.fulfill({ json: state.events }),
  );
  await page.goto("/");
  const section = page.locator('section[aria-labelledby="discover-for-you"]');
  await expect(
    page.getByRole("button", {
      name: "Remove from calendar: Already planned",
      exact: true,
    }),
  ).toBeEnabled();
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "Eligible suggestion",
  ]);
});

test("refresh completion replaces old recommendations without a paid request on visit", async ({ page, context }) => {
  const state = await setupScheduling(page, context);
  state.calendar.clear();
  state.events = [makeEvent(1, { name: "Previous suggestion" }), makeEvent(2, { name: "Updated suggestion" })];
  let completed = false;
  let posts = 0;
  await page.route("**/test-api/users/me/preferences", route => route.fulfill({ json: {
    age_group: null, budget: null, interest_tag_ids: [1], onboarding_completed: true,
  } }));
  await page.route("**/test-api/users/me/recommendation-refresh", route => {
    if (route.request().method() === "POST") posts++;
    return route.fulfill({ json: { status: completed ? "idle" : "updating", requested_version: 2, completed_version: completed ? 2 : 1, error: null } });
  });
  await page.route("**/test-api/users/me/recommended-events", route => route.fulfill({ json: [state.events[completed ? 1 : 0]] }));
  await page.goto("/");
  const section = page.locator('section[aria-labelledby="discover-for-you"]');
  await expect(section.getByText("Updating recommendations…")).toBeVisible();
  await expect(section.getByRole("heading", { level: 3 })).toHaveText(["Previous suggestion"]);
  completed = true;
  await page.clock.runFor(2100);
  await expect(section.getByRole("heading", { level: 3 })).toHaveText(["Updated suggestion"]);
  await expect(section.getByText("Updating recommendations…")).toHaveCount(0);
  expect(posts).toBe(0);
  await page.reload();
  await expect(section.getByRole("heading", { level: 3 })).toHaveText(["Updated suggestion"]);
  expect(posts).toBe(0);
});

test("failed generation keeps previous results and offers an explicit retry", async ({ page, context }) => {
  const state = await setupScheduling(page, context);
  state.calendar.clear();
  state.events = [makeEvent(1, { name: "Retained suggestion" })];
  let requested = 1;
  let succeeded = false;
  let posts = 0;
  await page.route("**/test-api/users/me/preferences", route => route.fulfill({ json: {
    age_group: null, budget: null, interest_tag_ids: [1], onboarding_completed: true,
  } }));
  await page.route("**/test-api/users/me/recommended-events", route => route.fulfill({ json: state.events }));
  await page.route("**/test-api/users/me/recommendation-refresh", route => {
    if (route.request().method() === "POST") { posts++; requested++; }
    return route.fulfill({ json: { status: succeeded ? "idle" : requested === 1 ? "failed" : "updating",
      requested_version: requested, completed_version: succeeded ? requested : 1,
      error: !succeeded && requested === 1 ? "Unable to update recommendations. Please retry." : null } });
  });
  await page.goto("/");
  const section = page.locator('section[aria-labelledby="discover-for-you"]');
  await expect(section.getByRole("heading", { level: 3 })).toHaveText(["Retained suggestion"]);
  await expect(section.getByRole("alert")).toContainText("Unable to update recommendations");
  expect(posts).toBe(0);
  await section.getByRole("button", { name: "Retry recommendations", exact: true }).click();
  await expect(section.getByText("Updating recommendations…")).toBeVisible();
  expect(posts).toBe(1);
  succeeded = true;
  await page.clock.runFor(2100);
  await expect(section.getByText("Updating recommendations…")).toHaveCount(0);
  await expect(section.getByRole("alert")).toHaveCount(0);
  await expect(section.getByRole("heading", { level: 3 })).toHaveText(["Retained suggestion"]);
});
