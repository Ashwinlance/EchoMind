import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, FileAudio, X } from 'lucide-react'
import { useState } from 'react'
import { api, formatDuration, timeAgo } from '../lib/api'
import { useFetch } from '../lib/hooks'
import type { Asset, Job, LanguageOption, Voice } from '../lib/types'
import { AudioPlayer, DownloadMenu, FileDrop, Recorder } from './audio'
import { useToast } from './toast'
import { Badge, Button, ProgressBar, Select, Spinner, Tabs } from './ui'

const MEDIA_ACCEPT = 'audio/*,video/*,.wav,.mp3,.flac,.ogg,.m4a,.webm,.mp4,.mkv,.mov'

/** Choose an input asset by uploading, recording or picking from the library. */
export function AssetInput({ value, onChange, accept = MEDIA_ACCEPT, allowRecord = true, label = 'Input audio', video, projectId }: {
  value: Asset | null; onChange: (a: Asset | null) => void; accept?: string; allowRecord?: boolean; label?: string; video?: boolean; projectId?: string | null
}) {
  const [mode, setMode] = useState<'upload' | 'record' | 'library'>('upload')
  const [uploading, setUploading] = useState(false)
  const toast = useToast()

  const upload = async (file: File) => {
    setUploading(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      if (projectId) fd.append('project_id', projectId)
      onChange(await api.upload<Asset>('/api/assets', fd))
    } catch (e) { toast.error(e) } finally { setUploading(false) }
  }

  if (value) {
    const isVideo = value.mime.startsWith('video/')
    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-muted">{label}</span>
          <button onClick={() => onChange(null)} className="text-xs text-muted hover:text-fg inline-flex items-center gap-1"><X className="size-3" />Change</button>
        </div>
        {isVideo ? (
          <video src={`/api/assets/${value.id}/content`} controls className="w-full rounded-xl border border-line bg-black max-h-[320px]" />
        ) : (
          <AudioPlayer asset={value} title={value.title} />
        )}
        <p className="text-[11px] text-faint">{value.filename} · {formatDuration(value.duration)} · {value.mime}</p>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-muted">{label}</span>
        <Tabs value={mode} onChange={setMode} tabs={[
          { value: 'upload', label: 'Upload' },
          ...(allowRecord ? [{ value: 'record' as const, label: 'Record' }] : []),
          { value: 'library', label: 'Library' },
        ]} />
      </div>
      {mode === 'upload' && (uploading
        ? <div className="rounded-xl border border-dashed border-line-strong py-10 grid place-items-center"><Spinner className="size-5" /></div>
        : <FileDrop accept={accept} onFiles={(f) => upload(f[0])} hint={video ? 'Audio or video · MP4, MKV, MOV, WAV, MP3…' : 'WAV, MP3, FLAC, OGG, M4A, WEBM'} />)}
      {mode === 'record' && (
        <div className="rounded-xl border border-line bg-raised/40 p-5"><Recorder onRecorded={upload} /></div>
      )}
      {mode === 'library' && <AssetPicker onPick={onChange} video={video} />}
    </div>
  )
}

function AssetPicker({ onPick, video }: { onPick: (a: Asset) => void; video?: boolean }) {
  const { data, loading } = useFetch<Asset[]>('/api/assets?limit=60')
  const items = (data ?? []).filter((a) => a.mime.startsWith('audio/') || (video && a.mime.startsWith('video/')))
  if (loading) return <div className="py-8 grid place-items-center"><Spinner /></div>
  if (!items.length) return <p className="text-xs text-muted py-6 text-center">No audio files yet.</p>
  return (
    <div className="max-h-64 overflow-y-auto rounded-xl border border-line divide-y divide-line">
      {items.map((a) => (
        <button key={a.id} onClick={() => onPick(a)} className="w-full flex items-center gap-3 px-3 py-2.5 text-left hover:bg-hover">
          <FileAudio className="size-4 text-muted shrink-0" />
          <span className="text-sm truncate flex-1">{a.title}</span>
          <Badge>{a.kind}</Badge>
          <span className="text-[11px] text-faint tabular-nums">{formatDuration(a.duration)}</span>
        </button>
      ))}
    </div>
  )
}

export function VoiceSelect({ value, onChange, filter, allowNone, noneLabel = 'None' }: {
  value: string; onChange: (id: string, v?: Voice) => void; filter?: (v: Voice) => boolean; allowNone?: boolean; noneLabel?: string
}) {
  const { data } = useFetch<Voice[]>('/api/voices')
  const voices = (data ?? []).filter(filter ?? (() => true))
  const groups: Record<string, Voice[]> = {}
  voices.forEach((v) => { (groups[v.kind] ??= []).push(v) })
  const labels: Record<string, string> = { instant: 'My cloned voices', professional: 'Professional clones', designed: 'Designed voices', preset: 'Preset voices' }
  return (
    <select value={value} aria-label="Voice"
      onChange={(e) => onChange(e.target.value, voices.find((v) => v.id === e.target.value))}
      className="w-full h-9 rounded-lg bg-raised border border-line text-sm px-2.5 focus:outline-none focus:border-line-strong">
      {allowNone && <option value="">{noneLabel}</option>}
      {!allowNone && !value && <option value="">Select a voice…</option>}
      {(['instant', 'professional', 'designed', 'preset'] as const).filter((k) => groups[k]).map((k) => (
        <optgroup key={k} label={labels[k]}>
          {groups[k].map((v) => <option key={v.id} value={v.id}>{v.name}{v.accent ? ` · ${v.accent}` : ''}{v.engine ? ` (${v.engine})` : ''}</option>)}
        </optgroup>
      ))}
    </select>
  )
}

