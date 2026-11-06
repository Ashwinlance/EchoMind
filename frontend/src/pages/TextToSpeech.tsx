import { Layers, Play, Radio, Square, Wand } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, Field, Input, PageHeader, Select, Slider, Tabs, Textarea, Toggle } from '../components/ui'
import { HistoryList, JobProgress, LanguageSelect, ResultAsset, VoiceSelect } from '../components/workflow'
import { api } from '../lib/api'
import { useFetch, useJobRunner } from '../lib/hooks'
import { openAudioSocket, PcmStreamPlayer } from '../lib/stream'
import type { Asset, Job, Voice } from '../lib/types'

export interface TtsEngine {
  id: string
  name: string
  status: string
  languages: string[]
  supports_cloned_voices: boolean
  supports_preset_voices: boolean
  controls: { speed: boolean; emotion: boolean; stability: boolean; temperature: boolean; seed: boolean }
  license: string
  note: string
}

const STYLES: Record<string, { label: string; exaggeration: number; cfg: number; temperature: number; speed: number }> = {
  natural: { label: 'Natural', exaggeration: 0.5, cfg: 0.5, temperature: 0.8, speed: 1 },
  narration: { label: 'Narration', exaggeration: 0.35, cfg: 0.6, temperature: 0.7, speed: 0.95 },
  conversational: { label: 'Conversational', exaggeration: 0.55, cfg: 0.45, temperature: 0.85, speed: 1.05 },
  expressive: { label: 'Expressive', exaggeration: 0.9, cfg: 0.35, temperature: 0.9, speed: 1 },
  dramatic: { label: 'Dramatic', exaggeration: 1.3, cfg: 0.3, temperature: 0.95, speed: 0.92 },
  calm: { label: 'Calm', exaggeration: 0.25, cfg: 0.65, temperature: 0.65, speed: 0.9 },
}

const SAMPLE = `Welcome to EchoMind. Every word you hear was generated on this computer, with open models and no usage limits.

Paste a script, choose a voice, and shape the delivery with emotion and stability controls.`

