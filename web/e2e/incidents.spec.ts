import { expect, test } from '@playwright/test';

async function loginAs(page: import('@playwright/test').Page, email: string, password: string) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Mật khẩu').fill(password);
  await page.getByRole('button', { name: 'Đăng nhập' }).click();
  await expect(page).toHaveURL(/\/$/, { timeout: 12000 });
}

test.describe('VSF Pipeline RCA Web UI', () => {
  test('On-call sees heartbeat, clicks citation to highlight log, and approves via dialog', async ({ page }) => {
    await loginAs(page, 'oncall@vsf.local', 'OnCall!2026');
    await expect(page.getByTestId('worker-heartbeat-pill')).toBeVisible();
    await expect(page.getByRole('table')).toBeVisible();

    // Open Scenario #3 incident (retry awaiting approval)
    await page.goto('/incidents/inc-s3-timeout');
    await expect(page.getByTestId('action-hash-display')).toBeVisible();

    // Click citation chip -> switches to Evidence tab and highlights exact quote inside plain-text log viewer
    await page.getByTestId('citation-chip').first().click();
    await expect(page.getByTestId('log-viewer')).toBeVisible();
    await expect(page.locator('.log-mark')).toBeVisible();

    // Open Approve modal dialog (do not mutate seeded DB if another test needs it; verify dialog + hash display + cancel)
    await page.getByTestId('approve-action-btn').click();
    const dialog = page.locator('dialog[open]');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('action_hash:');
    await dialog.getByRole('button', { name: 'Hủy' }).click();
    await expect(dialog).not.toBeVisible();
  });

  test('Viewer does NOT see any mutation buttons in DOM', async ({ page }) => {
    await loginAs(page, 'viewer@vsf.local', 'Viewer!2026');
    await page.goto('/incidents/inc-s3-timeout');
    await expect(page.getByTestId('action-hash-display')).toBeVisible();

    await expect(page.getByTestId('approve-action-btn')).toHaveCount(0);
    await expect(page.getByTestId('reject-action-btn')).toHaveCount(0);
    await expect(page.getByTestId('reanalyze-btn')).toHaveCount(0);
    await expect(page.getByTestId('close-incident-btn')).toHaveCount(0);
    await expect(page.getByTestId('confirm-decision-btn')).toHaveCount(0);
  });

  test('Stale action_hash 409 shows re-review banner and refreshes data', async ({ page }) => {
    await loginAs(page, 'oncall@vsf.local', 'OnCall!2026');
    await page.goto('/incidents/inc-s3-timeout');
    await expect(page.getByTestId('approve-action-btn')).toBeVisible();

    // Intercept decision POST to simulate server-side hash drift -> 409 Conflict
    await page.route('**/api/actions/*/decision', (route) =>
      route.fulfill({
        status: 409,
        contentType: 'application/json',
        body: JSON.stringify({
          detail: 'action_hash không khớp với bản mới nhất. Vui lòng xem lại hành động trước khi duyệt.',
        }),
      })
    );

    await page.getByTestId('approve-action-btn').click();
    await page.getByTestId('confirm-decision-btn').click();
    await expect(page.getByTestId('stale-hash-banner')).toBeVisible();
    await expect(page.getByTestId('stale-hash-banner')).toContainText('Hành động đã thay đổi');
  });

  test('Mobile viewport renders cleanly without horizontal overflow', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await loginAs(page, 'viewer@vsf.local', 'Viewer!2026');
    await expect(page.getByRole('heading', { level: 1 }).or(page.locator('header strong'))).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    expect(overflow).toBe(false);

    await page.goto('/incidents/inc-s12-schema');
    await page.getByTestId('tab-lineage').click();
    const detailOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    expect(detailOverflow).toBe(false);
  });
});
