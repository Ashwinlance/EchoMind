import { ArrowDown, ArrowUp, Combine, Scissors, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { AudioPlayer } from '../components/audio'
import { useToast } from '../components/toast'
import { Button, Card, CardHeader, Field, Input, PageHeader, Select, Slider, Tabs } from '../components/ui'
import { AssetInput, JobProgress, ResultAsset } from '../components/workflow'
import { api, formatDuration } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Asset, Job } from '../lib/types'

type Op =
  | { op: 'trim'; start: number; end: number }
  | { op: 'cut'; start: number; end: number }
  | { op: 'fade'; fade_in: number; fade_out: number }
  | { op: 'gain'; db: number }
  | { op: 'normalize'; target_lufs: number }
  | { op: 'speed'; factor: number }
  | { op: 'reverse' }
  | { op: 'silence'; start: number; end: number }

function describe(o: Op) {
  switch (o.op) {
    case 'trim': return `Keep ${o.start.toFixed(2)}s – ${o.end.toFixed(2)}s`
    case 'cut': return `Delete ${o.start.toFixed(2)}s – ${o.end.toFixed(2)}s`
    case 'silence': return `Silence ${o.start.toFixed(2)}s – ${o.end.toFixed(2)}s`
    case 'fade': return `Fade in ${o.fade_in}s / out ${o.fade_out}s`
    case 'gain': return `Gain ${o.db > 0 ? '+' : ''}${o.db} dB`
    case 'normalize': return `Normalize to ${o.target_lufs} LUFS`
    case 'speed': return `Speed ${o.factor}×`
    case 'reverse': return 'Reverse'
  }
}

export default function AudioEditor() {
  const [mode, setMode] = useState<'edit' | 'merge' | 'convert'>('edit')
  return (
    <div>
      <PageHeader title="Audio Editor" description="Trim, cut, fade, merge and convert audio. Every edit renders a new file; originals are never modified."
        actions={<Tabs value={mode} onChange={setMode} tabs={[{ value: 'edit', label: 'Edit' }, { value: 'merge', label: 'Merge' }, { value: 'convert', label: 'Convert' }]} />} />
      {mode === 'edit' && <EditPanel />}
      {mode === 'merge' && <MergePanel />}
      {mode === 'convert' && <ConvertPanel />}
    </div>
  )
}