export function LanguageSelect({ task, value, onChange, auto, autoLabel = 'Auto-detect', engine }: {
  task: string; value: string; onChange: (v: string) => void; auto?: boolean; autoLabel?: string; engine?: string
}) {
  const { data } = useFetch<LanguageOption[]>(`/api/meta/languages?task=${task}${engine ? `&engine=${engine}` : ''}`)
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)} aria-label="Language"
      options={[...(auto ? [{ value: '', label: autoLabel }] : []), ...(data ?? []).map((l) => ({ value: l.code, label: l.name }))]} />
  )
}

export function JobProgress({ job, running, error, onCancel }: { job: Job | null; running: boolean; error: string | null; onCancel?: () => void }) {
  if (error) {
    return (
      <div className="flex items-start gap-2.5 rounded-xl border border-danger/30 bg-danger/5 px-4 py-3">
        <AlertTriangle className="size-4 text-danger mt-0.5 shrink-0" />
        <div className="text-sm min-w-0"><p className="font-medium text-danger">Generation failed</p><p className="text-muted text-xs mt-0.5 break-words whitespace-pre-wrap">{error}</p></div>
      </div>
    )
  }
  if (!running || !job) return null
  return (
    <div className="rounded-xl border border-line bg-raised px-4 py-3">
      <div className="flex items-center justify-between gap-3 mb-2">
        <div className="flex items-center gap-2 text-sm min-w-0"><Spinner /><span className="truncate">{job.message || (job.status === 'queued' ? 'Queued…' : 'Processing…')}</span></div>
        <div className="flex items-center gap-2">
          <span className="text-xs tabular-nums text-muted">{Math.round(job.progress * 100)}%</span>
          {onCancel && <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>}
        </div>
      </div>
      <ProgressBar value={job.progress} />
    </div>
  )
}

export function ResultAsset({ asset, label }: { asset: Asset; label?: string }) {
  const isVideo = asset.mime.startsWith('video/')
  if (isVideo) {
    return (
      <div className="rounded-xl border border-line bg-raised p-3 space-y-2">
        <div className="flex items-center justify-between"><span className="text-sm font-medium">{label ?? asset.title}</span>
          <a className="text-xs text-accent hover:underline" href={`/api/assets/${asset.id}/content?download=1`}>Download MP4</a></div>
        <video controls src={`/api/assets/${asset.id}/content`} className="w-full rounded-lg bg-black max-h-[420px]" />
      </div>
    )
  }
  if (!asset.mime.startsWith('audio/')) {
    return (
      <div className="flex items-center justify-between rounded-xl border border-line bg-raised px-4 py-3">
        <span className="text-sm">{label ?? asset.title}</span>
        <a className="text-xs text-accent hover:underline" href={`/api/assets/${asset.id}/content?download=1`}>Download {asset.filename.split('.').pop()?.toUpperCase()}</a>
      </div>
    )
  }
  return <AudioPlayer asset={asset} title={<span className="flex items-center gap-2"><CheckCircle2 className="size-3.5 text-ok" />{label ?? asset.title}</span>} actions={<DownloadMenu asset={asset} />} />
}

export function HistoryList({ kind, refreshKey, onSelect, selectedId }: { kind: string; refreshKey?: unknown; onSelect?: (a: Asset) => void; selectedId?: string }) {
  const { data, loading, reload } = useFetch<Asset[]>(`/api/assets?origin=generated&kind=${kind}&limit=30`, [refreshKey])
  const toast = useToast()
  const remove = async (id: string) => {
    try { await api.del(`/api/assets/${id}`); reload() } catch (e) { toast.error(e) }
  }
  if (loading && !data) return <div className="py-6 grid place-items-center"><Spinner /></div>
  if (!data?.length) return <p className="text-xs text-muted py-6 text-center">Nothing generated yet.</p>
  return (
    <ul className="divide-y divide-line">
      {data.map((a) => (
        <li key={a.id} className={clsx('group flex items-center gap-2 px-3 py-2.5 hover:bg-hover/60 cursor-pointer', selectedId === a.id && 'bg-hover')}
          onClick={() => onSelect?.(a)}>
          <div className="min-w-0 flex-1">
            <p className="text-[13px] truncate">{a.title}</p>
            <p className="text-[11px] text-faint">{timeAgo(a.created_at)} · {formatDuration(a.duration)}{a.meta?.voice_name ? ` · ${a.meta.voice_name}` : ''}</p>
          </div>
          <button aria-label="Delete" onClick={(e) => { e.stopPropagation(); remove(a.id) }}
            className="opacity-0 group-hover:opacity-100 text-faint hover:text-danger"><X className="size-3.5" /></button>
        </li>
      ))}
    </ul>
  )
}
