import { Captions, Clapperboard, Languages, Users } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge, Button, Card, CardHeader, Field, Input, PageHeader, Select, Toggle } from '../components/ui'
import { AssetInput, JobProgress, LanguageSelect, ResultAsset, VoiceSelect } from '../components/workflow'
import { api } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Asset, Job } from '../lib/types'
import { fmtTs, SPEAKER_COLORS, TranscriptView, type TranscriptResult } from './SpeechToText'

interface DubSegment { start: number; end: number; speaker: string | null; text: string; translation: string }
interface AnalyzeResult { source_language: string; target_language: string; segments: DubSegment[]; speakers: string[] }
interface RenderResult { assets: Asset[]; audio_asset: Asset; video_asset: Asset | null; srt_asset: Asset; timing: { stretched: number; max_ratio: number } }

function RenderOptions({ keepBg, setKeepBg, burn, setBurn, isVideo }: { keepBg: boolean; setKeepBg: (v: boolean) => void; burn: boolean; setBurn: (v: boolean) => void; isVideo: boolean }) {
  return (
    <div className="space-y-3">
      <Toggle checked={keepBg} onChange={setKeepBg} label={<span className="text-sm">Keep original music &amp; effects <span className="text-faint">(Demucs)</span></span>} />
      {isVideo && <Toggle checked={burn} onChange={setBurn} label="Burn subtitles into video" />}
    </div>
  )
}