function EditPanel() {
  const toast = useToast()
  const [asset, setAsset] = useState<Asset | null>(null)
  const [region, setRegion] = useState<{ start: number; end: number } | null>(null)
  const [ops, setOps] = useState<Op[]>([])
  const [gain, setGain] = useState(3)
  const [fadeIn, setFadeIn] = useState(0.5)
  const [fadeOut, setFadeOut] = useState(1)
  const [speed, setSpeed] = useState(1.1)
  const runner = useJobRunner<{ asset: Asset }>()

  const add = (o: Op) => setOps((x) => [...x, o])
  const needRegion = (f: (r: { start: number; end: number }) => Op) => () => region ? add(f(region)) : toast.info('Drag across the waveform to select a region first')

  const render = async () => {
    if (!asset || !ops.length) return
    const r = await runner.run(() => api.post<Job>('/api/audio/edit', { asset_id: asset.id, ops }))
    if (r?.asset) toast.ok('Rendered a new file')
  }

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
      <div className="space-y-4 min-w-0">
        {asset ? (
          <Card className="p-4 space-y-3">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium truncate">{asset.title}</p>
              <button className="text-xs text-muted hover:text-fg inline-flex items-center gap-1" onClick={() => { setAsset(null); setOps([]); setRegion(null) }}><X className="size-3" />Close</button>
            </div>
            <AudioPlayer asset={asset} regionEnabled onRegion={setRegion} />
            <p className="text-xs text-muted">{region ? `Selection: ${region.start.toFixed(2)}s – ${region.end.toFixed(2)}s (${(region.end - region.start).toFixed(2)}s)` : 'Drag across the waveform to select a region.'}</p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" icon={<Scissors className="size-3.5" />} onClick={needRegion((r) => ({ op: 'trim', ...r }))}>Trim to selection</Button>
              <Button size="sm" icon={<Trash2 className="size-3.5" />} onClick={needRegion((r) => ({ op: 'cut', ...r }))}>Delete selection</Button>
              <Button size="sm" onClick={needRegion((r) => ({ op: 'silence', ...r }))}>Silence selection</Button>
              <Button size="sm" onClick={() => add({ op: 'reverse' })}>Reverse</Button>
              <Button size="sm" onClick={() => add({ op: 'normalize', target_lufs: -16 })}>Normalize</Button>
            </div>
          </Card>
        ) : <Card className="p-5"><AssetInput value={asset} onChange={setAsset} label="Audio to edit" /></Card>}
        <JobProgress job={runner.job} running={runner.running} error={runner.error} />
        {runner.result?.asset && <ResultAsset asset={runner.result.asset} label="Edited audio" />}
      </div>
      <div className="space-y-4">
        <Card className="p-4 space-y-4">
          <Slider label="Gain" value={gain} min={-20} max={20} step={1} onChange={setGain} format={(v) => `${v > 0 ? '+' : ''}${v} dB`} />
          <Button size="sm" className="w-full" onClick={() => add({ op: 'gain', db: gain })} disabled={!asset}>Add gain</Button>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Fade in (s)"><Input type="number" min={0} step={0.1} value={fadeIn} onChange={(e) => setFadeIn(Number(e.target.value))} /></Field>
            <Field label="Fade out (s)"><Input type="number" min={0} step={0.1} value={fadeOut} onChange={(e) => setFadeOut(Number(e.target.value))} /></Field>
          </div>
          <Button size="sm" className="w-full" onClick={() => add({ op: 'fade', fade_in: fadeIn, fade_out: fadeOut })} disabled={!asset}>Add fades</Button>
          <Slider label="Speed (pitch preserved)" value={speed} min={0.5} max={2} step={0.05} onChange={setSpeed} format={(v) => `${v.toFixed(2)}×`} />
          <Button size="sm" className="w-full" onClick={() => add({ op: 'speed', factor: speed })} disabled={!asset}>Add speed change</Button>
        </Card>
        <Card>
          <CardHeader title="Edit chain" subtitle="Applied top to bottom" action={ops.length > 0 && <button className="text-xs text-muted hover:text-fg" onClick={() => setOps([])}>Clear</button>} />
          <div className="px-4 pb-4 space-y-2">
            {ops.length === 0 && <p className="text-xs text-faint">No edits yet.</p>}
            {ops.map((o, i) => (
              <div key={i} className="flex items-center justify-between rounded-lg bg-raised border border-line px-3 py-2 text-[13px]">
                <span>{i + 1}. {describe(o)}</span>
                <button aria-label="Remove" onClick={() => setOps((x) => x.filter((_, j) => j !== i))} className="text-faint hover:text-danger"><X className="size-3.5" /></button>
              </div>
            ))}
            <Button variant="primary" className="w-full mt-2" disabled={!asset || !ops.length} loading={runner.running} onClick={render}>Render</Button>
          </div>
        </Card>
      </div>
    </div>
  )
}

