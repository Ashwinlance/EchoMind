import { AlertTriangle, Palette, Save, Shuffle } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AudioPlayer } from '../components/audio'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, Field, Input, PageHeader, Select, Textarea } from '../components/ui'
import { JobProgress } from '../components/workflow'
import { api } from '../lib/api'
import { useFetch, useJobRunner } from '../lib/hooks'
import type { Asset, Job, ModelInfo, Voice } from '../lib/types'

const PROMPTS = [
  'A calm, deep male voice with a slight British accent, speaking slowly in a quiet room. Very clear audio.',
  'A bright, energetic young female voice, fast-paced and cheerful, recorded close to the microphone.',
  'An elderly male storyteller with a warm, gravelly voice, speaking slowly and expressively.',
  'A confident, professional female news presenter with a neutral accent and very clear, studio-quality audio.',
  'A soft-spoken, breathy female voice, whispering gently with a relaxed pace.',
]

export default function VoiceDesign() {
  const toast = useToast()
  const nav = useNavigate()
  const [prompt, setPrompt] = useState(PROMPTS[0])
  const [text, setText] = useState('The quick brown fox jumps over the lazy dog, and that is how every story begins.')
  const [variants, setVariants] = useState('3')
  const runner = useJobRunner<{ assets: Asset[] }>()
  const { data: models } = useFetch<ModelInfo[]>('/api/models')
  const parler = models?.find((m) => m.id === 'parler-mini')
  const [chosen, setChosen] = useState<Asset | null>(null)
  const [name, setName] = useState('')
  const [saving, setSaving] = useState(false)

  const generate = async () => {
    setChosen(null)
    await runner.run(() => api.post<Job>('/api/voices/design/preview', { description: prompt, text, variants: Number(variants) }))
  }
  const save = async () => {
    if (!chosen || !name.trim()) return
    setSaving(true)
    try {
      const v = await api.post<Voice>('/api/voices/design/save', { asset_id: chosen.id, name, description: prompt })
      toast.ok(`“${v.name}” saved — it can now be used with Chatterbox for emotion-controlled speech`)
      nav('/voices')
    } catch (e) { toast.error(e) } finally { setSaving(false) }
  }

  return (
    <div>
      <PageHeader title="Voice Design" description="Describe a voice in words. EchoMind generates candidates you can save as reusable voices."
        badge={<Badge tone="violet">Parler-TTS</Badge>} />
      {parler?.status === 'unavailable' && (
        <div className="mb-5 flex gap-3 rounded-xl border border-warn/30 bg-warn/5 px-4 py-3 text-sm">
          <AlertTriangle className="size-4 text-warn shrink-0 mt-0.5" />
          <div><p className="font-medium">Voice Design engine not installed</p>
            <p className="text-muted text-xs mt-0.5">Parler-TTS is distributed from GitHub rather than PyPI, so it is an optional install. Run <code className="text-fg">scripts\install-voice-design.ps1</code>, then restart EchoMind. {parler.error}</p></div>
        </div>
      )}
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_380px] gap-5">
        <div className="space-y-4">
          <Card className="p-5 space-y-4">
            <Field label="Voice description" hint="Describe gender, age, pitch, pace, accent, emotion and recording quality. English descriptions work best.">
              <Textarea rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
            </Field>
            <div className="flex flex-wrap gap-1.5">
              {PROMPTS.map((p, i) => <button key={i} onClick={() => setPrompt(p)} className="text-[11.5px] px-2.5 py-1 rounded-md border border-line text-muted hover:text-fg hover:bg-hover">{p.split(',')[0]}</button>)}
              <button onClick={() => setPrompt(PROMPTS[Math.floor(Math.random() * PROMPTS.length)])} className="text-[11.5px] px-2.5 py-1 rounded-md border border-line text-muted hover:text-fg hover:bg-hover inline-flex items-center gap-1"><Shuffle className="size-3" />Random</button>
            </div>
            <Field label="Preview text"><Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} /></Field>
            <div className="flex items-end justify-between gap-3">
              <Field label="Candidates" className="w-32"><Select value={variants} onChange={(e) => setVariants(e.target.value)} options={['1', '2', '3', '4'].map((v) => ({ value: v, label: v }))} /></Field>
              <Button variant="primary" icon={<Palette className="size-4" />} loading={runner.running} onClick={generate}>Generate voices</Button>
            </div>
          </Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result?.assets?.map((a, i) => (
            <div key={a.id} onClick={() => setChosen(a)} className={`rounded-xl cursor-pointer ring-2 transition ${chosen?.id === a.id ? 'ring-accent' : 'ring-transparent'}`}>
              <AudioPlayer asset={a} title={`Candidate ${i + 1}`} actions={<Button size="sm" variant={chosen?.id === a.id ? 'accent' : 'secondary'}>{chosen?.id === a.id ? 'Selected' : 'Select'}</Button>} />
            </div>
          ))}
        </div>
        <Card className="h-fit">
          <CardHeader title="Save voice" subtitle="Saved designs become reference voices for cloning engines" />
          <div className="px-5 pb-5 space-y-3">
            <Field label="Voice name"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Midnight Narrator" /></Field>
            <Button variant="primary" className="w-full" icon={<Save className="size-4" />} disabled={!chosen || !name.trim()} loading={saving} onClick={save}>
              {chosen ? 'Save to library' : 'Select a candidate first'}
            </Button>
            <p className="text-[11px] text-faint leading-relaxed">Designed voices are synthetic, so no consent recording is needed. Each candidate uses a different random seed; generate again for more options.</p>
          </div>
        </Card>
      </div>
    </div>
  )
}