export default function TextToSpeech() {
  const [params] = useSearchParams()
  const toast = useToast()
  const { data: engines } = useFetch<TtsEngine[]>('/api/tts/engines')
  const [text, setText] = useState(SAMPLE)
  const [voiceId, setVoiceId] = useState(params.get('voice') ?? '')
  const [voice, setVoice] = useState<Voice | undefined>()
  const [engineId, setEngineId] = useState('')
  const [language, setLanguage] = useState('en')
  const [style, setStyle] = useState('natural')
  const [speed, setSpeed] = useState(1)
  const [exaggeration, setExaggeration] = useState(0.5)
  const [cfg, setCfg] = useState(0.5)
  const [temperature, setTemperature] = useState(0.8)
  const [seed, setSeed] = useState('')
  const [split, setSplit] = useState<'sentence' | 'paragraph'>('sentence')
  const [stream, setStream] = useState(true)
  const [mode, setMode] = useState<'single' | 'batch'>('single')
  const [selected, setSelected] = useState<Asset | null>(null)
  const [refresh, setRefresh] = useState(0)
  const runner = useJobRunner<{ asset: Asset; assets?: Asset[] }>()
  const [streaming, setStreaming] = useState(false)
  const [streamInfo, setStreamInfo] = useState('')
  const player = useRef<PcmStreamPlayer | null>(null)
  const sock = useRef<WebSocket | null>(null)

  const { data: voices } = useFetch<Voice[]>('/api/voices')
  useEffect(() => {
    if (!voiceId && voices?.length) {
      const first = voices.find((v) => v.id === 'kokoro:af_heart') ?? voices.find((v) => v.kind === 'preset') ?? voices[0]
      setVoiceId(first.id); setVoice(first)
    } else if (voiceId && voices && !voice) setVoice(voices.find((v) => v.id === voiceId))
  }, [voices, voiceId, voice])

  // Preset voices work with every engine (cloning engines use an auto-generated reference clip);
  // cloned/designed voices need a cloning engine.
  const compatible = useMemo(() => (engines ?? []).filter((e) =>
    voice ? (voice.kind === 'preset' ? e.supports_preset_voices : e.supports_cloned_voices) : true), [engines, voice])
  useEffect(() => {
    if (!compatible.length) return
    const ok = compatible.find((e) => e.id === engineId)
    if (!ok || !ok.languages.includes(language)) {
      const native = voice?.kind === 'preset' ? compatible.find((e) => e.id === voice.engine && e.languages.includes(language)) : undefined
      const pref = native ?? compatible.find((e) => e.languages.includes(language)) ?? compatible[0]
      if (pref.id !== engineId) setEngineId(pref.id)
    }
  }, [compatible, engineId, language, voice])
  const engine = compatible.find((e) => e.id === engineId)

  useEffect(() => {
    if (voice?.language && voice.kind === 'preset') setLanguage(voice.language)
  }, [voice])

  const applyStyle = (k: string) => {
    const s = STYLES[k]; setStyle(k)
    setExaggeration(s.exaggeration); setCfg(s.cfg); setTemperature(s.temperature); setSpeed(s.speed)
  }

  const body = () => ({
    text, voice_id: voiceId, engine: engineId, language, speed,
    exaggeration, cfg_weight: cfg, temperature, seed: seed ? Number(seed) : null, split,
  })

  const stopStream = () => { sock.current?.close(); player.current?.stop(); setStreaming(false) }
  useEffect(() => () => { sock.current?.close(); player.current?.close() }, [])

  const generate = async () => {
    if (!text.trim()) return toast.error('Enter some text first')
    if (!voiceId) return toast.error('Choose a voice')
    setSelected(null)
    if (mode === 'batch') {
      const items = text.split(/\n\s*\n/).map((t) => t.trim()).filter(Boolean).map((t, i) => ({ text: t, title: `Batch ${i + 1}` }))
      const r = await runner.run(() => api.post<Job>('/api/tts/batch', { ...body(), items }))
      if (r) { toast.ok(`Generated ${r.assets?.length ?? 0} files`); setRefresh((x) => x + 1) }
      return
    }
    if (stream) {
      player.current ??= new PcmStreamPlayer()
      setStreaming(true); setStreamInfo('Connecting…')
      const t0 = performance.now()
      player.current.firstAudioAt = null
      let announced = false
      sock.current = openAudioSocket('/ws/tts', body(), {
        onStart: (sr) => { player.current!.start(sr); setStreamInfo('Generating first sentence…') },
        onAudio: (b) => {
          player.current!.push(b)
          if (!announced && player.current!.firstAudioAt) {
            announced = true
            setStreamInfo(`First audio in ${((player.current!.firstAudioAt - t0) / 1000).toFixed(1)}s`)
          }
        },
        onEvent: (e) => { if (e.type === 'progress') setStreamInfo(`Sentence ${Number(e.index) + 1} of ${e.total}`) },
        onDone: (e) => { setStreaming(false); setSelected(e.asset as Asset); setRefresh((x) => x + 1) },
        onError: (m) => { setStreaming(false); toast.error(m) },
      })
      return
    }
    const r = await runner.run(() => api.post<Job>('/api/tts', body()))
    if (r?.asset) { setSelected(r.asset); setRefresh((x) => x + 1) }
  }

  const chars = text.length
  const busy = runner.running || streaming

  return (
    <div>
      <PageHeader title="Text to Speech" description="Turn scripts into natural speech with preset, cloned or designed voices."
        actions={<Tabs value={mode} onChange={setMode} tabs={[{ value: 'single', label: 'Single' }, { value: 'batch', label: 'Batch' }]} />} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4 min-w-0">
          <Card className="p-0 overflow-hidden">
            <Textarea value={text} onChange={(e) => setText(e.target.value)} aria-label="Script"
              placeholder={mode === 'batch' ? 'Separate items with a blank line — each paragraph becomes its own file.' : 'Start typing or paste your script…'}
              className="min-h-[340px] border-0 rounded-none bg-transparent px-5 py-4 text-[15px] focus:ring-0" />
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3">
              <div className="flex items-center gap-3 text-xs text-muted">
                <span className="tabular-nums">{chars.toLocaleString()} characters</span>
                {mode === 'batch'
                  ? <Badge tone="violet"><Layers className="size-3" />{text.split(/\n\s*\n/).filter((t) => t.trim()).length} items</Badge>
                  : <Toggle checked={stream} onChange={setStream} label={<span className="text-xs inline-flex items-center gap-1"><Radio className="size-3" />Stream</span>} />}
              </div>
              <div className="flex items-center gap-2">
                {streaming && <span className="text-xs text-muted">{streamInfo}</span>}
                {streaming
                  ? <Button variant="secondary" icon={<Square className="size-3.5" fill="currentColor" />} onClick={stopStream}>Stop</Button>
                  : <Button variant="primary" loading={runner.running} icon={<Play className="size-4" fill="currentColor" />} onClick={generate}
                    disabled={busy || !voiceId || !engineId || !text.trim()} title={!voiceId ? 'Loading voices…' : undefined}>
                    {mode === 'batch' ? 'Generate batch' : 'Generate speech'}
                  </Button>}
              </div>
            </div>
          </Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {selected && <ResultAsset asset={selected} />}
          {runner.result?.assets && mode === 'batch' && (
            <div className="space-y-2">{runner.result.assets.map((a) => <ResultAsset key={a.id} asset={a} />)}</div>
          )}
          <Card>
            <CardHeader title="History" subtitle="Your recent text-to-speech generations" />
            <div className="border-t border-line max-h-[340px] overflow-y-auto">
              <HistoryList kind="tts" refreshKey={refresh} onSelect={setSelected} selectedId={selected?.id} />
            </div>
          </Card>
        </div>

        <aside className="space-y-4">
          <Card className="p-4 space-y-4">
            <Field label="Voice"><VoiceSelect value={voiceId} onChange={(id, v) => { setVoiceId(id); setVoice(v) }} /></Field>
            <Field label="Model" hint={engine?.note}>
              <Select value={engineId} onChange={(e) => setEngineId(e.target.value)}
                options={compatible.map((e) => ({ value: e.id, label: `${e.name}${e.status !== 'loaded' && e.status !== 'installed' ? ` · ${e.status.replace('_', ' ')}` : ''}` }))} />
            </Field>
            <Field label="Language"><LanguageSelect task="tts" engine={engineId} value={language} onChange={setLanguage} /></Field>
            <Field label="Speaking style">
              <div className="grid grid-cols-3 gap-1.5">
                {Object.entries(STYLES).map(([k, s]) => (
                  <button key={k} onClick={() => applyStyle(k)}
                    className={`h-8 rounded-md text-[12px] border transition ${style === k ? 'border-accent/50 bg-accent/10 text-fg' : 'border-line text-muted hover:text-fg hover:bg-hover'}`}>{s.label}</button>
                ))}
              </div>
            </Field>
          </Card>
          <Card className="p-4 space-y-5">
            <div className="flex items-center gap-2 text-xs font-semibold"><Wand className="size-3.5 text-accent" />Voice settings</div>
            <Slider label="Speed" value={speed} min={0.5} max={2} step={0.05} onChange={setSpeed} format={(v) => `${v.toFixed(2)}×`} left="Slower" right="Faster" disabled={!engine?.controls.speed} />
            <Slider label="Emotion intensity" value={exaggeration} min={0.25} max={2} onChange={setExaggeration} left="Flat" right="Exaggerated" disabled={!engine?.controls.emotion} />
            <Slider label="Stability" value={cfg} min={0} max={1} onChange={setCfg} left="Variable" right="Stable" disabled={!engine?.controls.stability} />
            <Slider label="Creativity" value={temperature} min={0.05} max={1.5} onChange={setTemperature} left="Consistent" right="Varied" disabled={!engine?.controls.temperature} />
            <div className="grid grid-cols-2 gap-3">
              <Field label="Chunking">
                <Select value={split} onChange={(e) => setSplit(e.target.value as 'sentence' | 'paragraph')} options={[{ value: 'sentence', label: 'By sentence' }, { value: 'paragraph', label: 'By paragraph' }]} />
              </Field>
              <Field label="Seed"><Input value={seed} onChange={(e) => setSeed(e.target.value.replace(/\D/g, ''))} placeholder="Random" disabled={!engine?.controls.seed} /></Field>
            </div>
            {engine && !engine.controls.emotion && <p className="text-[11px] text-faint">{engine.name} supports speed only. Choose a cloned or designed voice for emotion and stability controls.</p>}
          </Card>
        </aside>
      </div>
    </div>
  )
}