function MergePanel() {
  const [items, setItems] = useState<Asset[]>([])
  const [adding, setAdding] = useState<Asset | null>(null)
  const [crossfade, setCrossfade] = useState(0)
  const [gap, setGap] = useState(0)
  const runner = useJobRunner<{ asset: Asset }>()
  const move = (i: number, d: number) => setItems((x) => { const y = [...x]; const [it] = y.splice(i, 1); y.splice(i + d, 0, it); return y })
  return (
    <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
      <div className="space-y-4">
        <Card className="p-5"><AssetInput value={adding} onChange={(a) => { if (a) { setItems((x) => [...x, a]); setAdding(null) } }} label="Add a clip" /></Card>
        <Card>
          <CardHeader title="Clips" subtitle={`${items.length} clips · ${formatDuration(items.reduce((s, a) => s + (a.duration ?? 0), 0))} total`} />
          <div className="px-4 pb-4 space-y-2">
            {items.map((a, i) => (
              <div key={`${a.id}-${i}`} className="flex items-center gap-2 rounded-lg bg-raised border border-line px-3 py-2 text-[13px]">
                <span className="flex-1 truncate">{i + 1}. {a.title}</span>
                <span className="text-faint text-[11px]">{formatDuration(a.duration)}</span>
                <button aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)} className="text-faint hover:text-fg disabled:opacity-30"><ArrowUp className="size-3.5" /></button>
                <button aria-label="Move down" disabled={i === items.length - 1} onClick={() => move(i, 1)} className="text-faint hover:text-fg disabled:opacity-30"><ArrowDown className="size-3.5" /></button>
                <button aria-label="Remove" onClick={() => setItems((x) => x.filter((_, j) => j !== i))} className="text-faint hover:text-danger"><X className="size-3.5" /></button>
              </div>
            ))}
            {!items.length && <p className="text-xs text-faint">Add at least two clips.</p>}
          </div>
        </Card>
        <JobProgress job={runner.job} running={runner.running} error={runner.error} />
        {runner.result?.asset && <ResultAsset asset={runner.result.asset} label="Merged audio" />}
      </div>
      <Card className="p-4 space-y-4 h-fit">
        <Slider label="Crossfade" value={crossfade} min={0} max={3} step={0.1} onChange={(v) => { setCrossfade(v); if (v) setGap(0) }} format={(v) => `${v.toFixed(1)}s`} />
        <Slider label="Gap between clips" value={gap} min={0} max={3} step={0.1} onChange={(v) => { setGap(v); if (v) setCrossfade(0) }} format={(v) => `${v.toFixed(1)}s`} />
        <Button variant="primary" className="w-full" icon={<Combine className="size-4" />} disabled={items.length < 2} loading={runner.running}
          onClick={() => runner.run(() => api.post<Job>('/api/audio/merge', { asset_ids: items.map((a) => a.id), crossfade, gap }))}>Merge clips</Button>
      </Card>
    </div>
  )
}

function ConvertPanel() {
  const [asset, setAsset] = useState<Asset | null>(null)
  const [format, setFormat] = useState('mp3')
  const [rate, setRate] = useState('44100')
  const [channels, setChannels] = useState('1')
  const [bitrate, setBitrate] = useState('192k')
  const runner = useJobRunner<{ asset: Asset }>()
  return (
    <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
      <div className="space-y-4">
        <Card className="p-5"><AssetInput value={asset} onChange={setAsset} video label="Source audio or video" /></Card>
        <JobProgress job={runner.job} running={runner.running} error={runner.error} />
        {runner.result?.asset && <ResultAsset asset={runner.result.asset} label="Converted" />}
      </div>
      <Card className="p-4 space-y-4 h-fit">
        <Field label="Format"><Select value={format} onChange={(e) => setFormat(e.target.value)} options={['wav', 'mp3', 'flac', 'ogg', 'm4a'].map((f) => ({ value: f, label: f.toUpperCase() }))} /></Field>
        <Field label="Sample rate"><Select value={rate} onChange={(e) => setRate(e.target.value)} options={['16000', '22050', '24000', '44100', '48000'].map((f) => ({ value: f, label: `${Number(f) / 1000} kHz` }))} /></Field>
        <Field label="Channels"><Select value={channels} onChange={(e) => setChannels(e.target.value)} options={[{ value: '1', label: 'Mono' }, { value: '2', label: 'Stereo' }]} /></Field>
        {['mp3', 'ogg', 'm4a'].includes(format) && <Field label="Bitrate"><Select value={bitrate} onChange={(e) => setBitrate(e.target.value)} options={['96k', '128k', '192k', '256k', '320k'].map((f) => ({ value: f, label: f }))} /></Field>}
        <Button variant="primary" className="w-full" disabled={!asset} loading={runner.running}
          onClick={() => asset && runner.run(() => api.post<Job>('/api/audio/convert', { asset_id: asset.id, format, sample_rate: Number(rate), channels: Number(channels), bitrate }))}>Convert</Button>
      </Card>
    </div>
  )
}
