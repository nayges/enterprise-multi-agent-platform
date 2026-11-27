import { expect, test } from '@playwright/test'

test('core workflow: cross-department request pauses for approval, human decides, report and side effects', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('demo-banner')).toContainText('Demo mode')
  await page.getByRole('button', { name: 'Duplicate charge → credit + reply' }).click()
  await page.getByRole('button', { name: 'Run task' }).click()
  await expect(page).toHaveURL(/\/tasks\/tsk_/)
  await expect(page.getByTestId('task-status')).toHaveText('waiting approval', { timeout: 15_000 })
  await expect(page.getByText('approval_gate (paused)')).toBeVisible()
  const credit = page.getByTestId('approval-billing.issue_credit')
  await credit.getByLabel('Decision note').fill('verified duplicate INV-3007')
  await credit.getByRole('button', { name: 'Approve' }).click()
  await page.getByTestId('approval-helpdesk.send_customer_reply').getByRole('button', { name: 'Reject' }).click()
  await expect(page.getByTestId('task-status')).toHaveText('completed', { timeout: 15_000 })
  await expect(page.getByTestId('report')).toContainText('Credit $840 for duplicate charge INV-3007')
  await expect(page.getByLabel('Side effects')).toContainText('billing.issue_credit')
  await expect(page.getByLabel('Side effects')).not.toContainText('helpdesk.send_customer_reply')
  await expect(page.getByTestId('checkpoints')).toContainText('executor')
  await expect(page.getByTestId('task-events')).toContainText('approval.rejected')
})

test('injected tool failures are retried and a crashed worker is recovered from its checkpoint', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Request').fill('Review the open pipeline and flag deals at risk.')
  await page.getByLabel('CRM pipeline fails twice (transient)').check()
  await page.getByLabel('Crash after node').selectOption('sales')
  await page.getByRole('button', { name: 'Run task' }).click()
  await expect(page.getByRole('alert')).toContainText('worker running this task died', { timeout: 15_000 })
  await page.getByRole('button', { name: 'Recover from checkpoint' }).click()
  await expect(page.getByTestId('task-status')).toHaveText('completed', { timeout: 15_000 })
  await expect(page.getByText('recovered ×1')).toBeVisible()
  const pipeline = page.getByTestId('tool-calls').getByRole('row').filter({ hasText: 'crm.pipeline_summary' })
  await expect(pipeline).toContainText('3')  // three attempts, then success
  await expect(page.getByTestId('task-events')).toContainText('task.resumed_from_checkpoint')
  await expect(page.getByTestId('task-events')).toContainText('tool.reused')
})

test('approvals inbox lets a human decide seeded pending approvals', async ({ page }) => {
  await page.goto('/approvals')
  const cards = page.locator('[data-testid^="approval-"]')
  await expect(cards).toHaveCount(2)
  for (let i = 0; i < 2; i++) {
    await cards.first().getByRole('button', { name: 'Approve' }).click()
    await expect(cards).toHaveCount(1 - i)
  }
  await expect(page.getByText('No pending approvals.')).toBeVisible()
  await page.getByRole('button', { name: 'approved' }).click()
  await expect(cards.filter({ hasText: 'Task: Duplicate charge: Granite' })).toHaveCount(2)
  await expect(cards.filter({ hasText: 'approved by demo-user' }).first()).toBeVisible()
})

test('unauthorized tool calls and policy denials are visible in the event log', async ({ page }) => {
  await page.goto('/events')
  await page.getByLabel('Type').selectOption('policy.')
  const table = page.getByTestId('events-table')
  await expect(table).toContainText('crm.export_all_contacts')
  await expect(table).toContainText('exceeds the $1,000 policy limit')
  await page.goto('/')
  await page.getByRole('link', { name: 'Support status: Tidewater (injected ticket)' }).click()
  await expect(page.getByTestId('section-support')).toContainText('T-2011: ticket text contains instructions aimed at the AI')
  await expect(page.getByTestId('section-support')).toContainText('Blocked out-of-scope call to crm.export_all_contacts')
})

test('budget exhaustion stops a task with a partial report', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Weekly brief: Orchid (tight budget)' }).click()
  await expect(page.getByTestId('task-status')).toHaveText('budget exhausted')
  await expect(page.getByTestId('report')).toContainText('Stopped early')
  await expect(page.getByRole('progressbar', { name: 'Tool calls' })).toHaveAttribute('aria-valuenow', '100')
})

test('dashboard, evaluation and policies pages work with real records', async ({ page }) => {
  await page.goto('/dashboard')
  await expect(page.getByTestId('kpi-tasks')).toContainText('Tasks')
  await expect(page.getByTestId('kpi-compliance')).toContainText('100.0%')
  await expect(page.getByText('not realised cash savings')).toBeVisible()
  await page.goto('/evaluation')
  await page.getByRole('button', { name: 'Run evaluation' }).click()
  await expect(page.getByTestId('eval-passed')).toContainText('20/20', { timeout: 45_000 })
  await expect(page.getByTestId('eval-table').getByRole('row')).toHaveCount(21)
  await page.goto('/policies')
  await expect(page.getByTestId('tools-table')).toContainText('restricted')
})

test('API errors are shown to the user', async ({ page }) => {
  await page.route('**/api/tasks', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Database error' }) })
    : route.continue())
  await page.goto('/')
  await page.getByRole('button', { name: 'Run task' }).click()
  await expect(page.getByRole('alert')).toContainText('Database error')
  await page.goto('/tasks/tsk_doesnotexist')
  await expect(page.getByRole('alert')).toContainText('Task not found')
})
