import { expect, test } from "@playwright/test";
import { makeEvent, setupScheduling } from "./fixtures/scheduling";

async function setup(
  page: Parameters<typeof setupScheduling>[0],
  context: Parameters<typeof setupScheduling>[1],
) {
  const state = await setupScheduling(page, context);
  state.calendar.clear();
  state.events = [
    makeEvent(1, { name: "First recommendation" }),
    makeEvent(2, { name: "Second recommendation" }),
  ];
  const feedback = new Map<number, string | null>();
  const control = { fail: "", bodies: [] as unknown[] };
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
      json: state.events.filter((event) => !feedback.has(event.id)),
    }),
  );
  await page.route(
    "**/test-api/users/me/recommended-events/*/rejected",
    (route) => {
      const request = route.request();
      const id = Number(request.url().split("/").at(-2));
      if (control.fail === request.method())
        return route.fulfill({ status: 500, json: { detail: "Test failure" } });
      if (request.method() === "DELETE") feedback.delete(id);
      else {
        const body = request.postData() ? request.postDataJSON() : {};
        control.bodies.push(body);
        feedback.set(id, body.reason ?? feedback.get(id) ?? null);
      }
      return route.fulfill({
        json: {
          event_id: id,
          rejected: feedback.has(id),
          reason: feedback.get(id) ?? null,
        },
      });
    },
  );
  await page.goto("/");
  const section = page.locator('section[aria-labelledby="discover-for-you"]');
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "First recommendation",
    "Second recommendation",
  ]);
  return { section, feedback, control, state };
}

test("hide, reason, Undo and reload preserve feedback without changing saves", async ({
  page,
  context,
}) => {
  const { section, feedback, control, state } = await setup(page, context);
  const first = section.locator(".recommendation-slot").first();
  const height = (await first.boundingBox())!.height;
  await first
    .getByRole("button", { name: "Not interested in First recommendation" })
    .click();
  await expect(first.getByText("Recommendation removed.")).toBeVisible();
  await expect(
    first.getByRole("button", { name: "Undo", exact: true }),
  ).toBeEnabled();
  expect((await first.boundingBox())!.height).toBeCloseTo(height, 0);
  await first.getByRole("button", { name: "Tell us why" }).click();
  await first
    .getByRole("button", { name: "Date doesn’t work", exact: true })
    .click();
  await expect(first.getByText("Thanks for your feedback.")).toBeVisible();
  expect(feedback.get(1)).toBe("date");
  expect(control.bodies.at(-1)).toEqual({ reason: "date" });
  await first.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "First recommendation",
    "Second recommendation",
  ]);
  expect(feedback.has(1)).toBe(false);
  await first
    .getByRole("button", { name: "Not interested in First recommendation" })
    .click();
  await expect(
    first.getByRole("button", { name: "Undo", exact: true }),
  ).toBeEnabled();
  await page.reload();
  await expect(section.getByRole("heading", { level: 3 })).toHaveText([
    "Second recommendation",
  ]);
  expect([...state.saved]).toEqual([1]);
  expect([...state.calendar]).toEqual([]);
});

test("failed requests roll back and support retry", async ({
  page,
  context,
}) => {
  const { section, control, feedback } = await setup(page, context);
  control.fail = "PUT";
  await section
    .getByRole("button", { name: "Not interested in First recommendation" })
    .click();
  await expect(section.getByRole("alert")).toHaveText(
    "Unable to remove recommendation. Please try again.",
  );
  await expect(
    section.getByRole("heading", { name: "First recommendation", exact: true }),
  ).toBeVisible();
  control.fail = "";
  await section
    .getByRole("button", { name: "Not interested in First recommendation" })
    .click();
  await expect(
    section.getByRole("button", { name: "Undo", exact: true }),
  ).toBeEnabled();
  await section.getByRole("button", { name: "Tell us why" }).click();
  control.fail = "PUT";
  await section
    .getByRole("button", { name: "Too expensive", exact: true })
    .click();
  await expect(section.getByRole("alert")).toHaveText(
    "Unable to save feedback. Please try again.",
  );
  expect(feedback.get(1)).toBeNull();
  await expect(
    section.getByRole("button", { name: "Too expensive", exact: true }),
  ).toHaveAttribute("aria-pressed", "false");
  control.fail = "DELETE";
  await section.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(section.getByRole("alert")).toHaveText(
    "Unable to restore recommendation. Please retry Undo.",
  );
  await expect(section.getByText("Recommendation removed.")).toBeVisible();
  control.fail = "";
  await section.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(
    section.getByRole("heading", { name: "First recommendation", exact: true }),
  ).toBeVisible();
});

test("event details reuses rejection, reasons, and Undo", async ({ page, context }) => {
  const { section, state, feedback } = await setup(page, context);
  await page.route("**/test-api/events/1", route => route.fulfill({ json: state.events[0] }));
  await section.getByRole("heading", { name: "First recommendation", exact: true }).click();
  await expect(page).toHaveURL(/\/events\/1$/);
  await page.getByRole("button", { name: "Not interested", exact: true }).click();
  await expect(page.getByRole("button", { name: "Undo", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Tell us why" }).click();
  await page.getByRole("button", { name: "Not interested", exact: true }).click();
  await expect(page.getByText("Thanks for your feedback.")).toBeVisible();
  expect(feedback.get(1)).toBe("not_interested");
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.getByRole("button", { name: "Not interested", exact: true })).toBeVisible();
});
