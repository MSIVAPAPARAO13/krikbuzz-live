import { expect, test } from "@playwright/test";

const VIEWPORTS = [
  { name: "mobile-375", width: 375, height: 812 },
  { name: "tablet-768", width: 768, height: 1024 },
  { name: "desktop-1440", width: 1440, height: 900 },
];

async function assertNoHorizontalOverflow(page) {
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(scrollWidth).toBeLessThanOrEqual(innerWidth);
}

function makeFakeJwt(role = "admin") {
  const header = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(
    JSON.stringify({ sub: "1", role, exp: Math.floor(Date.now() / 1000) + 3600 })
  ).toString("base64url");
  return `${header}.${payload}.sig`;
}

test.describe("Live Full-Stack Integration (Vite + FastAPI + PostgreSQL + Redis + Gemini)", () => {
  test("home, match discovery, responsive viewports, signup/login, role guard, and Match Centre live flows", async ({
    page,
  }) => {
    const pageErrors = [];
    const server5xxResponses = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 500) {
        server5xxResponses.push(`${res.status()} ${res.url()}`);
      }
    });

    // 1. Home page & viewport overflow audit
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await expect(
      page.getByRole("heading", { level: 1, name: /every delivery, prediction/i })
    ).toBeVisible();
    await expect(page.getByText("Coastal Cyclones").first()).toBeVisible();
    await assertNoHorizontalOverflow(page);

    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await assertNoHorizontalOverflow(page);
    }

    // 2. Match listing & filtering
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/matches");
    await expect(page.getByRole("heading", { level: 1, name: "Matches" })).toBeVisible();
    await expect(page.getByText("Coastal Cyclones", { exact: true })).toBeVisible();
    await page.getByLabel("Search matches").fill("Cyclones");
    await expect(page.getByText(/Showing 1 of/i)).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // 3. Unauthenticated admin redirect -> /login
    await page.goto("/admin");
    await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();

    // 4. Fan signup -> /matches & fan rejected from /admin
    const uniqueSuffix = Date.now();
    const fanEmail = `e2e_fan_${uniqueSuffix}@example.com`;
    await page.goto("/signup");
    await page.getByLabel("Full name").fill("E2E Fan");
    await page.getByLabel("Email address").fill(fanEmail);
    await page.getByLabel("Password", { exact: true }).fill("StrongE2EPass9");
    await page.getByLabel("Confirm password", { exact: true }).fill("StrongE2EPass9");
    await page.getByRole("button", { name: "Sign up" }).click();

    await expect(page).toHaveURL(/\/matches/);
    await expect(page.getByText("E2E Fan")).toBeVisible();

    // Fan blocked from /admin
    await page.goto("/admin");
    await expect(page.getByText("Administrator access required")).toBeVisible();

    // 5. Match Centre live load (Scoreboard + WebSocket + Prediction + Chat + Ask Match)
    await page.goto("/matches/demo");
    await expect(
      page.getByRole("heading", { level: 1, name: /Coastal Cyclones vs Desert Dynamos/i })
    ).toBeVisible();
    await expect(page.getByText("Connected")).toBeVisible({ timeout: 10000 });

    // Submit over prediction
    await page.getByRole("button", { name: /6–10 runs/i }).click();
    await page.getByRole("button", { name: /Submit prediction for Over \d+/i }).click();
    await expect(
      page.getByText(/Prediction locked in for Innings 1, Over \d+: 6-10 runs/i)
    ).toBeVisible();

    // Reload page -> locked prediction hydrates automatically from PostgreSQL (no 409 form)
    await page.reload();
    await expect(
      page.getByText(/Prediction locked in for Innings 1, Over \d+: 6-10 runs/i)
    ).toBeVisible({ timeout: 10000 });
    await expect(page.getByText("Connected")).toBeVisible({ timeout: 10000 });

    // Submit live fan chat -> moderated by Gemini -> persisted in DB -> echoed via WebSocket
    const chatText = `Excited for this T20 contest ${uniqueSuffix}!`;
    const chatRegion = page.getByRole("region", { name: /Fan Chat/i });
    const chatInput = chatRegion.getByLabel("Send a message");
    await chatInput.fill(chatText);
    await chatRegion.getByRole("button", { name: /^Send$/i }).click();
    await expect(chatRegion.getByText(chatText)).toBeVisible({
      timeout: 15000,
    });

    // Ask Match -> real Gemini + PostgreSQL response
    const askRegion = page.getByRole("region", { name: /Ask Match AI Assistant/i });
    const askInput = askRegion.getByLabel("Ask about this match");
    await askInput.fill("Which teams are playing in this match?");
    await askRegion.getByRole("button", { name: /^Ask$/i }).click();
    await expect(askRegion.getByText(/Coastal Cyclones/i).first()).toBeVisible({
      timeout: 15000,
    });

    // Responsive check across all 3 viewports on Match Centre
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await assertNoHorizontalOverflow(page);
    }

    // 6. Logout and Login check
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.goto("/login");
    await page.getByLabel("Email address").fill(fanEmail);
    await page.getByLabel("Password", { exact: true }).fill("StrongE2EPass9");
    await page.getByRole("button", { name: "Log in" }).click();
    await expect(page).toHaveURL(/\/matches/);

    expect(pageErrors).toEqual([]);
    expect(server5xxResponses).toEqual([]);
  });
});

