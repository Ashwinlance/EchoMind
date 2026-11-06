import { expect, test } from '@playwright/test'

/** Voice Design through the UI with real Parler-TTS inference (needs the optional Voice Design install). */
test.describe.configure({ timeout: 900_000 })

test('design a voice from a description, play it, and save it to the library', async ({ page, request }) => {
  const models = await (await request.get('/api/models')).json()
  const parler = models.find((m: { id: string }) => m.id === 'parler-mini')
  test.skip(!parler || parler.status === 'unavailable' || parler.status === 'not_installed', `Voice Design not ready: ${parler?.status} ${parler?.error ?? ''}`)

  await page.goto('/voice-design')
  await expect(page.getByText('Voice Design engine not installed')).toHaveCount(0)
  await page.getByLabel('Voice description').fill('A warm, calm female narrator with a soft voice speaks slowly in a quiet studio. Very clear audio.')
  await page.getByLabel('Preview text').fill('Welcome to my new designed voice.')
  await page.locator('label:has-text("Candidates") select').selectOption('1')
  await page.getByRole('button', { name: 'Generate voices' }).click()
  const candidate = page.getByText('Candidate 1')
  await expect(candidate).toBeVisible({ timeout: 600_000 })
  const play = page.locator('main').getByRole('button', { name: 'Play' }).first()
  await play.click()
  await expect(page.locator('main').getByRole('button', { name: 'Pause' }).first()).toBeVisible()
  await page.getByRole('button', { name: 'Select' }).first().click()
  const name = `Designed E2E ${Date.now()}`
  await page.getByPlaceholder('e.g. Midnight Narrator').fill(name)
  await page.getByRole('button', { name: 'Save to library' }).click()
  await expect(page).toHaveURL(/\/voices$/, { timeout: 60_000 })
  await expect(page.locator('main').getByText(name, { exact: true })).toBeVisible()
  await page.screenshot({ path: 'e2e/screenshots/voice-design-saved.png' })
})
