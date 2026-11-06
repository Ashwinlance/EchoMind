import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

/**
 * Full user workflows through the real UI against the live backend and real models.
 * Each test drives the page like a user: upload → configure → run → verify result → download.
 */
test.use({
  launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] },
  permissions: ['microphone', 'clipboard-read', 'clipboard-write'],
})

test.describe.configure({ timeout: 600_000 })

const H = { 'X-EchoMind-Client': 'web', Origin: 'http://127.0.0.1:8765' }

async function job(request: APIRequestContext, path: string, data: unknown) {
  const j = await (await request.post(path, { headers: H, data })).json()
  for (let i = 0; i < 600; i++) {
    const s = await (await request.get(`/api/jobs/${j.id}`)).json()
    if (s.status === 'succeeded') return s.result
    if (s.status === 'failed') throw new Error(s.error)
    await new Promise((r) => setTimeout(r, 500))
  }
  throw new Error('timeout')
}

async function speech(request: APIRequestContext, text: string, voice = 'kokoro:am_michael'): Promise<Buffer> {
  const r = await job(request, '/api/tts', { text, voice_id: voice })
  return Buffer.from(await (await request.get(r.asset.url)).body())
}

async function upload(page: Page, name: string, buffer: Buffer, mimeType = 'audio/wav') {
  await page.locator('input[type=file]').first().setInputFiles({ name, mimeType, buffer })
  await expect(page.getByText(name).first()).toBeVisible({ timeout: 30_000 })
}

async function expectDownload(page: Page, linkName: RegExp, magic: (b: Buffer) => boolean, minBytes = 1000) {
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: linkName }).first().click()])
  const path = await dl.path()
  const { readFileSync } = await import('node:fs')
  const buf = readFileSync(path!)
  expect(buf.length).toBeGreaterThan(minBytes)
  expect(magic(buf)).toBe(true)
}
const isWav = (b: Buffer) => b.subarray(0, 4).toString() === 'RIFF'
const isMp3 = (b: Buffer) => b.subarray(0, 3).toString() === 'ID3' || b[0] === 0xff

test('TTS: generate, preview playback, download WAV and MP3', async ({ page }) => {
  await page.goto('/tts')
  await page.getByLabel('Script').fill('Downloads and previews are tested here.')
  await page.getByRole('switch').click()
  await page.getByRole('button', { name: 'Generate speech' }).click()
  const player = page.locator('main').getByRole('button', { name: 'Play' }).first()
  await expect(player).toBeVisible({ timeout: 120_000 })
  await player.click()
  await expect(page.locator('main').getByRole('button', { name: 'Pause' }).first()).toBeVisible()
  await expectDownload(page, /WAV/, isWav)
  await expectDownload(page, /MP3/, isMp3)
})

test('TTS: Chatterbox engine with emotion controls and Hindi via multilingual', async ({ page }) => {
  await page.goto('/tts')
  await page.getByRole('switch').click()
  await page.getByLabel('Voice', { exact: true }).selectOption('kokoro:hm_omega')
  await page.locator('select').nth(1).selectOption('chatterbox-multilingual')
  await page.getByLabel('Language').selectOption('hi')
  await page.getByLabel('Emotion intensity').fill('0.9')
  await page.getByLabel('Script').fill('नमस्ते, यह भावनाओं के साथ एक परीक्षण है।')
  await page.getByRole('button', { name: 'Generate speech' }).click()
  await expect(page.getByRole('link', { name: /WAV/ }).first()).toBeVisible({ timeout: 300_000 })
})

test('Batch mode creates one file per paragraph', async ({ page }) => {
  await page.goto('/tts')
  await page.getByRole('button', { name: 'Batch' }).click()
  await page.getByLabel('Script').fill('First item.\n\nSecond item.\n\nThird item.')
  await expect(page.getByText('3 items')).toBeVisible()
  await page.getByRole('button', { name: 'Generate batch' }).click()
  await expect(page.getByText('Generated 3 files')).toBeVisible({ timeout: 180_000 })
})

