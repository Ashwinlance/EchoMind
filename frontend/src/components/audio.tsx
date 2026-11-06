import clsx from 'clsx'
import { Download, Mic, Pause, Play, Square, Upload } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import WaveSurfer from 'wavesurfer.js'
import RegionsPlugin, { type Region } from 'wavesurfer.js/dist/plugins/regions.esm.js'
import { assetUrl, formatDuration } from '../lib/api'
import type { Asset } from '../lib/types'
import { Button } from './ui'

/** Waveform audio player backed by wavesurfer.js. */
export function AudioPlayer({ src, asset, compact, onRegion, regionEnabled, title, actions }: {
  src?: string
  asset?: Asset
  compact?: boolean
  regionEnabled?: boolean
  onRegion?: (r: { start: number; end: number } | null) => void
  title?: ReactNode
  actions?: ReactNode
}) {
  const url = src ?? (asset ? assetUrl(asset.id) : undefined)
  const el = useRef<HTMLDivElement>(null)
  const ws = useRef<WaveSurfer | null>(null)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(asset?.duration ?? 0)
  const [error, setError] = useState<string | null>(null)
  const onRegionRef = useRef(onRegion)
  onRegionRef.current = onRegion

  useEffect(() => {
    if (!el.current || !url) return
    setError(null)
    const w = WaveSurfer.create({
      container: el.current,
      url,
      height: compact ? 36 : 72,
      waveColor: '#3a3a44',
      progressColor: '#2dd4bf',
      cursorColor: '#ededf0',
      cursorWidth: 1,
      barWidth: 2,
      barGap: 2,
      barRadius: 2,
      normalize: true,
      fetchParams: { headers: { 'X-EchoMind-Client': 'web' } },
    })
    ws.current = w
    w.on('ready', (d) => setDuration(d))
    w.on('timeupdate', (t) => setTime(t))
    w.on('play', () => setPlaying(true))
    w.on('pause', () => setPlaying(false))
    w.on('finish', () => setPlaying(false))
    w.on('error', (e) => setError(String(e)))
    if (regionEnabled) {
      const regions = w.registerPlugin(RegionsPlugin.create())
      regions.enableDragSelection({ color: 'rgba(45,212,191,0.15)' })
      const emit = (r: Region | null) => onRegionRef.current?.(r ? { start: r.start, end: r.end } : null)
      regions.on('region-created', (r) => {
        regions.getRegions().forEach((x) => x !== r && x.remove())
        emit(r)
      })
      regions.on('region-updated', emit)
    }
    return () => { w.destroy(); ws.current = null }
  }, [url, compact, regionEnabled])

  if (!url) return null
  return (
    <div className={clsx('rounded-xl border border-line bg-raised', compact ? 'p-2' : 'p-3.5')}>
      {(title || actions) && !compact && (
        <div className="flex items-center justify-between gap-3 mb-2.5">
          <div className="text-sm font-medium truncate">{title}</div>
          <div className="flex items-center gap-1.5">{actions}</div>
        </div>
      )}
      <div className="flex items-center gap-3">
        <button type="button" aria-label={playing ? 'Pause' : 'Play'} onClick={() => ws.current?.playPause()}
          className={clsx('shrink-0 grid place-items-center rounded-full bg-fg text-bg hover:bg-white transition', compact ? 'size-8' : 'size-10')}>
          {playing ? <Pause className="size-4" fill="currentColor" /> : <Play className="size-4 ml-0.5" fill="currentColor" />}
        </button>
        <div className="flex-1 min-w-0">
          {error ? <p className="text-xs text-danger">Could not load audio: {error}</p> : <div ref={el} className="w-full" />}
        </div>
        <span className="text-[11px] tabular-nums text-muted shrink-0 w-[76px] text-right">{formatDuration(time)} / {formatDuration(duration)}</span>
        {compact && actions}
      </div>
    </div>
  )
}

