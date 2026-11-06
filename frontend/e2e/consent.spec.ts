import { chromium, expect, test, type Browser, type Page } from '@playwright/test'
import { fileURLToPath } from 'node:url'

/**
 * Consent verification through the real browser microphone path:
 * Chromium plays a WAV file as the microphone → MediaRecorder (WebM/Opus) → upload → decode → Whisper.
 * Fixtures are synthetic (EchoMind's Kokoro voice) — regenerate with backend/tests/make_e2e_fixtures.py.
 */
const fx = (name: string) => fileURLToPath(new URL(`./fixtures/${name}`, import.meta.url))
const NAME = 'Lance Morgan'
test.describe.configure({ timeout: 600_000 })

/** A Chromium whose microphone plays `wav` (launch flags must differ per test, so launch explicitly). */
async function micBrowser(wav: string): Promise<Browser> {
  return chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${fx(wav)}`] })
}
async function micPage(browser: Browser, baseURL: string | undefined): Promise<Page> {
  const ctx = await browser.newContext({ baseURL, permissions: ['microphone'], viewport: { width: 1440, height: 900 }, colorScheme: 'dark' })
  return ctx.newPage()
}

async function fillForm(page: Page) {
  await page.goto('/voice-cloning')
  await page.locator('input[type=file][multiple]').setInputFiles(fx('voice-sample.wav'))
  await page.getByPlaceholder('e.g. My narration voice').fill(`Mic E2E ${Date.now()}`)
  await page.locator('label:has-text("Speaker\'s full name") input').fill(NAME)
  await expect(page.getByText(`The name that must be spoken: ${NAME}`)).toBeVisible()
}

test.describe('microphone: consenting speaker reads the statement', () => {
  test('records, plays back, verifies, creates the voice', async ({ baseURL }) => {
    const browser = await micBrowser('consent-statement.wav')
    try {
    const page = await micPage(browser, baseURL)
    await fillForm(page)
    await page.getByRole('button', { name: 'Record consent' }).click()
    await expect(page.getByLabel('Input level')).toBeVisible()
    await page.waitForTimeout(11_500)
    await page.getByRole('button', { name: /^Stop/ }).click()
    await expect(page.getByLabel('Consent recording playback')).toBeVisible()
    const result = page.getByTestId('consent-result')
    await expect(result).toContainText('Consent recording verified', { timeout: 180_000 })
    await expect(result).toContainText('name “lance” heard')
    await expect(result).toContainText('same voice as samples')
    expect(await page.getByTestId('consent-words').locator('[data-heard="false"]').count()).toBeLessThanOrEqual(2)
    await page.screenshot({ path: 'e2e/screenshots/consent-verified.png', fullPage: true })
    const create = page.getByRole('button', { name: /Create instant clone/ })
    await expect(create).toBeDisabled() // attestation still missing
    await page.getByRole('checkbox').check()
    await expect(create).toBeEnabled()
    await create.click()
    await expect(page).toHaveURL(/\/voices$/, { timeout: 300_000 })
    } finally { await browser.close() }
  })
})

test.describe('microphone: silent input (the reported failure)', () => {
  test('warns while recording and blocks cloning with a clear explanation', async ({ baseURL }) => {
    const browser = await micBrowser('silence.wav')
    try {
    const page = await micPage(browser, baseURL)
    await fillForm(page)
    await page.getByRole('button', { name: 'Record consent' }).click()
    await expect(page.getByRole('alert').filter({ hasText: 'No sound is reaching the browser' })).toBeVisible({ timeout: 10_000 })
    await page.waitForTimeout(2_000)
    await page.getByRole('button', { name: /^Stop/ }).click()
    const result = page.getByTestId('consent-result')
    await expect(result).toContainText('Consent not verified', { timeout: 180_000 })
    await expect(result).toContainText('Silent — no sound recorded')
    await expect(result).toContainText('microphone delivered no sound')
    await expect(result).toContainText('no words were recognized')
    await page.screenshot({ path: 'e2e/screenshots/consent-silent.png', fullPage: true })
    await page.getByRole('checkbox').check()
    await expect(page.getByRole('button', { name: /Create instant clone/ })).toBeDisabled()
    await expect(page.getByText('Consent recording not verified')).toBeVisible()
    // record again resets the recording
    await page.getByRole('button', { name: 'Record again' }).click()
    await expect(page.getByRole('button', { name: 'Record consent' })).toBeVisible()
    } finally { await browser.close() }
  })
})

test('upload without the speaker name: missing words are shown and cloning stays blocked', async ({ page }) => {
  await fillForm(page)
  await page.locator('label:has-text("upload a recording") input[type=file]').setInputFiles(fx('consent-no-name.wav'))
  const result = page.getByTestId('consent-result')
  await expect(result).toContainText('Consent not verified', { timeout: 180_000 })
  await expect(result).toContainText('name “lance” not heard')
  const missing = await page.getByTestId('consent-words').locator('[data-heard="false"]').allInnerTexts()
  expect(missing.map((w) => w.trim())).toEqual(expect.arrayContaining(['Lance', 'Morgan']))
  await page.getByRole('checkbox').check()
  await expect(page.getByRole('button', { name: /Create instant clone/ })).toBeDisabled()
  await page.screenshot({ path: 'e2e/screenshots/consent-missing-name.png', fullPage: true })
})