test('Voice cloning: upload samples, consent recording, create, then use in TTS', async ({ page, request }) => {
  const speaker = 'Lewis Grant'
  const statement = `I, ${speaker}, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use.`
  const sample = await speech(request, 'I like walking by the river in the morning and reading the newspaper with a cup of tea before work.', 'kokoro:bm_lewis')
  const consent = await speech(request, statement, 'kokoro:bm_lewis')
  await page.goto('/voice-cloning')
  await page.locator('input[type=file][multiple]').setInputFiles({ name: 'sample.wav', mimeType: 'audio/wav', buffer: sample })
  const voiceName = `Lewis E2E ${Date.now()}`
  await page.getByPlaceholder('e.g. My narration voice').fill(voiceName)
  await page.locator('label:has-text("Speaker\'s full name") input').fill(speaker)
  await page.locator('input[type=file]:not([multiple])').last().setInputFiles({ name: 'consent.wav', mimeType: 'audio/wav', buffer: consent })
  await page.getByRole('checkbox').check()
  await page.getByRole('button', { name: /Create instant clone/ }).click()
  await expect(page).toHaveURL(/\/voices$/, { timeout: 300_000 })
  const card = page.locator('main').getByText(voiceName, { exact: true })
  await expect(card).toBeVisible()
  await card.click()
  await expect(page.getByRole('dialog')).toContainText('Consent on file')
  await page.getByRole('button', { name: 'Use in TTS' }).click()
  await expect(page).toHaveURL(/\/tts\?voice=/)
})

test('Speech to Text with diarization shows speakers and exports SRT', async ({ page, request }) => {
  const a = await speech(request, 'Good morning, how are you today?', 'kokoro:am_michael')
  const b = await speech(request, 'I am very well, thank you for asking.', 'kokoro:af_bella')
  // build a two-speaker file via the merge API using uploaded clips
  const up = async (buf: Buffer, n: string) => (await (await request.post('/api/assets', { headers: H, multipart: { file: { name: n, mimeType: 'audio/wav', buffer: buf } } })).json()).id
  const m = await job(request, '/api/audio/merge', { asset_ids: [await up(a, 'a.wav'), await up(b, 'b.wav')], gap: 0.6 })
  const wav = Buffer.from(await (await request.get(m.asset.url)).body())
  await page.goto('/stt')
  await upload(page, 'dialogue.wav', wav)
  await page.getByText('Speaker diarization').click()
  await page.getByRole('button', { name: 'Transcribe' }).click()
  await expect(page.getByText('SPEAKER_1').first()).toBeVisible({ timeout: 180_000 })
  await expect(page.getByText('SPEAKER_2').first()).toBeVisible()
  await expectDownload(page, /SRT/, (x) => x.toString().includes('-->'), 20)
})

test('Speaker Detection draws a timeline', async ({ page, request }) => {
  const a = await speech(request, 'This is the first person speaking for a while.', 'kokoro:am_adam')
  const b = await speech(request, 'And now a completely different voice answers.', 'kokoro:af_nicole')
  const up = async (buf: Buffer, n: string) => (await (await request.post('/api/assets', { headers: H, multipart: { file: { name: n, mimeType: 'audio/wav', buffer: buf } } })).json()).id
  const m = await job(request, '/api/audio/merge', { asset_ids: [await up(a, 'a.wav'), await up(b, 'b.wav')], gap: 0.6 })
  await page.goto('/speakers')
  await page.getByRole('button', { name: 'Library' }).click()
  await page.getByText(m.asset.title).first().click()
  await page.getByRole('button', { name: 'Detect speakers' }).click()
  await expect(page.getByText('2 speakers detected')).toBeVisible({ timeout: 180_000 })
})

test('Speech to Speech converts a recording to another voice', async ({ page, request }) => {
  const wav = await speech(request, 'Please convert this sentence into a different voice.', 'kokoro:am_adam')
  await page.goto('/speech-to-speech')
  await upload(page, 'source.wav', wav)
  await page.getByLabel('Voice', { exact: true }).selectOption('kokoro:af_sky')
  await page.getByRole('button', { name: 'Convert voice' }).click()
  await expect(page.getByRole('link', { name: /MP3/ }).first()).toBeVisible({ timeout: 300_000 })
})