export function DownloadMenu({ asset }: { asset: Asset }) {
  return (
    <div className="flex items-center gap-1">
      {(['wav', 'mp3'] as const).map((f) => (
        <a key={f} href={assetUrl(asset.id, f, true)}
          className="inline-flex items-center gap-1 h-7 px-2 rounded-md text-[12px] text-muted hover:text-fg hover:bg-hover border border-line">
          <Download className="size-3" />{f.toUpperCase()}
        </a>
      ))}
    </div>
  )
}

/** Drag & drop / click file chooser. */
export function FileDrop({ accept, onFiles, multiple, label, hint, files }: {
  accept: string; onFiles: (f: File[]) => void; multiple?: boolean; label?: string; hint?: string; files?: File[]
}) {
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setOver(true) }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); const f = Array.from(e.dataTransfer.files); if (f.length) onFiles(multiple ? f : f.slice(0, 1)) }}
      onClick={() => input.current?.click()}
      role="button" tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && input.current?.click()}
      className={clsx('rounded-xl border border-dashed px-5 py-7 text-center cursor-pointer transition-colors',
        over ? 'border-accent bg-accent/5' : 'border-line-strong hover:border-muted bg-raised/40')}>
      <input ref={input} type="file" hidden accept={accept} multiple={multiple}
        onChange={(e) => { const f = Array.from(e.target.files ?? []); if (f.length) onFiles(f); e.target.value = '' }} />
      <Upload className="size-5 mx-auto text-muted mb-2" />
      <p className="text-sm font-medium">{label ?? 'Drop a file or click to upload'}</p>
      {hint && <p className="text-xs text-faint mt-1">{hint}</p>}
      {files && files.length > 0 && (
        <div className="mt-3 flex flex-wrap justify-center gap-1.5">
          {files.map((f, i) => <span key={i} className="text-[11px] px-2 py-0.5 rounded-md bg-hover border border-line">{f.name}</span>)}
        </div>
      )}
    </div>
  )
}

/** Microphone recorder producing a WAV-compatible Blob (browser-native webm/ogg; backend converts). */
export interface RecordingInfo { seconds: number; peak: number }

const DEVICE_KEY = 'em.micDevice'
function savedDevice(): string { try { return localStorage.getItem(DEVICE_KEY) ?? '' } catch { return '' } }

/**
 * Microphone recorder with a live input-level meter, elapsed time, input-device selector and a
 * warning when the microphone delivers silence (e.g. Windows microphone privacy blocks the browser).
 */