export function DubbingStudio() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [src, setSrc] = useState('')
  const [tgt, setTgt] = useState('hi')
  const [diarize, setDiarize] = useState(true)
  const [segments, setSegments] = useState<DubSegment[]>([])
  const [speakers, setSpeakers] = useState<string[]>([])
  const [voices, setVoices] = useState<Record<string, string>>({})
  const [keepBg, setKeepBg] = useState(true)
  const [burn, setBurn] = useState(false)
  const analyze = useJobRunner<AnalyzeResult>()
  const render = useJobRunner<RenderResult>()

  useEffect(() => {
    if (!analyze.result) return
    setSegments(analyze.result.segments); setSpeakers(analyze.result.speakers)
    setVoices(Object.fromEntries(analyze.result.speakers.map((s) => [s, 'clone'])))
  }, [analyze.result])

  const isVideo = !!asset?.mime.startsWith('video/')
  const doAnalyze = () => asset && analyze.run(() => api.post<Job>('/api/dubbing/analyze', { asset_id: asset.id, source_language: src || null, target_language: tgt, diarize }))
  const doRender = () => asset && render.run(() => api.post<Job>('/api/dubbing/render', {
    asset_id: asset.id, target_language: tgt, segments, voice_assignments: voices, keep_background: keepBg, burn_subtitles: burn,
  }))

  return (
    <div>
      <PageHeader title="Dubbing Studio" description="Transcribe, translate, review every line, assign voices per speaker, then render a synchronized dub."
        badge={<Badge tone="accent">Whisper · LLM · Chatterbox</Badge>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4 min-w-0">
          <Card className="p-5"><AssetInput value={asset} onChange={(a) => { setAsset(a); setSegments([]) }} video label="Video or audio to dub" /></Card>
          <JobProgress job={analyze.job} running={analyze.running} error={analyze.error} onCancel={analyze.cancel} />
          {segments.length > 0 && (
            <Card>
              <CardHeader title="Timeline" subtitle={`${segments.length} segments · ${analyze.result?.source_language.toUpperCase()} → ${tgt.toUpperCase()} · edit translations before rendering`} />
              <div className="border-t border-line max-h-[520px] overflow-y-auto divide-y divide-line/60">
                {segments.map((s, i) => (
                  <div key={i} className="grid grid-cols-[88px_1fr] gap-3 px-4 py-3">
                    <div className="text-[11px] text-faint tabular-nums pt-1">
                      {fmtTs(s.start)}<br />{fmtTs(s.end)}
                      {s.speaker && <p className="mt-1 font-semibold" style={{ color: SPEAKER_COLORS[speakers.indexOf(s.speaker) % SPEAKER_COLORS.length] }}>{s.speaker}</p>}
                    </div>
                    <div className="space-y-1.5 min-w-0">
                      <p className="text-xs text-muted">{s.text}</p>
                      <Input value={s.translation} aria-label={`Translation ${i + 1}`}
                        onChange={(e) => setSegments((x) => x.map((y, j) => j === i ? { ...y, translation: e.target.value } : y))} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}
          <JobProgress job={render.job} running={render.running} error={render.error} onCancel={render.cancel} />
          {render.result && (
            <div className="space-y-2">
              {render.result.video_asset && <ResultAsset asset={render.result.video_asset} label="Dubbed video" />}
              <ResultAsset asset={render.result.audio_asset} label="Dubbed audio" />
              <ResultAsset asset={render.result.srt_asset} label="Subtitles (SRT)" />
              {render.result.timing.stretched > 0 && <p className="text-xs text-muted">{render.result.timing.stretched} line(s) were time-compressed to fit their slot (max {render.result.timing.max_ratio.toFixed(2)}×). Shorten those translations for more natural pacing.</p>}
            </div>
          )}
        </div>
        <div className="space-y-4">
          <Card className="p-4 space-y-4">
            <p className="text-xs font-semibold flex items-center gap-1.5"><Languages className="size-3.5 text-accent" />1 · Languages</p>
            <Field label="Source language"><LanguageSelect task="stt" auto value={src} onChange={setSrc} /></Field>
            <Field label="Target language"><LanguageSelect task="dub" value={tgt} onChange={setTgt} /></Field>
            <Toggle checked={diarize} onChange={setDiarize} label="Detect speakers" />
            <Button variant="primary" className="w-full" disabled={!asset} loading={analyze.running} onClick={doAnalyze}>Transcribe &amp; translate</Button>
          </Card>
          {speakers.length > 0 && (
            <Card className="p-4 space-y-3">
              <p className="text-xs font-semibold flex items-center gap-1.5"><Users className="size-3.5 text-accent" />2 · Voices</p>
              {speakers.map((s) => (
                <Field key={s} label={s}>
                  <VoiceSelect value={voices[s] === 'clone' ? '' : voices[s] ?? ''} allowNone noneLabel="Clone original speaker"
                    onChange={(id) => setVoices((v) => ({ ...v, [s]: id || 'clone' }))} />
                </Field>
              ))}
              <p className="text-[11px] text-faint">“Clone original speaker” uses that speaker's own audio from this file as the reference, so only use it on content you have rights to.</p>
            </Card>
          )}
          {segments.length > 0 && (
            <Card className="p-4 space-y-4">
              <p className="text-xs font-semibold flex items-center gap-1.5"><Clapperboard className="size-3.5 text-accent" />3 · Render</p>
              <RenderOptions keepBg={keepBg} setKeepBg={setKeepBg} burn={burn} setBurn={setBurn} isVideo={isVideo} />
              <Button variant="primary" className="w-full" loading={render.running} onClick={doRender}>Render dub</Button>
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}

export function VideoTranslation() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [tgt, setTgt] = useState('es')
  const [voiceId, setVoiceId] = useState('')
  const [keepBg, setKeepBg] = useState(true)
  const [burn, setBurn] = useState(true)
  const runner = useJobRunner<RenderResult>()
  return (
    <div>
      <PageHeader title="Video Translation" description="One click: translate a video into another language with dubbed speech and subtitles." />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4 min-w-0">
          <Card className="p-5"><AssetInput value={asset} onChange={setAsset} video allowRecord={false} label="Video" /></Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result?.video_asset && <ResultAsset asset={runner.result.video_asset} label="Translated video" />}
          {runner.result && <ResultAsset asset={runner.result.audio_asset} label="Translated audio" />}
          {runner.result && <ResultAsset asset={runner.result.srt_asset} label="Subtitles (SRT)" />}
        </div>
        <Card className="p-4 space-y-4 h-fit">
          <Field label="Translate to"><LanguageSelect task="dub" value={tgt} onChange={setTgt} /></Field>
          <Field label="Voice"><VoiceSelect value={voiceId} allowNone noneLabel="Clone each original speaker" onChange={(id) => setVoiceId(id)} /></Field>
          <RenderOptions keepBg={keepBg} setKeepBg={setKeepBg} burn={burn} setBurn={setBurn} isVideo />
          <Button variant="primary" className="w-full" icon={<Languages className="size-4" />} disabled={!asset} loading={runner.running}
            onClick={() => asset && runner.run(() => api.post<Job>('/api/dubbing/auto', { asset_id: asset.id, target_language: tgt, voice_id: voiceId || null, keep_background: keepBg, burn_subtitles: burn }))}>
            Translate video</Button>
        </Card>
      </div>
    </div>
  )
}

export function SubtitleGenerator() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [src, setSrc] = useState('')
  const [translateTo, setTranslateTo] = useState('')
  const [burn, setBurn] = useState(false)
  const [maxChars, setMaxChars] = useState('42')
  const runner = useJobRunner<TranscriptResult & { video_asset?: Asset | null }>()
  const isVideo = !!asset?.mime.startsWith('video/')
  return (
    <div>
      <PageHeader title="Subtitle Generator" description="Generate SRT and WebVTT captions, optionally translated and burned into the video." />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4 min-w-0">
          <Card className="p-5"><AssetInput value={asset} onChange={setAsset} video label="Video or audio" /></Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result?.video_asset && <ResultAsset asset={runner.result.video_asset} label="Captioned video" />}
          {runner.result && <TranscriptView result={runner.result} />}
        </div>
        <Card className="p-4 space-y-4 h-fit">
          <Field label="Spoken language"><LanguageSelect task="stt" auto value={src} onChange={setSrc} /></Field>
          <Field label="Translate subtitles to">
            <LanguageSelect task="translate" auto autoLabel="Keep original language" value={translateTo} onChange={setTranslateTo} />
          </Field>
          <Field label="Max characters per line"><Select value={maxChars} onChange={(e) => setMaxChars(e.target.value)} options={['32', '42', '56', '80'].map((v) => ({ value: v, label: v }))} /></Field>
          {isVideo && <Toggle checked={burn} onChange={setBurn} label="Burn into video" />}
          <Button variant="primary" className="w-full" icon={<Captions className="size-4" />} disabled={!asset} loading={runner.running}
            onClick={() => asset && runner.run(() => api.post<Job>('/api/subtitles', { asset_id: asset.id, language: src || null, translate_to: translateTo || null, burn_in: burn && isVideo, max_chars: Number(maxChars) }))}>
            Generate subtitles</Button>
        </Card>
      </div>
    </div>
  )
}

interface DiarizeResult { duration: number; speakers: { id: string; total: number }[]; segments: { start: number; end: number; speaker: string }[]; method: string }

export function SpeakerDetection() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [n, setN] = useState('')
  const runner = useJobRunner<DiarizeResult>()
  const r = runner.result
  return (
    <div>
      <PageHeader title="Speaker Detection" description="Find who spoke when. Produces a speaker timeline you can export." badge={<Badge tone="accent">SpeechBrain ECAPA</Badge>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4 min-w-0">
          <Card className="p-5"><AssetInput value={asset} onChange={setAsset} video label="Conversation audio or video" /></Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {r && (
            <Card>
              <CardHeader title={`${r.speakers.length} speakers detected`} subtitle={r.method} />
              <div className="px-5 pb-5 space-y-4">
                {r.speakers.map((s, i) => (
                  <div key={s.id}>
                    <div className="flex justify-between text-xs mb-1"><span className="font-semibold" style={{ color: SPEAKER_COLORS[i % SPEAKER_COLORS.length] }}>{s.id}</span>
                      <span className="text-muted tabular-nums">{s.total.toFixed(1)}s · {Math.round((s.total / r.duration) * 100)}%</span></div>
                    <div className="relative h-5 rounded bg-raised border border-line overflow-hidden">
                      {r.segments.filter((g) => g.speaker === s.id).map((g, j) => (
                        <div key={j} className="absolute inset-y-0" title={`${fmtTs(g.start)} – ${fmtTs(g.end)}`}
                          style={{ left: `${(g.start / r.duration) * 100}%`, width: `${Math.max(0.2, ((g.end - g.start) / r.duration) * 100)}%`, background: SPEAKER_COLORS[i % SPEAKER_COLORS.length] }} />
                      ))}
                    </div>
                  </div>
                ))}
                <div className="flex justify-between text-[10px] text-faint"><span>0:00</span><span>{fmtTs(r.duration)}</span></div>
                <div className="max-h-[320px] overflow-y-auto rounded-lg border border-line divide-y divide-line text-xs">
                  {r.segments.map((g, j) => (
                    <div key={j} className="flex gap-3 px-3 py-1.5"><span className="tabular-nums text-faint w-40">{fmtTs(g.start)} – {fmtTs(g.end)}</span>
                      <span style={{ color: SPEAKER_COLORS[r.speakers.findIndex((s) => s.id === g.speaker) % SPEAKER_COLORS.length] }}>{g.speaker}</span></div>
                  ))}
                </div>
                <Button size="sm" onClick={() => {
                  const rttm = r.segments.map((g) => `SPEAKER ${asset?.title ?? 'audio'} 1 ${g.start.toFixed(3)} ${(g.end - g.start).toFixed(3)} <NA> <NA> ${g.speaker} <NA> <NA>`).join('\n')
                  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([rttm], { type: 'text/plain' })); a.download = 'speakers.rttm'; a.click()
                }}>Export RTTM</Button>
              </div>
            </Card>
          )}
        </div>
        <Card className="p-4 space-y-4 h-fit">
          <Field label="Number of speakers"><Select value={n} onChange={(e) => setN(e.target.value)} options={[{ value: '', label: 'Detect automatically' }, ...[1, 2, 3, 4, 5, 6, 8].map((x) => ({ value: String(x), label: String(x) }))]} /></Field>
          <Button variant="primary" className="w-full" icon={<Users className="size-4" />} disabled={!asset} loading={runner.running}
            onClick={() => asset && runner.run(() => api.post<Job>('/api/diarize', { asset_id: asset.id, num_speakers: n ? Number(n) : null }))}>Detect speakers</Button>
        </Card>
      </div>
    </div>
  )
}
