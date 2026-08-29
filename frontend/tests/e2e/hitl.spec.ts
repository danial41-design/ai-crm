import { expect, test, type Page } from "@playwright/test";

// The Kanban path is deliberately used instead of the AI chat: dragging a card calls the
// same registered tool the agent would, but without needing a model provider, so this
// covers the confirmation protocol deterministically in CI.

const API = process.env.E2E_API_URL ?? "http://127.0.0.1:8000/api/v1";

async function registerAndOnboard(page: Page): Promise<string> {
  const stamp = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  await page.goto("/register");
  // The submit handler only exists after hydration; clicking earlier would fall back
  // to a native form submit.
  await page.waitForLoadState("networkidle");
  await page.getByPlaceholder("Ваше имя").fill("HITL Owner");
  await page.getByPlaceholder("Название компании").fill(`HITL ${stamp}`);
  await page.getByPlaceholder("Алматы").fill("Алматы");
  await page.getByPlaceholder("Тип бизнеса").fill("Consulting");
  await page.getByPlaceholder("Email").fill(`hitl-${stamp}@example.com`);
  await page.getByPlaceholder("Пароль").fill("hitl-e2e-password");
  await page.getByRole("button", { name: /Создать пространство/ }).click();

  // Registration hashes with argon2 (~1.5s) by design and then client-navigates, which
  // is longer than the 5s an assertion allows by default.
  await expect(page).toHaveURL(/\/onboarding$/, { timeout: 15_000 });
  await page.getByRole("button", { name: "Consulting" }).click();
  await page.getByRole("button", { name: /Создать blueprint/ }).click();
  await expect(page.getByRole("button", { name: /Apply/ })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /Apply/ }).click();
  await expect(page).toHaveURL(/\/clients$/, { timeout: 30_000 });

  const token = await page.evaluate(() => localStorage.getItem("crm_token"));
  expect(token).toBeTruthy();
  return token as string;
}

/** Seed one lead in the first stage through the API, then reload the board. */
async function seedLead(page: Page, token: string, title: string) {
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const pipelinesResponse = await page.request.get(`${API}/pipelines`, { headers });
  expect(pipelinesResponse.ok()).toBeTruthy();
  const pipelines = await pipelinesResponse.json();
  const pipeline = pipelines.find((item: { entity_type: string }) => item.entity_type === "lead");
  expect(pipeline, "onboarding must create a lead pipeline").toBeTruthy();

  const stages = [...pipeline.stages].sort(
    (a: { position: number }, b: { position: number }) => a.position - b.position,
  );
  const created = await page.request.post(`${API}/leads`, {
    headers,
    data: { title, pipeline_id: pipeline.id, stage_id: stages[0].id },
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  return { pipeline, stages };
}

/**
 * dnd-kit's pointer sensor needs a real move sequence: a single `dragTo` is delivered
 * too fast for it to register a drag, so the pointer is stepped across the board.
 */
async function dragCardToStage(page: Page, title: string, stageId: string) {
  const handle = page.getByRole("button", { name: `Переместить ${title}` });
  // The droppable carries data-stage-id so the drop target is addressed exactly rather
  // than guessed from a column header's geometry.
  const target = page.locator(`[data-stage-id="${stageId}"]`);
  await target.scrollIntoViewIfNeeded();
  const from = await handle.boundingBox();
  const to = await target.boundingBox();
  if (!from || !to) throw new Error("drag handle or target column is not rendered");

  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  // The first small move is what activates the sensor; the rest carries the card over.
  await page.mouse.move(from.x + from.width / 2 + 12, from.y + from.height / 2 + 12, { steps: 5 });
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 20 });
  await page.mouse.up();
}

test.describe("HITL confirmation protocol", () => {
  test("a Kanban move asks for confirmation and cancelling changes nothing", async ({ page }) => {
    const token = await registerAndOnboard(page);
    const title = "Лид для отмены";
    const { stages } = await seedLead(page, token, title);

    await page.goto("/clients");
    await expect(page.getByRole("heading", { name: "Клиенты" })).toBeVisible();
    await expect(page.getByText(title)).toBeVisible();

    await dragCardToStage(page, title, stages[1].id);

    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible({ timeout: 15_000 });
    await expect(dialog.getByRole("heading", { name: "Требуется подтверждение" })).toBeVisible();
    // The preview must describe the exact stored command, not a client-side guess.
    await expect(dialog.getByText("Перемещение карточки")).toBeVisible();
    await expect(dialog.getByText(title)).toBeVisible();
    await expect(dialog.getByText("Текущий этап")).toBeVisible();
    await expect(dialog.getByText("Новый этап")).toBeVisible();
    await expect(dialog.getByText(stages[1].name)).toBeVisible();

    await dialog.getByRole("button", { name: /Отменить действие/ }).click();
    await expect(dialog).toBeHidden();

    // Cancelling must leave backend state untouched, not merely revert the UI.
    const leads = await page.request.get(`${API}/leads`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    const body = await leads.json();
    const lead = body.find((item: { title: string }) => item.title === title);
    expect(lead.stage_id).toBe(stages[0].id);
    expect(lead.version).toBe(1);
  });

  test("confirming applies the previewed move exactly once", async ({ page }) => {
    const token = await registerAndOnboard(page);
    const title = "Лид для подтверждения";
    const { stages } = await seedLead(page, token, title);

    await page.goto("/clients");
    await expect(page.getByText(title)).toBeVisible();
    await dragCardToStage(page, title, stages[1].id);

    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible({ timeout: 15_000 });
    await dialog.getByRole("button", { name: /^Подтвердить/ }).click();
    await expect(dialog).toBeHidden({ timeout: 15_000 });

    const leads = await page.request.get(`${API}/leads`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    const lead = (await leads.json()).find((item: { title: string }) => item.title === title);
    expect(lead.stage_id).toBe(stages[1].id);
    expect(lead.version).toBe(2);
  });

  test("a confirmed action cannot be replayed", async ({ page }) => {
    const token = await registerAndOnboard(page);
    const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
    const title = "Лид для повтора";
    const { pipeline, stages } = await seedLead(page, token, title);

    const leadsResponse = await page.request.get(`${API}/leads`, { headers });
    const lead = (await leadsResponse.json()).find(
      (item: { title: string }) => item.title === title,
    );

    const invoked = await page.request.post(`${API}/ai/tools/move_lead/invoke`, {
      headers,
      data: {
        arguments: {
          lead_id: lead.id,
          target_pipeline_id: pipeline.id,
          target_stage_id: stages[1].id,
          reason: "E2E replay probe",
          expected_version: lead.version,
        },
      },
    });
    const pending = await invoked.json();
    expect(pending.status).toBe("confirmation_required");

    const decide = () =>
      page.request.post(`${API}/pending-actions/${pending.pending_action_id}/decision`, {
        headers,
        data: { decision: "CONFIRM", expected_version: pending.expected_version },
      });

    const first = await decide();
    expect(first.status()).toBe(200);
    const replay = await decide();
    expect(replay.status()).toBe(409);

    const after = await page.request.get(`${API}/leads`, { headers });
    const moved = (await after.json()).find((item: { title: string }) => item.title === title);
    expect(moved.stage_id).toBe(stages[1].id);
    expect(moved.version).toBe(2);
  });
});
