import { useCallback, useEffect, useRef, useState } from 'react'
import { api, waitForJob } from './api'
import type { Asset, Job } from './types'

/** Fetch JSON with loading/error state and a reload function. */
export function useFetch<T>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(!!path)
  const seq = useRef(0)

  const reload = useCallback(async () => {
    if (!path) return
    const n = ++seq.current
    setLoading(true)
    try {
      const d = await api.get<T>(path)
      if (n === seq.current) { setData(d); setError(null) }
    } catch (e) {
      if (n === seq.current) setError(e instanceof Error ? e.message : String(e))
    } finally {
      if (n === seq.current) setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps])

  useEffect(() => { reload() }, [reload])
  return { data, error, loading, reload, setData }
}

/** Poll an endpoint at an interval. */
export function usePoll<T>(path: string, intervalMs: number) {
  const f = useFetch<T>(path)
  useEffect(() => {
    const t = window.setInterval(() => f.reload(), intervalMs)
    return () => window.clearInterval(t)
  }, [f.reload, intervalMs]) // eslint-disable-line react-hooks/exhaustive-deps
  return f
}

/**
 * Submit a job-producing request and track it to completion.
 * `submit` must resolve to a Job (the backend returns 202 + Job for all heavy work).
 */
export function useJobRunner<R = Record<string, unknown>>() {
  const [job, setJob] = useState<Job | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<R | null>(null)
  const abort = useRef<AbortController | null>(null)

  useEffect(() => () => abort.current?.abort(), [])

  const run = useCallback(async (submit: () => Promise<Job>): Promise<R | null> => {
    abort.current?.abort()
    const ac = new AbortController()
    abort.current = ac
    setRunning(true); setError(null); setResult(null)
    try {
      const j = await submit()
      setJob(j)
      const done = await waitForJob(j.id, setJob, ac.signal)
      const r = done.result as R
      setResult(r)
      return r
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : String(e))
      return null
    } finally {
      if (abort.current === ac) setRunning(false)
    }
  }, [])

  const cancel = useCallback(async () => {
    if (job && (job.status === 'queued' || job.status === 'running')) {
      try { await api.post(`/api/jobs/${job.id}/cancel`) } catch { /* ignore */ }
    }
    abort.current?.abort()
    setRunning(false)
  }, [job])

  return { job, running, error, result, run, cancel, setResult }
}

export function resultAssets(r: Record<string, unknown> | null | undefined): Asset[] {
  if (!r) return []
  const out: Asset[] = []
  if (r.asset) out.push(r.asset as Asset)
  if (Array.isArray(r.assets)) out.push(...(r.assets as Asset[]))
  return out
}