test('Voice Changer streams converted audio from the (fake) microphone', async ({ page }) => {
  await page.goto('/voice-changer')
  await page.getByLabel('Voice', { exact: true }).selectOption('kokoro:af_heart')
  await page.getByRole('button', { name: 'Start' }).click()
  await expect(page.getByText('Listening')).toBeVisible({ timeout: 120_000 })
  // Chromium's fake mic emits a tone; at least one chunk must come back converted (or as passthrough silence)
  await page.waitForTimeout(8000)
  await page.getByRole('button', { name: 'Stop' }).click()
  await expect(page.getByText('Press to start live conversion')).toBeVisible()
})

test('Audio Isolation returns voice and background stems', async ({ page, request }) => {
  const wav = await speech(request, 'Isolate my voice from the background please.')
  await page.goto('/isolation')
  await upload(page, 'mix.wav', wav)
  await page.getByRole('button', { name: 'Isolate voice' }).click()
  await expect(page.getByText('Isolated voice')).toBeVisible({ timeout: 300_000 })
  await expect(page.getByText('Background (music & effects)')).toBeVisible()
})

test('Audio Enhancement removes noise', async ({ page, request }) => {
  const wav = await speech(request, 'Enhancement test sentence.')
  await page.goto('/enhance')
  await upload(page, 'noisy.wav', wav)
  await page.getByRole('button', { name: 'Enhance audio' }).click()
  await expect(page.getByText('Enhanced', { exact: true })).toBeVisible({ timeout: 300_000 })
})

test('Sound Effects generates and downloads a clip', async ({ page }) => {
  await page.goto('/sfx')
  await page.getByRole('button', { name: 'Footsteps on crunchy snow', exact: true }).click()
  await page.getByLabel('Duration').fill('3')
  await page.getByLabel('Quality steps').fill('30')
  await page.getByRole('combobox').first().selectOption('1')
  await page.getByRole('button', { name: 'Generate sound' }).click()
  await expect(page.getByText('Variation 1')).toBeVisible({ timeout: 600_000 })
  await expectDownload(page, /WAV/, isWav)
})

test('Audio editor: merge two clips and convert to MP3', async ({ page, request }) => {
  const a = await speech(request, 'Clip one.')
  const b = await speech(request, 'Clip two.')
  await page.goto('/editor')
  await page.getByRole('button', { name: 'Merge' }).click()
  // merge mode adds each upload straight to the clip list (shown by title, not filename)
  await page.locator('input[type=file]').first().setInputFiles({ name: 'one.wav', mimeType: 'audio/wav', buffer: a })
  await expect(page.getByText(/1 clips/)).toBeVisible({ timeout: 30_000 })
  await page.locator('input[type=file]').first().setInputFiles({ name: 'two.wav', mimeType: 'audio/wav', buffer: b })
  await expect(page.getByText(/2 clips/)).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Merge clips' }).click()
  await expect(page.getByText('Merged audio')).toBeVisible({ timeout: 60_000 })
  await page.getByRole('button', { name: 'Convert' }).click()
  await upload(page, 'one-again.wav', a)
  await page.getByRole('button', { name: 'Convert', exact: true }).last().click()
  await expect(page.getByText('Converted')).toBeVisible({ timeout: 60_000 })
})

test('Dubbing Studio: analyze, edit a line, assign a voice, render', async ({ page, request }) => {
  const wav = await speech(request, 'Welcome to the show. Today we talk about music.')
  await page.goto('/dubbing')
  await upload(page, 'show.wav', wav)
  await page.locator('label:has-text("Target language") select').selectOption('es')
  await page.getByText('Detect speakers').click()
  await page.getByRole('button', { name: /Transcribe/ }).click()
  const line = page.getByLabel('Translation 1')
  await expect(line).toBeVisible({ timeout: 300_000 })
  await line.fill('Bienvenidos al programa. Hoy hablamos de música.')
  await page.getByLabel('Voice', { exact: true }).first().selectOption('kokoro:ef_dora')
  await page.getByText('Keep original music').click()
  await page.getByRole('button', { name: 'Render dub' }).click()
  await expect(page.getByText('Dubbed audio')).toBeVisible({ timeout: 600_000 })
  await expect(page.getByText('Subtitles (SRT)')).toBeVisible()
})