export function Recorder({ onRecorded, maxSeconds = 120, label = 'Record' }: {
  onRecorded: (file: File, info: RecordingInfo) => void; maxSeconds?: number; label?: string
}) {
  const [rec, setRec] = useState<MediaRecorder | null>(null)
  const [secs, setSecs] = useState(0)
  const [err, setErr] = useState<string | null>(null)
  const [level, setLevel] = useState(0)
  const [silent, setSilent] = useState(false)
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [deviceId, setDeviceId] = useState(savedDevice)
  const timer = useRef<number | undefined>(undefined)
  const raf = useRef<number | undefined>(undefined)
  const ctxRef = useRef<AudioContext | null>(null)
  const peakRef = useRef(0)
  const startedAt = useRef(0)

  const loadDevices = useCallback(async () => {
    try { setDevices((await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'audioinput')) } catch { /* unsupported */ }
  }, [])
  useEffect(() => { void loadDevices() }, [loadDevices])

  const cleanup = useCallback(() => {
    window.clearInterval(timer.current)
    if (raf.current) cancelAnimationFrame(raf.current)
    void ctxRef.current?.close()
    ctxRef.current = null
  }, [])

  const stop = useCallback(() => { rec?.stop(); cleanup() }, [rec, cleanup])
  useEffect(() => { if (rec && secs >= maxSeconds) stop() }, [secs, maxSeconds, rec, stop])
  useEffect(() => cleanup, [cleanup])

  const start = async () => {
    setErr(null); setSilent(false); setLevel(0)
    peakRef.current = 0
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { deviceId: deviceId ? { exact: deviceId } : undefined, echoCancellation: false, noiseSuppression: false },
      })
      void loadDevices() // labels become available after permission is granted
      const ctx = new AudioContext()
      ctxRef.current = ctx
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 2048
      ctx.createMediaStreamSource(stream).connect(analyser)
      const buf = new Float32Array(analyser.fftSize)
      const tick = () => {
        analyser.getFloatTimeDomainData(buf)
        let peak = 0
        for (let i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i]))
        peakRef.current = Math.max(peakRef.current, peak)
        setLevel(peak)
        if (performance.now() - startedAt.current > 2000 && peakRef.current < 0.002) setSilent(true)
        else if (peakRef.current >= 0.002) setSilent(false)
        raf.current = requestAnimationFrame(tick)
      }
      const mr = new MediaRecorder(stream)
      const chunks: Blob[] = []
      mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data) }
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        const type = mr.mimeType || 'audio/webm'
        const ext = type.includes('ogg') ? 'ogg' : 'webm'
        const seconds = (performance.now() - startedAt.current) / 1000
        onRecorded(new File(chunks, `recording-${Date.now()}.${ext}`, { type }), { seconds, peak: peakRef.current })
        setRec(null); setLevel(0)
      }
      startedAt.current = performance.now()
      mr.start()
      setRec(mr)
      setSecs(0)
      timer.current = window.setInterval(() => setSecs((s) => s + 1), 1000)
      raf.current = requestAnimationFrame(tick)
    } catch (e) {
      cleanup()
      const name = (e as DOMException)?.name
      setErr(name === 'NotAllowedError' ? 'Microphone permission was denied. Allow it in the browser address bar and in Windows Settings › Privacy & security › Microphone.'
        : name === 'NotFoundError' || name === 'OverconstrainedError' ? 'No microphone found (or the selected one was unplugged).'
        : e instanceof Error ? e.message : 'Microphone unavailable')
    }
  }

  const db = level > 0 ? 20 * Math.log10(level) : -100
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        {rec ? (
          <Button variant="danger" icon={<Square className="size-3.5" fill="currentColor" />} onClick={stop}>Stop · {formatDuration(secs)}</Button>
        ) : (
          <Button icon={<Mic className="size-4" />} onClick={start}>{label}</Button>
        )}
        {rec && (
          <div className="flex items-center gap-2" aria-label="Input level">
            <span className="size-2 rounded-full bg-danger animate-pulse" />
            <div className="h-1.5 w-28 rounded-full bg-line overflow-hidden">
              <div className={`h-full transition-[width] duration-75 ${db > -3 ? 'bg-danger' : 'bg-accent'}`} style={{ width: `${Math.max(0, Math.min(100, ((db + 60) / 60) * 100))}%` }} />
            </div>
            <span className="text-[11px] tabular-nums text-faint w-14">{level > 0 ? `${db.toFixed(0)} dB` : '–∞ dB'}</span>
          </div>
        )}
        {!rec && devices.length > 1 && (
          <select aria-label="Microphone" value={deviceId} onChange={(e) => { setDeviceId(e.target.value); try { localStorage.setItem(DEVICE_KEY, e.target.value) } catch { /* ignore */ } }}
            className="h-8 max-w-[220px] rounded-md bg-raised border border-line text-[12px] px-2">
            <option value="">Default microphone</option>
            {devices.map((d, i) => <option key={d.deviceId || i} value={d.deviceId}>{d.label || `Microphone ${i + 1}`}</option>)}
          </select>
        )}
      </div>
      {rec && silent && (
        <p role="alert" className="text-xs text-warn">No sound is reaching the browser — your microphone is sending silence. Check Windows Settings › Privacy &amp; security › Microphone, the selected microphone above, and any mute switch.</p>
      )}
      {err && <p role="alert" className="text-xs text-danger">{err}</p>}
    </div>
  )
}
