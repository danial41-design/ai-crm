import { expect, test, type Page } from "@playwright/test";

// The channel is driven through the real HTTP surface: an integration is connected,
// a provider webhook is posted with its one-time token, and the UI is then expected to
// show that conversation. Nothing is stubbed in the browser.

const API = process.env.E2E_API_URL ?? "http://127.0.0.1:8000/api/v1";

async function registerAndOnboard(page: Page): Promise<string> {
  const stamp = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  await page.goto("/register");
  // The submit handler only exists after hydration; clicking earlier would fall back
  // to a native form submit.
  await page.waitForLoadState("networkidle");
  await page.getByPlaceholder("Ваше имя").fill("Channel Owner");
  await page.getByPlaceholder("Название компании").fill(`Channel ${stamp}`);
  await page.getByPlaceholder("Алматы").fill("Алматы");
  await page.getByPlaceholder("Тип бизнеса").fill("Consulting");
  await page.getByPlaceholder("Email").fill(`channel-${stamp}@example.com`);
  await page.getByPlaceholder("Пароль").fill("channel-e2e-password");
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

test("a new client can be created from the board and becomes reachable", async ({ page }) => {
  const token = await registerAndOnboard(page);
  const title = `Клиент ${Date.now()}`;

  await page.getByRole("button", { name: /Добавить клиента/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Имя или компания").fill(title);
  await dialog.getByLabel("Телефон").fill("+7 701 555 90 90");
  await dialog.getByLabel("Источник").fill("instagram");
  await dialog.getByRole("button", { name: "Создать" }).click();
  await expect(dialog).toBeHidden({ timeout: 15_000 });

  // The card is on the board because the backend created it, not because the UI guessed.
  await expect(page.getByText(title)).toBeVisible();
  const headers = { Authorization: `Bearer ${token}` };
  const leads = await (await page.request.get(`${API}/leads`, { headers })).json();
  const lead = leads.find((item: { title: string }) => item.title === title);
  expect(lead.contact_id, "a phone number must produce a contact to message").toBeTruthy();

  const contacts = await (await page.request.get(`${API}/contacts`, { headers })).json();
  const contact = contacts.find((item: { id: string }) => item.id === lead.contact_id);
  expect(contact.phone).toBe("+7 701 555 90 90");
});

test("an inbound WhatsApp message becomes a conversation in the inbox", async ({ page }) => {
  const token = await registerAndOnboard(page);
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };

  const connected = await page.request.post(`${API}/integrations/waha`, {
    headers,
    data: {
      base_url: "http://waha.invalid:3000",
      session: "default",
      credential_ref: "env:WAHA_E2E_KEY",
    },
  });
  expect(connected.status(), await connected.text()).toBe(201);
  const { integration, webhook_token: webhookToken } = await connected.json();
  expect(JSON.stringify(integration)).not.toContain("webhook_token_hash");

  // A wrong token must be indistinguishable from an unknown integration.
  const forged = await page.request.post(`${API}/webhooks/waha/${integration.id}`, {
    headers: { "Content-Type": "application/json", "X-Webhook-Token": "forged" },
    data: { event: "message", payload: { from: "77015559999@c.us", body: "spoofed" } },
  });
  expect(forged.status()).toBe(404);

  const delivered = await page.request.post(`${API}/webhooks/waha/${integration.id}`, {
    headers: { "Content-Type": "application/json", "X-Webhook-Token": webhookToken },
    data: {
      event: "message",
      session: "default",
      payload: {
        from: "77015551234@c.us",
        body: "Здравствуйте, нужен расчёт стоимости",
        id: { _serialized: `wamid.e2e.${Date.now()}` },
        notifyName: "Асель",
      },
    },
  });
  expect(await delivered.json()).toEqual({ status: "recorded" });

  await page.goto("/messages");
  await expect(page.getByRole("heading", { name: "Сообщения" })).toBeVisible();
  await expect(page.getByText("Асель")).toBeVisible({ timeout: 15_000 });
  // The forged webhook must not have produced a conversation.
  await expect(page.getByText("spoofed")).toHaveCount(0);

  await page.getByText("Асель").first().click();
  await expect(page.getByText("Здравствуйте, нужен расчёт стоимости")).toBeVisible();

  // Without a resolvable credential the send must fail loudly rather than appear to work.
  await page.getByPlaceholder("Сообщение клиенту…").fill("Ответ оператора");
  await page.getByRole("button", { name: "Отправить" }).click();
  await expect(page.getByText(/INTEGRATION_UNAVAILABLE/)).toBeVisible({ timeout: 15_000 });
});
