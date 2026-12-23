import { expect, test } from '@playwright/test'

/**
 * Authentication & route-guard E2E (Phase 12).
 *
 * Requires the seeded demo backend (see playwright.config.ts header).
 * Demo credentials: acme.manager@example.com / Str0ng!Passw0rd
 */

const MANAGER = {
  email: 'acme.manager@example.com',
  password: 'Str0ng!Passw0rd',
}
const AGENT = {
  email: 'acme.agent@example.com',
  password: 'Str0ng!Passw0rd',
}

async function login(page, creds) {
  await page.goto('/login')
  await page.locator('#email').fill(creds.email)
  await page.locator('#password').fill(creds.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test.describe('authentication', () => {
  test('login page renders', async ({ page }) => {
    await page.goto('/login')
    await expect(page.getByText('Sign in').first()).toBeVisible()
    await expect(page.locator('#email')).toBeVisible()
    await expect(page.locator('#password')).toBeVisible()
  })

  test('unauthenticated users are redirected to /login', async ({ page }) => {
    await page.goto('/portal/dashboard')
    await expect(page).toHaveURL(/\/login/)
    await page.goto('/admin/overview')
    await expect(page).toHaveURL(/\/login/)
  })

  test('invalid credentials show an error and stay on /login', async ({
    page,
  }) => {
    await page.goto('/login')
    await page.locator('#email').fill(MANAGER.email)
    await page.locator('#password').fill('definitely-wrong')
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/login/)
    await expect(page.locator('[role="alert"], .text-destructive').first())
      .toBeVisible()
  })

  test('manager lands on the management dashboard', async ({ page }) => {
    await login(page, MANAGER)
    await expect(page).toHaveURL(/\/admin\//)
    await expect(page.getByText(/overview|analytics/i).first()).toBeVisible()
  })

  test('agent lands on the agent workspace', async ({ page }) => {
    await login(page, AGENT)
    await expect(page).toHaveURL(/\/workspace\//)
  })
})
