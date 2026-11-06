import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, assetUrl, formatBytes, formatDuration, timeAgo, waitForJob } from './api'
import { concatPcm } from './mic'

describe('formatters', () => {
  it('formats bytes', () => {
    expect(formatBytes(0)).toBe('0 B')
    expect(formatBytes(1536)).toBe('1.5 KB')
    expect(formatBytes(4 * 1024 ** 3)).toBe('4.0 GB')
  })
  it('formats durations', () => {
    expect(formatDuration(null)).toBe('–')
    expect(formatDuration(65.4)).toBe('1:05')
  })
  it('formats relative time', () => {
    expect(timeAgo(new Date().toISOString())).toBe('just now')
    expect(timeAgo(new Date(Date.now() - 3 * 3600_000).toISOString())).toBe('3h ago')
  })
  it('builds asset urls', () => {
    expect(assetUrl('abc')).toBe('/api/assets/abc/content')
    expect(assetUrl('abc', 'mp3', true)).toBe('/api/assets/abc/content?format=mp3&download=1')
  })
  it('concatenates pcm buffers', () => {
    const out = concatPcm([new Int16Array([1, 2]), new Int16Array([3])])
    expect(Array.from(out)).toEqual([1, 2, 3])
  })
})

describe('api client', () => {
  afterEach(() => vi.restoreAllMocks())

  it('sends the local client header and parses JSON', async () => {
    const f = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ ok: 1 }), { status: 200 }))
    expect(await api.post('/api/x', { a: 1 })).toEqual({ ok: 1 })
    const init = f.mock.calls[0][1] as RequestInit
    expect((init.headers as Record<string, string>)['X-EchoMind-Client']).toBe('web')
    expect(init.body).toBe('{"a":1}')
  })

  it('turns FastAPI validation errors into readable messages', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
      detail: [{ loc: ['body', 'speed'], msg: 'Input should be less than or equal to 2' }],
    }), { status: 422 }))
    await expect(api.post('/api/tts', {})).rejects.toThrow('speed: Input should be less than or equal to 2')
  })

  it('waitForJob resolves on success and throws on failure', async () => {
    const seq = [{ id: 'j', status: 'running' }, { id: 'j', status: 'succeeded', result: { x: 1 } }]
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify(seq.shift())))
    const done = await waitForJob('j')
    expect(done.result).toEqual({ x: 1 })
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ id: 'j', status: 'failed', error: 'boom' })))
    await expect(waitForJob('j')).rejects.toBeInstanceOf(ApiError)
  })
})
