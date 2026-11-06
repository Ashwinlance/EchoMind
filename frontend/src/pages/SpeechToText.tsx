import clsx from 'clsx'
import { AudioLines, Copy, Download } from 'lucide-react'
import { useState } from 'react'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, Field, PageHeader, Select, Toggle } from '../components/ui'
import { AssetInput, JobProgress, LanguageSelect } from '../components/workflow'
import { api } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Asset, Job, TranscriptSegment } from '../lib/types'

export interface TranscriptResult {
  language: string
  language_probability: number
  duration: number
  text: string
  segments: TranscriptSegment[]
  speakers: string[]
  exports: Record<string, Asset>
  model: string
}

export const SPEAKER_COLORS = ['#2dd4bf', '#a78bfa', '#f472b6', '#fbbf24', '#60a5fa', '#4ade80', '#fb923c', '#f87171']

export function fmtTs(s: number) {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = (s % 60).toFixed(1)
  return `${h ? `${h}:` : ''}${String(m).padStart(h ? 2 : 1, '0')}:${sec.padStart(4, '0')}`
}

export function TranscriptView({ result }: { result: TranscriptResult }) {
  const toast = useToast()
  return (
    <Card>
      <CardHeader title="Transcript"
        subtitle={`${result.language.toUpperCase()} (${Math.round(result.language_probability * 100)}% confidence) · ${result.segments.length} segments${result.speakers.length ? ` · ${result.speakers.length} speakers` : ''} · ${result.model}`}
        action={<div className="flex flex-wrap gap-1.5">
          <Button size="sm" variant="ghost" icon={<Copy className="size-3.5" />} onClick={() => { navigator.clipboard.writeText(result.text); toast.ok('Copied') }}>Copy</Button>
          {Object.entries(result.exports).map(([fmt, a]) => (
            <a key={fmt} href={`/api/assets/${a.id}/content?download=1`} className="inline-flex items-center gap-1 h-8 px-2.5 rounded-lg text-[12px] text-muted hover:text-fg hover:bg-hover border border-line">
              <Download className="size-3" />{fmt.toUpperCase()}</a>
          ))}
        </div>} />
      <div className="border-t border-line max-h-[560px] overflow-y-auto divide-y divide-line/60">
        {result.segments.map((s, i) => {
          const si = s.speaker ? result.speakers.indexOf(s.speaker) : -1
          return (
            <div key={i} className="flex gap-4 px-5 py-3 hover:bg-hover/40">
              <span className="text-[11px] tabular-nums text-faint w-[92px] shrink-0 pt-0.5">{fmtTs(s.start)} → {fmtTs(s.end)}</span>
              <div className="min-w-0">
                {s.speaker && <span className="text-[11px] font-semibold mr-2" style={{ color: SPEAKER_COLORS[si % SPEAKER_COLORS.length] }}>{s.speaker}</span>}
                <span className="text-sm leading-relaxed">{s.text}</span>
              </div>
            </div>
          )
        })}
      </div>
    </Card>
  )
}

export default function SpeechToText() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [language, setLanguage] = useState('')
  const [model, setModel] = useState('small')
  const [diarize, setDiarize] = useState(false)
  const [numSpeakers, setNumSpeakers] = useState('')
  const [words, setWords] = useState(true)
  const [task, setTask] = useState<'transcribe' | 'translate'>('transcribe')
  const runner = useJobRunner<TranscriptResult>()

  const run = () => asset && runner.run(() => api.post<Job>('/api/stt', {
    asset_id: asset.id, language: language || null, model_size: model, diarize, word_timestamps: words, task,
    num_speakers: numSpeakers ? Number(numSpeakers) : null,
  }))

  return (
    <div>
      <PageHeader title="Speech to Text" description="Accurate transcripts with timestamps, speaker labels and subtitle exports." badge={<Badge tone="accent">faster-whisper</Badge>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4 min-w-0">
          <Card className="p-5"><AssetInput value={asset} onChange={setAsset} label="Audio or video" video /></Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result && <TranscriptView result={runner.result} />}
        </div>
        <Card className="p-4 space-y-4 h-fit">
          <Field label="Language"><LanguageSelect task="stt" auto value={language} onChange={setLanguage} /></Field>
          <Field label="Model" hint="Larger = more accurate, slower. large-v3-turbo fits in 4 GB with int8.">
            <Select value={model} onChange={(e) => setModel(e.target.value)} options={[
              { value: 'tiny', label: 'Tiny · fastest' }, { value: 'base', label: 'Base' }, { value: 'small', label: 'Small · balanced' },
              { value: 'medium', label: 'Medium' }, { value: 'large-v3-turbo', label: 'Large v3 Turbo · best' },
            ]} />
          </Field>
          <Field label="Task">
            <Select value={task} onChange={(e) => setTask(e.target.value as 'transcribe' | 'translate')}
              options={[{ value: 'transcribe', label: 'Transcribe (original language)' }, { value: 'translate', label: 'Translate to English' }]} />
          </Field>
          <Toggle checked={words} onChange={setWords} label="Word-level timestamps" />
          <Toggle checked={diarize} onChange={setDiarize} label="Speaker diarization" />
          <div className={clsx(!diarize && 'opacity-40 pointer-events-none')}>
            <Field label="Number of speakers"><Select value={numSpeakers} onChange={(e) => setNumSpeakers(e.target.value)}
              options={[{ value: '', label: 'Detect automatically' }, ...[2, 3, 4, 5, 6].map((n) => ({ value: String(n), label: String(n) }))]} /></Field>
          </div>
          <Button variant="primary" className="w-full" icon={<AudioLines className="size-4" />} disabled={!asset} loading={runner.running} onClick={run}>Transcribe</Button>
        </Card>
      </div>
    </div>
  )
}
