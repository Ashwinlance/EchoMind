import type { Job } from './types'

/**
 * The bundled UI talks to the local backend through the Vite proxy (dev) or the
 * same origin (production build served by FastAPI). Every request carries the
 * X-EchoMind-Client header: browsers cannot send a custom header cross-origin
 * without a CORS preflight, which the backend rejects for foreign origins.
 */
const CLIENT_HEADER = { 'X-EchoMind-Client': 'web' }

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, message: string, detail?: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

async function parse<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T
  const text = await res.text()
  let body: unknown = null
  try { body = text ? JSON.parse(text) : null } catch { body = text }
  if (!res.ok) {
    const detail = (body as { detail?: unknown })?.detail ?? body
    const msg = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map((d: { msg?: string; loc?: unknown[] }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`).join('; ')
      : `Request failed (${res.status})`
    throw new ApiError(res.status, msg, detail)
  }
  return body as T
}

export const api = {
  async get<T>(path: string): Promise<T> {
    return parse<T>(await fetch(path, { headers: CLIENT_HEADER }))
  },
  async post<T>(path: string, body?: unknown): Promise<T> {
    return parse<T>(await fetch(path, {
      method: 'POST',
      headers: { ...CLIENT_HEADER, 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    }))
  },
  async patch<T>(path: string, body: unknown): Promise<T> {
    return parse<T>(await fetch(path, {
      method: 'PATCH',
      headers: { ...CLIENT_HEADER, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }))
  },
  async del<T = void>(path: string): Promise<T> {
    return parse<T>(await fetch(path, { method: 'DELETE', headers: CLIENT_HEADER }))
  },
  async upload<T>(path: string, form: FormData): Promise<T> {
    return parse<T>(await fetch(path, { method: 'POST', headers: CLIENT_HEADER, body: form }))
  },
}

/** Poll a job until it reaches a terminal state. */
export async function waitForJob(
  jobId: string,
  onUpdate?: (job: Job) => void,
  signal?: AbortSignal,
): Promise<Job> {
  let delay = 400
  for (;;) {
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
    const job = await api.get<Job>(`/api/jobs/${jobId}`)
    onUpdate?.(job)
    if (job.status === 'succeeded') return job
    if (job.status === 'failed' || job.status === 'cancelled') {
      throw new ApiError(500, job.error || `Job ${job.status}`)
    }
    await new Promise((r) => setTimeout(r, delay))
    delay = Math.min(delay * 1.25, 1500)
  }
}

export function assetUrl(id: string, format?: 'wav' | 'mp3' | 'flac' | 'ogg', download = false): string {
  const p = new URLSearchParams()
  if (format) p.set('format', format)
  if (download) p.set('download', '1')
  const q = p.toString()
  return `/api/assets/${id}/content${q ? `?${q}` : ''}`
}

export function wsUrl(path: string): string {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}${path}`
}

export function formatBytes(n: number): string {
  if (!n) return '0 B'
  const u = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.min(u.length - 1, Math.floor(Math.log(n) / Math.log(1024)))
  return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`
}

export function formatDuration(s: number | null | undefined): string {
  if (s == null || !isFinite(s)) return '–'
  const m = Math.floor(s / 60)
  const sec = Math.floor(s % 60)
  return `${m}:${sec.toString().padStart(2, '0')}`
}

export function timeAgo(iso: string): string {
  const d = (Date.now() - new Date(iso).getTime()) / 1000
  if (d < 60) return 'just now'
  if (d < 3600) return `${Math.floor(d / 60)}m ago`
  if (d < 86400) return `${Math.floor(d / 3600)}h ago`
  return `${Math.floor(d / 86400)}d ago`
}
