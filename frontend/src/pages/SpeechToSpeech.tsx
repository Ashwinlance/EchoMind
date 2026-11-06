import { Repeat } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, CardHeader, Field, PageHeader, Toggle } from '../components/ui'
import { AssetInput, HistoryList, JobProgress, ResultAsset, VoiceSelect } from '../components/workflow'
import { api } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Asset, Job } from '../lib/types'

export default function SpeechToSpeech({ title = 'Speech to Speech', description = 'Re-voice a recording: keep the words, timing and delivery, change who is speaking.' }: { title?: string; description?: string }) {
  const [source, setSource] = useState<Asset | null>(null)
  const [voiceId, setVoiceId] = useState('')
  const [isolate, setIsolate] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const runner = useJobRunner<{ asset: Asset }>()

  const run = async () => {
    if (!source || !voiceId) return
    const r = await runner.run(() => api.post<Job>('/api/vc', { source_asset_id: source.id, voice_id: voiceId, isolate_first: isolate }))
    if (r) setRefresh((x) => x + 1)
  }

  return (
    <div>
      <PageHeader title={title} description={description} badge={<Badge tone="accent">Chatterbox VC</Badge>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <div className="space-y-4">
          <Card className="p-5"><AssetInput value={source} onChange={setSource} label="Source speech" /></Card>
          <Card className="p-5 space-y-4">
            <Field label="Target voice" hint="Any voice — presets get a reference clip generated automatically on first use">
              <VoiceSelect value={voiceId} onChange={(id) => setVoiceId(id)} />
            </Field>
            <Toggle checked={isolate} onChange={setIsolate} label={<span className="text-sm">Remove background music/noise first <span className="text-faint">(Demucs)</span></span>} />
            <div className="flex justify-end"><Button variant="primary" icon={<Repeat className="size-4" />} disabled={!source || !voiceId} loading={runner.running} onClick={run}>Convert voice</Button></div>
          </Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} onCancel={runner.cancel} />
          {runner.result?.asset && <ResultAsset asset={runner.result.asset} />}
        </div>
        <Card className="h-fit">
          <CardHeader title="History" />
          <div className="border-t border-line max-h-[480px] overflow-y-auto"><HistoryList kind="vc" refreshKey={refresh} /></div>
        </Card>
      </div>
    </div>
  )
}
