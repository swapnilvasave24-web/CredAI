import { test, expect } from '@playwright/test';

test.describe('CredAI Multi-Role Production End-to-End Workflows', () => {
  test('Applicant Flow: Sign in, navigate to assessment, and inspect credit results', async ({ page }) => {
    await page.goto('/login');

    // Sign in as Applicant
    await page.fill('input[type="email"]', 'applicant@test.example.com');
    await page.fill('input[type="password"]', 'TestPass99!');
    await page.click('button[type="submit"]');

    // Land on assessment / dashboard
    await expect(page).toHaveURL(/\/(assess|dashboard|assessment)/);
    await expect(page.locator('text=Credit Assessment')).toBeVisible({ timeout: 10000 });
  });

  test('Institution Flow: Sign in, view assigned applications, and review assessment', async ({ page }) => {
    await page.goto('/login');

    // Sign in as Institution (Bank A)
    await page.fill('input[type="email"]', 'banka@test.example.com');
    await page.fill('input[type="password"]', 'TestPass99!');
    await page.click('button[type="submit"]');

    // Redirect to institution review console
    await expect(page).toHaveURL(/\/institution/);
    await expect(page.locator('text=Bank A')).toBeVisible({ timeout: 10000 });
  });

  test('Admin Governance Flow: Inspect platform health, federated orchestrator, and telemetry', async ({ page }) => {
    await page.goto('/login');

    // Sign in as Platform Admin
    await page.fill('input[type="email"]', 'admin@test.example.com');
    await page.fill('input[type="password"]', 'TestPass99!');
    await page.click('button[type="submit"]');

    // Land on Admin Dashboard
    await expect(page).toHaveURL(/\/admin/);
    await expect(page.locator('text=Admin Governance Dashboard')).toBeVisible({ timeout: 10000 });

    // Verify presence of federated orchestrator component
    await expect(page.locator('text=Live Federated Learning Orchestrator')).toBeVisible();
  });
});

