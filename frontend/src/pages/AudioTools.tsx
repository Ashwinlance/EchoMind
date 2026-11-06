import { Sparkles, Waves } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, CardHeader, Field, PageHeader, Select, Slider, Toggle } from '../components/ui'
import { AssetInput, HistoryList, JobProgress, ResultAsset } from '../components/workflow'
import { api } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Asset, Job } from '../lib/types'

export function AudioIsolation() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [model, setModel] = useState('htdemucs')
  const [refresh, setRefresh] = useState(0)
  const runner = useJobRunner<{ assets: Asset[] }>()
  const run = async () => {
    if (!asset) return
    if (await runner.run(() => api.post<Job>('/api/audio/isolate', { asset_id: asset.id, model }))) setRefresh((x) => x + 1)
  }
  return (
    <div>
      <PageHeader title="Audio Isolation" description="Separate voices from music, effects and background noise." badge={<Badge tone="accent">Demucs</Badge>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4">
          <Card className="p-5"><AssetInput value={asset} onChange={setAsset} video label="Mixed audio or video" /></Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result?.assets?.map((a) => <ResultAsset key={a.id} asset={a} label={String(a.meta?.stem ?? a.title)} />)}
        </div>
        <div className="space-y-4">
          <Card className="p-4 space-y-4">
            <Field label="Separation model" hint="htdemucs_ft is more accurate but ~4× slower">
              <Select value={model} onChange={(e) => setModel(e.target.value)} options={[{ value: 'htdemucs', label: 'HT-Demucs (fast)' }, { value: 'htdemucs_ft', label: 'HT-Demucs fine-tuned (best)' }]} />
            </Field>
            <Button variant="primary" className="w-full" icon={<Waves className="size-4" />} disabled={!asset} loading={runner.running} onClick={run}>Isolate voice</Button>
          </Card>
          <Card><CardHeader title="History" /><div className="border-t border-line max-h-[360px] overflow-y-auto"><HistoryList kind="isolation" refreshKey={refresh} /></div></Card>
        </div>
      </div>
    </div>
  )
}

export function AudioEnhancement() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [denoise, setDenoise] = useState(true)
  const [strength, setStrength] = useState(0.85)
  const [normalize, setNormalize] = useState(true)
  const [lufs, setLufs] = useState(-16)
  const [highpass, setHighpass] = useState(true)
  const [trimSilence, setTrimSilence] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const runner = useJobRunner<{ asset: Asset }>()
  const run = async () => {
    if (!asset) return
    const r = await runner.run(() => api.post<Job>('/api/audio/enhance', {
      asset_id: asset.id, denoise, denoise_strength: strength, normalize, target_lufs: lufs, highpass, trim_silence: trimSilence,
    }))
    if (r) setRefresh((x) => x + 1)
  }
  return (
    <div>
      <PageHeader title="Audio Enhancement" description="Remove background noise, clean up rumble and bring speech to a consistent loudness." badge={<Badge tone="accent">DeepFilterNet · FFmpeg</Badge>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4">
          <Card className="p-5"><AssetInput value={asset} onChange={setAsset} label="Noisy recording" /></Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result?.asset && <ResultAsset asset={runner.result.asset} label="Enhanced" />}
        </div>
        <div className="space-y-4">
          <Card className="p-4 space-y-4">
            <Toggle checked={denoise} onChange={setDenoise} label="Noise removal" />
            <Slider label="Noise reduction strength" value={strength} min={0.1} max={1} onChange={setStrength} disabled={!denoise} format={(v) => `${Math.round(v * 100)}%`} />
            <Toggle checked={highpass} onChange={setHighpass} label="Remove low rumble (80 Hz high-pass)" />
            <Toggle checked={normalize} onChange={setNormalize} label="Loudness normalization" />
            <Slider label="Target loudness" value={lufs} min={-30} max={-9} step={1} onChange={setLufs} disabled={!normalize} format={(v) => `${v} LUFS`} left="Quiet" right="Loud" />
            <Toggle checked={trimSilence} onChange={setTrimSilence} label="Trim leading/trailing silence" />
            <Button variant="primary" className="w-full" icon={<Sparkles className="size-4" />} disabled={!asset} loading={runner.running} onClick={run}>Enhance audio</Button>
          </Card>
          <Card><CardHeader title="History" /><div className="border-t border-line max-h-[300px] overflow-y-auto"><HistoryList kind="enhance" refreshKey={refresh} /></div></Card>
        </div>
      </div>
    </div>
  )
}