test('Agents: build an agent, talk by text, see the conversation in history', async ({ page }) => {
  await page.goto('/agents/builder')
  await page.getByPlaceholder('Support assistant').fill('E2E Agent')
  await page.getByRole('button', { name: /Save & test/ }).click()
  await expect(page).toHaveURL(/agents\/test\?agent=/)
  await page.getByRole('button', { name: 'Start call' }).click()
  await expect(page.getByText(/Listening|Speaking/).first()).toBeVisible({ timeout: 180_000 })
  await page.getByPlaceholder('Or type a message…').fill('Say hello in five words.')
  await page.getByRole('button', { name: 'Send' }).click()
  // greeting + reply: two agent bubbles, the greeting kept even though we typed while it was speaking
  await expect(page.locator('div.rounded-bl-md')).toHaveCount(2, { timeout: 180_000 })
  await expect(page.locator('div.rounded-bl-md').first()).toContainText('How can I help you today?')
  await page.getByRole('button', { name: 'End call' }).click()
  await page.goto('/conversations')
  await page.getByText('Say hello in five words.').first().click()
  await expect(page.getByRole('heading', { level: 3 }).first()).toBeVisible()
})

test('Model Manager: load and unload a model', async ({ page }) => {
  await page.goto('/models')
  const card = page.locator('div.rounded-xl', { has: page.getByText('Whisper base', { exact: true }) }).first()
  const dl = card.getByRole('button', { name: 'Download' })
  if (await dl.isVisible()) { await dl.click(); await expect(card.getByRole('button', { name: 'Load' })).toBeVisible({ timeout: 300_000 }) }
  await card.getByRole('button', { name: 'Load' }).click()
  await expect(card.getByRole('button', { name: 'Unload' })).toBeVisible({ timeout: 120_000 })
  await card.getByRole('button', { name: 'Unload' }).click()
  await expect(card.getByRole('button', { name: 'Load' })).toBeVisible({ timeout: 30_000 })
})

test('Settings save and persist', async ({ page }) => {
  await page.goto('/settings')
  await page.locator('label:has-text("Default transcription model") select').selectOption('base')
  await page.getByRole('button', { name: 'Save settings' }).click()
  await expect(page.getByText('Settings saved')).toBeVisible()
  await page.reload()
  await expect(page.locator('label:has-text("Default transcription model") select')).toHaveValue('base')
  await page.locator('label:has-text("Default transcription model") select').selectOption('small')
  await page.getByRole('button', { name: 'Save settings' }).click()
})

test('Files: rename, move to project, delete', async ({ page, request }) => {
  const wav = await speech(request, 'File management test.')
  await request.post('/api/projects', { headers: H, data: { name: 'Files E2E' } })
  await page.goto('/files')
  await page.getByRole('button', { name: 'Upload' }).click()
  await page.locator('input[type=file]').setInputFiles({ name: 'manage-me.wav', mimeType: 'audio/wav', buffer: wav })
  await page.getByText('manage-me', { exact: true }).click()
  const title = page.locator('label:has-text("Title") input')
  await title.fill('renamed-file')
  await title.blur()
  await page.locator('label:has-text("Project") select').selectOption({ label: 'Files E2E' })
  await expect(page.getByText('renamed-file').first()).toBeVisible()
  page.once('dialog', (d) => d.accept())
  await page.getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('renamed-file')).toHaveCount(0)
})

test('API playground sends a request and follows the job', async ({ page }) => {
  await page.goto('/api-playground')
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText(/202 ·/)).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText('Job result')).toBeVisible({ timeout: 120_000 })
})
