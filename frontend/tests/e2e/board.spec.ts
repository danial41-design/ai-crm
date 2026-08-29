import { expect, test, type Page } from "@playwright/test";

const API = process.env.E2E_API_URL ?? "http://127.0.0.1:8000/api/v1";

async function registerAndOnboard(page: Page): Promise<string> {
  const stamp = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  await page.goto("/register");
  await page.waitForLoadState("networkidle");
  await page.getByPlaceholder("Ваше имя").fill("Board Owner");
  await page.getByPlaceholder("Название компании").fill(`Board ${stamp}`);
  await page.getByPlaceholder("Алматы").fill("Алматы");
  await page.getByPlaceholder("Тип бизнеса").fill("Consulting");
  await page.getByPlaceholder("Email").fill(`board-${stamp}@example.com`);
  await page.getByPlaceholder("Пароль").fill("board-e2e-password");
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

async function addClient(page: Page, title: string, phone: string) {
  await page.getByRole("button", { name: /Добавить клиента/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Имя или компания").fill(title);
  await dialog.getByLabel("Телефон").fill(phone);
  await dialog.getByRole("button", { name: "Создать" }).click();
  await expect(dialog).toBeHidden({ timeout: 15_000 });
}

test("a card shows the channels its client is reachable on", async ({ page }) => {
  await registerAndOnboard(page);
  const title = `Клиника ${Date.now()}`;
  await addClient(page, title, "77015557788");

  const card = page.locator("article").filter({ hasText: title });
  await expect(card).toBeVisible();
  // The phone entered at creation is the WhatsApp handle, so the chip links out to it.
  const whatsapp = card.getByRole("link", { name: /WhatsApp/ });
  await expect(whatsapp).toHaveAttribute("href", "https://wa.me/77015557788");
  await expect(card.getByText("AI активен")).toBeVisible();
});

test("the client card edits channels and keeps them after a reload", async ({ page }) => {
  await registerAndOnboard(page);
  const title = `Студия ${Date.now()}`;
  await addClient(page, title, "77015551122");

  await page.getByRole("button", { name: `Открыть ${title}` }).click();
  const drawer = page.getByRole("dialog", { name: "Карточка клиента" });
  await expect(drawer).toBeVisible();

  await drawer.getByLabel("Instagram").fill("studio_kz");
  await drawer.getByLabel("Telegram").fill("@studio_support");
  await drawer.getByRole("button", { name: "Сохранить" }).click();

  // Tabs keep the card short: history is a tab, not more scroll.
  await drawer.getByRole("button", { name: /^История/ }).click();
  await expect(drawer.getByText("lead.update").first()).toBeVisible({ timeout: 15_000 });

  await page.reload();
  const card = page.locator("article").filter({ hasText: title });
  await expect(card.getByRole("link", { name: /Instagram/ })).toHaveAttribute(
    "href",
    "https://www.instagram.com/studio_kz/",
  );
  await expect(card.getByRole("link", { name: /Telegram/ })).toHaveAttribute(
    "href",
    "https://t.me/studio_support",
  );
});

test("the card opens the client's conversation in the inbox", async ({ page }) => {
  const token = await registerAndOnboard(page);
  const title = `Центр ${Date.now()}`;
  await addClient(page, title, "77015553344");

  const card = page.locator("article").filter({ hasText: title });
  await card.hover();
  await card.getByRole("button", { name: "Переписка" }).click();

  await expect(page).toHaveURL(/\/messages\?contact=/);
  // The inbox opens on that client rather than the empty "pick a conversation" state.
  await expect(page.getByText("77015553344")).toBeVisible({ timeout: 15_000 });

  const contactId = new URL(page.url()).searchParams.get("contact");
  const contacts = await (
    await page.request.get(`${API}/contacts`, { headers: { Authorization: `Bearer ${token}` } })
  ).json();
  expect(contacts.some((item: { id: string }) => item.id === contactId)).toBe(true);
});
