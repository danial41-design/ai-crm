import { expect, test } from "@playwright/test";

test("owner can generate and atomically apply an onboarding blueprint", async ({ page }) => {
  const email = `phase10-${Date.now()}-${Math.random().toString(16).slice(2)}@example.com`;

  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Не ищите кнопку/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Сколько теряется/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Опишите бизнес/ })).toBeVisible();

  await page.goto("/register");
  // The submit handler only exists after hydration; clicking earlier would fall back
  // to a native form submit.
  await page.waitForLoadState("networkidle");
  await page.getByPlaceholder("Ваше имя").fill("Phase Ten Owner");
  await page.getByPlaceholder("Название компании").fill(`Phase Ten ${Date.now()}`);
  await page.getByPlaceholder("Алматы").fill("Алматы");
  await page.getByPlaceholder("Тип бизнеса").fill("Consulting");
  await page.getByPlaceholder("Email").fill(email);
  await page.getByPlaceholder("Пароль").fill("phase-ten-password");
  await page.getByRole("button", { name: /Создать пространство/ }).click();

  // Registration hashes with argon2 (~1.5s) by design and then client-navigates, which
  // is longer than the 5s an assertion allows by default.
  await expect(page).toHaveURL(/\/onboarding$/, { timeout: 15_000 });
  await page.getByRole("button", { name: "Consulting" }).click();
  await page.getByRole("button", { name: /Создать blueprint/ }).click();
  await expect(page.getByText("Live Preview")).toBeVisible();
  await expect(page.getByRole("button", { name: /Apply/ })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /Apply/ }).click();

  await expect(page).toHaveURL(/\/clients$/, { timeout: 30_000 });
  await page.goto("/clients");
  await expect(page.getByRole("heading", { name: "Клиенты" })).toBeVisible();
  await expect(page.getByText("Карточка меняет этап только после ответа backend"))
    .toBeVisible();
});
