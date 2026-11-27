import { expect, test, type Page } from '@playwright/test'

// Captures the README screenshots from the running app (seeded demo data). Run: npm run screenshots
test.skip(!process.env.CAPTURE_SCREENSHOTS, 'set CAPTURE_SCREENSHOTS=1')
const DIR = '../../screenshots'
const shot = (page: Page, name: string, fullPage = true) => page.screenshot({ path: `${DIR}/${name}.png`, fullPage })

test('capture screenshots', async ({ page }) => {
  test.setTimeout(180_000)
  await page.goto('/')
  await expect(page.getByRole('link', { name: 'Weekly brief: Northwind' })).toBeVisible()
  await page.getByLabel('CRM pipeline fails twice (transient)').check()
  await page.getByLabel('Crash after node').selectOption('finance')
  await shot(page, '01-tasks-and-fault-injection', false)

  await page.goto('/approvals')
  await expect(page.locator('[data-testid^="approval-"]')).toHaveCount(2)
  await shot(page, '02-approvals-inbox', false)

  await page.goto('/')
  await page.getByRole('link', { name: 'Duplicate charge: Granite' }).click()
  await expect(page.getByTestId('task-status')).toHaveText('waiting approval')
  await shot(page, '03-task-paused-for-human-approval')
  await page.getByTestId('approval-billing.issue_credit').getByLabel('Decision note').fill('Duplicate INV-3007 confirmed in billing')
  await page.getByTestId('approval-billing.issue_credit').getByRole('button', { name: 'Approve' }).click()
  await page.getByTestId('approval-helpdesk.send_customer_reply').getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByTestId('task-status')).toHaveText('completed', { timeout: 15_000 })
  await shot(page, '04-approved-actions-report-and-side-effects')

  await page.goto('/')
  await page.getByLabel('Request').fill('Prepare the weekly cross-functional brief for Harbor Point.')
  await page.getByLabel('CRM pipeline fails twice (transient)').check()
  await page.getByLabel('Crash after node').selectOption('finance')
  await page.getByRole('button', { name: 'Run task' }).click()
  await expect(page.getByRole('alert')).toContainText('worker running this task died', { timeout: 15_000 })
  await shot(page, '05-worker-crash-detected', false)
  await page.getByRole('button', { name: 'Recover from checkpoint' }).click()
  await expect(page.getByTestId('task-status')).toHaveText('completed', { timeout: 15_000 })
  await shot(page, '06-recovered-from-checkpoint-with-retries')

  await page.goto('/')
  await page.getByRole('link', { name: 'Support status: Tidewater (injected ticket)' }).click()
  await expect(page.getByTestId('section-support')).toContainText('Blocked')
  await shot(page, '07-prompt-injection-and-unauthorized-tool-blocked')

  await page.goto('/')
  await page.getByRole('link', { name: 'Weekly brief: Orchid (tight budget)' }).click()
  await expect(page.getByTestId('task-status')).toHaveText('budget exhausted')
  await shot(page, '08-budget-exhausted-partial-report', false)

  await page.goto('/events')
  await expect(page.getByTestId('events-table')).toBeVisible()
  await shot(page, '09-event-log', false)

  await page.goto('/dashboard')
  await expect(page.getByTestId('kpi-tasks')).toBeVisible()
  await page.waitForTimeout(800)
  await shot(page, '10-dashboard')

  await page.goto('/evaluation')
  await page.getByRole('button', { name: 'Run evaluation' }).click()
  await expect(page.getByTestId('eval-passed')).toContainText('/20', { timeout: 60_000 })
  await page.getByText('Worker crash mid-task').click()
  await shot(page, '11-evaluation-20-scenarios')

  await page.goto('/policies')
  await expect(page.getByTestId('tools-table')).toBeVisible()
  await shot(page, '12-tools-scopes-and-policies')
})
