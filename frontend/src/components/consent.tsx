import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Mic, RefreshCw, ShieldCheck, XCircle } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, formatBytes } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Job } from '../lib/types'
import { Recorder, type RecordingInfo } from './audio'
import { Badge, Button, Spinner } from './ui'

export interface ConsentReport {
  passed: boolean
  problems: string[]
  warnings: string[]
  transcript: string
  audio: { status: 'ok' | 'silent' | 'too_short' | 'too_quiet'; duration: number; peak_dbfs: number; rms_dbfs: number; speech_seconds: number }
  statement: { score: number; coverage: number; words: { word: string; heard: boolean }[]; missing: string[] }
  name: { score: number; tokens: { token: string; best_match: string; score: number; heard: boolean }[] }
  speaker_similarity: number | null
  thresholds: { statement: number; name: number; speaker: number }
}

const AUDIO_LABEL: Record<ConsentReport['audio']['status'], [string, 'ok' | 'warn' | 'danger']> = {
  ok: ['Audio OK', 'ok'], too_quiet: ['Very quiet', 'warn'], too_short: ['Too short', 'danger'], silent: ['Silent — no sound recorded', 'danger'],
}

/** Statement with the speaker's name highlighted. */
function StatementText({ statement, speaker }: { statement: string; speaker: string }) {
  if (!speaker.trim() || !statement.includes(speaker)) return <>{statement}</>
  const [a, b] = statement.split(speaker)
  return <>{a}<mark className="bg-accent/20 text-fg rounded px-0.5 not-italic font-semibold">{speaker}</mark>{b}</>
}

