import { SpeakerIcon } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, CardHeader, Field, Input, PageHeader, Select, Slider, Textarea } from '../components/ui'
import { HistoryList, JobProgress, ResultAsset } from '../components/workflow'
import { api } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Asset, Job } from '../lib/types'

const PRESETS: Record<string, string[]> = {
  Environmental: ['Heavy rain on a tin roof with distant thunder', 'Wind howling through a forest at night', 'Ocean waves crashing on a rocky shore'],
  Cinematic: ['A deep cinematic boom with a long reverb tail', 'Sci-fi spaceship engine humming and powering up', 'A sword being drawn from a metal sheath'],
  Ambience: ['Busy coffee shop with quiet chatter and cups clinking', 'Crackling campfire with crickets chirping', 'City street traffic with distant car horns'],
  Foley: ['Footsteps on crunchy snow', 'A wooden door creaking open slowly', 'Glass shattering on a tile floor'],
}

export default function SoundEffects() {
  const [prompt, setPrompt] = useState(PRESETS.Environmental[0])
  const [negative, setNegative] = useState('low quality, distorted, music')
  const [duration, setDuration] = useState(5)
  const [steps, setSteps] = useState(100)
  const [variants, setVariants] = useState('2')
  const [seed, setSeed] = useState('')
  const [refresh, setRefresh] = useState(0)
  const runner = useJobRunner<{ assets: Asset[] }>()

  const run = async () => {
    const r = await runner.run(() => api.post<Job>('/api/sfx', {
      prompt, negative_prompt: negative, duration, steps, variants: Number(variants), seed: seed ? Number(seed) : null,
    }))
    if (r) setRefresh((x) => x + 1)
  }

  return (
    <div>
      <PageHeader title="Sound Effects" description="Generate environmental sounds, cinematic hits, ambience and foley from a text prompt." badge={<Badge tone="violet">AudioLDM 2</Badge>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4">
          <Card className="p-5 space-y-4">
            <Field label="Describe the sound"><Textarea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} /></Field>
            <div className="space-y-2">
              {Object.entries(PRESETS).map(([cat, list]) => (
                <div key={cat} className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] font-medium text-faint w-24">{cat}</span>
                  {list.map((p) => <button key={p} onClick={() => setPrompt(p)} className="text-[11.5px] px-2.5 py-1 rounded-md border border-line text-muted hover:text-fg hover:bg-hover">{p}</button>)}
                </div>
              ))}
            </div>
            <div className="flex justify-end"><Button variant="primary" icon={<SpeakerIcon className="size-4" />} loading={runner.running} disabled={!prompt.trim()} onClick={run}>Generate sound</Button></div>
          </Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result?.assets?.map((a, i) => <ResultAsset key={a.id} asset={a} label={`Variation ${i + 1}`} />)}
        </div>
        <div className="space-y-4">
          <Card className="p-4 space-y-4">
            <Slider label="Duration" value={duration} min={1} max={20} step={0.5} onChange={setDuration} format={(v) => `${v}s`} />
            <Slider label="Quality steps" value={steps} min={20} max={200} step={10} onChange={setSteps} format={(v) => `${v}`} left="Faster" right="Better" />
            <Field label="Variations"><Select value={variants} onChange={(e) => setVariants(e.target.value)} options={['1', '2', '3', '4'].map((v) => ({ value: v, label: v }))} /></Field>
            <Field label="Avoid"><Input value={negative} onChange={(e) => setNegative(e.target.value)} /></Field>
            <Field label="Seed"><Input value={seed} onChange={(e) => setSeed(e.target.value.replace(/\D/g, ''))} placeholder="Random" /></Field>
          </Card>
          <Card><CardHeader title="History" /><div className="border-t border-line max-h-[320px] overflow-y-auto"><HistoryList kind="sfx" refreshKey={refresh} /></div></Card>
        </div>
      </div>
    </div>
  )
}