test.describe("Deterministic Mocked Browser Verification (Admin & Responsive Layouts)", () => {
  test("admin dashboard, match management, squad UI, and responsive viewports without overflow", async ({
    page,
  }) => {
    const pageErrors = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.route("**/api/health", (route) =>
      route.fulfill({ json: { status: "ok" } })
    );
    await page.route("**/api/admin/matches?*", (route) =>
      route.fulfill({
        json: {
          matches: [
            {
              match_id: 1,
              id: "demo",
              format: "T20",
              status: "live",
              team_a: { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
              team_b: { id: 2, name: "Desert Dynamos", short_name: "DDY" },
              venue: "Krikbuzz Demo Arena",
              start_at: "2026-12-23T14:00:00Z",
              overs_limit: 20,
            },
          ],
          meta: { page: 1, page_size: 100, total: 1 },
        },
      })
    );
    await page.route("**/api/admin/teams?*", (route) =>
      route.fulfill({
        json: {
          teams: [
            { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
            { id: 2, name: "Desert Dynamos", short_name: "DDY" },
          ],
          total: 2,
        },
      })
    );
    await page.route("**/api/admin/players?*", (route) =>
      route.fulfill({
        json: {
          players: [{ id: 1, name: "Aarav Sehwag", role: "batter", team_id: 1 }],
          total: 1,
        },
      })
    );
    await page.route("**/api/matches/1/innings", (route) =>
      route.fulfill({ json: { innings: [] } })
    );
    await page.route("**/api/matches?*", (route) =>
      route.fulfill({
        json: {
          matches: [
            {
              id: "demo",
              format: "T20",
              status: "live",
              team_a: { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
              team_b: { id: 2, name: "Desert Dynamos", short_name: "DDY" },
              venue: "Krikbuzz Demo Arena",
              start_at: "2026-12-23T14:00:00Z",
              overs_limit: 20,
            },
          ],
          meta: { page: 1, page_size: 100, total: 1 },
        },
      })
    );
    await page.route("**/api/admin/matches/1", (route) =>
      route.fulfill({
        json: {
          id: "demo",
          format: "T20",
          status: "live",
          team_a: { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
          team_b: { id: 2, name: "Desert Dynamos", short_name: "DDY" },
          venue: "Krikbuzz Demo Arena",
          start_at: "2026-12-23T14:00:00Z",
          overs_limit: 20,
        },
      })
    );
    await page.route("**/api/admin/matches/1/squads", (route) =>
      route.fulfill({
        json: {
          squad: [
            {
              match_id: 1,
              player: { id: 1, name: "Aarav Sehwag", role: "batter", team_id: 1 },
              team: { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
              role_in_match: "all_rounder",
              is_captain: true,
              is_wicket_keeper: false,
            },
          ],
        },
      })
    );

    await page.addInitScript((token) => {
      window.sessionStorage.setItem(
        "krikbuzz_auth_session",
        JSON.stringify({
          token,
          user: { id: 1, email: "admin@example.com", name: "Admin User", role: "admin" },
        })
      );
    }, makeFakeJwt("admin"));

    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto("/admin");
      await expect(page.getByRole("heading", { level: 1, name: "Admin Console" })).toBeVisible();
      await assertNoHorizontalOverflow(page);

      await page.goto("/admin/matches/1");
      await expect(page.getByRole("heading", { name: "Edit Match #1" })).toBeVisible();
      await expect(page.getByText("Aarav Sehwag", { exact: true })).toBeVisible();
      await assertNoHorizontalOverflow(page);
    }

    expect(pageErrors).toEqual([]);
  });
});
