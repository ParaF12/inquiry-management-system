import { expect, test } from '@playwright/test'

/**
 * Role-based access E2E (Phase 12): the UI must mirror server-side RBAC —
 * an agent typing an admin URL is bounced to their own home, and admin
 * surfaces are unreachable without the role.
 */

const AGENT = {
  email: 'acme.agent@example.com',
  password: 'Str0ng!Passw0rd',
}

test.describe('role-based navigation', () => {
  test('agent cannot reach the admin area via direct URL', async ({
    page,
  }) => {
    await page.goto('/login')
    await page.locator('#email').fill(AGENT.email)
    await page.locator('#password').fill(AGENT.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/workspace\//)

    await page.goto('/admin/overview')
    // RequireRole redirects non-admins to their own home.
    await expect(page).toHaveURL(/\/workspace\//)
    await expect(page).not.toHaveURL(/\/admin\//)
  })

  test('agent cannot reach the customer portal', async ({ page }) => {
    await page.goto('/login')
    await page.locator('#email').fill(AGENT.email)
    await page.locator('#password').fill(AGENT.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await page.goto('/portal/dashboard')
    await expect(page).not.toHaveURL(/\/portal\//)
  })
})