export function ConsentPanel({ speaker, statement, file, onFile, samples, onResult }: {
  speaker: string; statement: string; file: File | null; onFile: (f: File | null) => void; samples: File[]
  onResult: (r: ConsentReport | null) => void
}) {
  const [info, setInfo] = useState<RecordingInfo | null>(null)
  const [url, setUrl] = useState<string | null>(null)
  const [duration, setDuration] = useState<number | null>(null)
  const runner = useJobRunner<ConsentReport>()
  const report = runner.result
  const onResultRef = useRef(onResult)
  onResultRef.current = onResult

  useEffect(() => {
    if (!file) { setUrl(null); setDuration(null); return }
    const u = URL.createObjectURL(file)
    setUrl(u)
    return () => URL.revokeObjectURL(u)
  }, [file])

  // samples used for the voice-match preview (server re-verifies everything on create)
  const sampleKey = samples.map((s) => `${s.name}:${s.size}`).join('|')
  const previewSamples = useMemo(() => samples.filter((s) => s.size < 20 * 1024 * 1024).slice(0, 3), [sampleKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const check = () => {
    if (!file || speaker.trim().length < 2) return
    const fd = new FormData()
    fd.append('recording', file)
    fd.append('speaker_name', speaker.trim())
    fd.append('statement', statement)
    previewSamples.forEach((s) => fd.append('samples', s))
    void runner.run(() => api.upload<Job>('/api/voices/consent/check', fd))
  }

  // re-check automatically when the recording, the name or the samples change
  useEffect(() => {
    onResultRef.current(null)
    runner.setResult(null)
    if (!file || speaker.trim().length < 2) return
    const t = window.setTimeout(check, 700)
    return () => window.clearTimeout(t)
  }, [file, speaker, statement, sampleKey]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { onResultRef.current(report ?? null) }, [report])

  const shownDuration = duration && isFinite(duration) ? duration : info?.seconds ?? null

  return (
    <div className="space-y-3">
      <div>
        <p className="text-xs font-medium text-muted mb-1.5">Have the speaker read this statement aloud and record it</p>
        <blockquote className="rounded-lg bg-raised border border-line px-3.5 py-3 text-sm italic leading-relaxed">
          “<StatementText statement={statement} speaker={speaker} />”
        </blockquote>
        <p className="text-[11.5px] text-muted mt-1.5">
          The name that must be spoken: {speaker.trim() ? <strong className="text-fg">{speaker.trim()}</strong> : <span className="text-warn">enter the speaker's full name above</span>}
        </p>
      </div>

      {!file ? (
        <div className="flex flex-wrap items-start gap-3">
          <Recorder label="Record consent" maxSeconds={60} onRecorded={(f, i) => { setInfo(i); onFile(f) }} />
          <span className="text-xs text-muted pt-2">or</span>
          <label className="text-xs text-accent hover:underline cursor-pointer pt-2">upload a recording
            <input type="file" hidden accept="audio/*,.wav,.mp3,.m4a,.ogg,.webm,.flac" onChange={(e) => { const f = e.target.files?.[0]; if (f) { setInfo(null); onFile(f) } e.target.value = '' }} />
          </label>
        </div>
      ) : (
        <div className="rounded-xl border border-line bg-raised/50 p-3 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm flex items-center gap-2 min-w-0"><Mic className="size-4 text-muted shrink-0" /><span className="truncate">{file.name}</span></span>
            <div className="flex gap-1.5">
              <Button size="sm" icon={<RefreshCw className="size-3.5" />} onClick={() => { setInfo(null); onFile(null) }}>Record again</Button>
              <Button size="sm" variant="ghost" onClick={check} disabled={runner.running || speaker.trim().length < 2}>Check again</Button>
            </div>
          </div>
          {url && <audio controls src={url} className="w-full h-9" aria-label="Consent recording playback" onLoadedMetadata={(e) => setDuration(e.currentTarget.duration)} />}
          <p className="text-[11px] text-faint">
            {shownDuration != null ? `${shownDuration.toFixed(1)} s · ` : ''}{formatBytes(file.size)} · {file.type || 'audio'}
            {info && info.peak < 0.002 && <span className="text-danger"> · the microphone sent silence while recording</span>}
          </p>
        </div>
      )}

      {file && speaker.trim().length < 2 && <p className="text-xs text-warn">Enter the speaker's name to verify the recording.</p>}
      {runner.running && <p className="text-xs text-muted flex items-center gap-2"><Spinner />Transcribing and checking the consent recording…</p>}
      {runner.error && <p role="alert" className="text-xs text-danger">Could not check the recording: {runner.error}</p>}
      {report && <ConsentResult report={report} />}
    </div>
  )
}

function ConsentResult({ report: r }: { report: ConsentReport }) {
  const [audioLabel, audioTone] = AUDIO_LABEL[r.audio.status]
  return (
    <div className={clsx('rounded-xl border p-3.5 space-y-3 text-sm', r.passed ? 'border-ok/30 bg-ok/5' : 'border-danger/30 bg-danger/5')} data-testid="consent-result">
      <p className={clsx('font-medium flex items-center gap-2', r.passed ? 'text-ok' : 'text-danger')}>
        {r.passed ? <ShieldCheck className="size-4" /> : <XCircle className="size-4" />}
        {r.passed ? 'Consent recording verified' : 'Consent not verified'}
      </p>
      <div className="flex flex-wrap gap-1.5 text-[11px]">
        <Badge tone={audioTone}>{audioLabel}</Badge>
        <Badge>{r.audio.duration.toFixed(1)} s</Badge>
        <Badge>peak {r.audio.peak_dbfs < -200 ? '−∞' : r.audio.peak_dbfs.toFixed(0)} dBFS</Badge>
        <Badge>{r.audio.speech_seconds.toFixed(1)} s speech</Badge>
      </div>
      <div>
        <p className="text-xs text-muted mb-1">We heard</p>
        <p className="text-[13px]">{r.transcript ? `“${r.transcript}”` : <span className="text-danger">no words were recognized</span>}</p>
      </div>
      <div>
        <p className="text-xs text-muted mb-1">
          Statement — {Math.round(r.statement.score * 100)}% match (needs {Math.round(r.thresholds.statement * 100)}%) · words heard are shown normally, missing words are struck through
        </p>
        <p className="text-[13px] leading-relaxed" data-testid="consent-words">
          {r.statement.words.map((w, i) => (
            <span key={i} className={clsx(w.heard ? 'text-fg' : 'text-danger line-through decoration-2')} data-heard={w.heard}>{w.word} </span>
          ))}
        </p>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {r.name.tokens.map((t) => (
          <span key={t.token} className={clsx('flex items-center gap-1', t.heard ? 'text-ok' : 'text-danger')}>
            {t.heard ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />}
            name “{t.token}” {t.heard ? 'heard' : `not heard${t.best_match ? ` (closest: “${t.best_match}”)` : ''}`}
          </span>
        ))}
        {r.speaker_similarity != null && (
          <span className={clsx('flex items-center gap-1', r.speaker_similarity >= r.thresholds.speaker ? 'text-ok' : 'text-danger')}>
            {r.speaker_similarity >= r.thresholds.speaker ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />}
            same voice as samples ({r.speaker_similarity.toFixed(2)}, needs {r.thresholds.speaker.toFixed(2)})
          </span>
        )}
      </div>
      {r.problems.length > 0 && (
        <ul className="space-y-1 text-xs text-danger list-disc pl-4" role="alert">{r.problems.map((p, i) => <li key={i}>{p.charAt(0).toUpperCase() + p.slice(1)}.</li>)}</ul>
      )}
      {r.warnings?.length > 0 && (
        <ul className="space-y-1 text-xs text-warn">{r.warnings.map((w, i) => <li key={i} className="flex gap-1.5"><AlertTriangle className="size-3.5 shrink-0 mt-0.5" />{w}</li>)}</ul>
      )}
    </div>
  )
}
