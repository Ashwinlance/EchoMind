import clsx from 'clsx'
import { AlertTriangle, Copy, Cpu, Download, ExternalLink, HardDrive, Key, Play, Power, PowerOff, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Modal, PageHeader, Select, Spinner, Stat, Textarea } from '../components/ui'
import { JobProgress } from '../components/workflow'
import { api, formatBytes, timeAgo, waitForJob } from '../lib/api'
import { useFetch, useJobRunner, usePoll } from '../lib/hooks'
import type { ApiKey, Job, ModelInfo, SystemStats } from '../lib/types'

const STATUS_TONE: Record<string, 'default' | 'ok' | 'warn' | 'danger' | 'accent'> = {
  loaded: 'ok', installed: 'accent', not_installed: 'default', downloading: 'warn', loading: 'warn', error: 'danger', unavailable: 'danger',
}

export function ModelManager() {
  const { data, loading, reload } = usePoll<ModelInfo[]>('/api/models', 4000)
  const toast = useToast()
  const [busy, setBusy] = useState<Record<string, string>>({})
  const act = async (m: ModelInfo, action: 'install' | 'load' | 'unload' | 'uninstall') => {
    if (action === 'uninstall' && !confirm(`Delete downloaded weights for ${m.name}?`)) return
    setBusy((b) => ({ ...b, [m.id]: action }))
    try {
      const r = await api.post<Job | ModelInfo>(`/api/models/${m.id}/${action}`)
      if (r && 'status' in r && 'progress' in r) await waitForJob((r as Job).id, () => reload())
      toast.ok(`${m.name}: ${action} complete`)
    } catch (e) { toast.error(e) } finally { setBusy((b) => { const x = { ...b }; delete x[m.id]; return x }); reload() }
  }
  const tasks = Array.from(new Set((data ?? []).map((m) => m.task)))
  return (
    <div>
      <PageHeader title="Model Manager" description="Download, load and unload local AI models. Only one heavy model occupies the GPU at a time; others are unloaded automatically." />
      {loading && !data ? <div className="py-16 grid place-items-center"><Spinner /></div> : tasks.map((t) => (
        <section key={t} className="mb-7">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-faint mb-2.5">{t}</h2>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {data!.filter((m) => m.task === t).map((m) => (
              <Card key={m.id} className="p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap"><p className="text-sm font-semibold">{m.name}</p>
                      <Badge tone={STATUS_TONE[m.status]}>{m.status.replace('_', ' ')}{m.device ? ` · ${m.device}` : ''}</Badge></div>
                    <p className="text-xs text-muted mt-1">{m.description}</p>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5 mt-3">
                  <Badge tone={m.commercial_use ? 'default' : 'warn'}>{m.license}{!m.commercial_use && ' · non-commercial'}</Badge>
                  {m.size_mb > 0 && <Badge>{m.size_mb >= 1024 ? `${(m.size_mb / 1024).toFixed(1)} GB` : `${m.size_mb} MB`} download</Badge>}
                  {m.vram_mb > 0 && <Badge>~{(m.vram_mb / 1024).toFixed(1)} GB VRAM</Badge>}
                  {m.heavy && <Badge tone="violet">exclusive GPU</Badge>}
                  {m.languages.length > 0 && <Badge>{m.languages.length > 6 ? `${m.languages.length} languages` : m.languages.join(', ')}</Badge>}
                </div>
                {m.error && <p className="text-[11.5px] text-danger mt-2 flex gap-1.5"><AlertTriangle className="size-3.5 shrink-0 mt-0.5" />{m.error}</p>}
                {m.requires.length > 0 && <p className="text-[11px] text-faint mt-2">Requires: {m.requires.join(', ')}</p>}
                <div className="flex gap-2 mt-3 pt-3 border-t border-line">
                  {m.status === 'not_installed' && <Button size="sm" variant="primary" icon={<Download className="size-3.5" />} loading={busy[m.id] === 'install'} onClick={() => act(m, 'install')}>Download</Button>}
                  {m.status === 'installed' && <Button size="sm" variant="primary" icon={<Power className="size-3.5" />} loading={busy[m.id] === 'load'} onClick={() => act(m, 'load')}>Load</Button>}
                  {m.status === 'loaded' && <Button size="sm" icon={<PowerOff className="size-3.5" />} loading={busy[m.id] === 'unload'} onClick={() => act(m, 'unload')}>Unload</Button>}
                  {m.status === 'error' && <Button size="sm" onClick={() => act(m, 'load')}>Retry</Button>}
                  {(m.status === 'installed' || m.status === 'error') && m.can_uninstall && <Button size="sm" variant="ghost" icon={<Trash2 className="size-3.5" />} loading={busy[m.id] === 'uninstall'} onClick={() => act(m, 'uninstall')}>Delete weights</Button>}
                </div>
              </Card>
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}

function Spark({ values, max, color }: { values: number[]; max: number; color: string }) {
  const w = 240, h = 48
  if (values.length < 2) return <svg width="100%" height={h} />
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * w},${h - (Math.min(v, max) / max) * (h - 4) - 2}`).join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height={h} preserveAspectRatio="none" aria-hidden>
      <polyline points={`0,${h} ${pts} ${w},${h}`} fill={color} fillOpacity={0.12} stroke="none" />
      <polyline points={pts} fill="none" stroke={color} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

export function SystemMonitor() {
  const { data, error } = usePoll<SystemStats>('/api/system/stats', 2000)
  const hist = useRef<{ cpu: number[]; ram: number[]; vram: number[]; gpu: number[] }>({ cpu: [], ram: [], vram: [], gpu: [] })
  const [, force] = useState(0)
  useEffect(() => {
    if (!data) return
    const h = hist.current
    const push = (a: number[], v: number) => { a.push(v); if (a.length > 60) a.shift() }
    push(h.cpu, data.cpu_percent); push(h.ram, (data.ram_used / data.ram_total) * 100)
    push(h.vram, data.gpu ? (data.gpu.vram_used / data.gpu.vram_total) * 100 : 0); push(h.gpu, data.gpu?.utilization ?? 0)
    force((x) => x + 1)
  }, [data])
  if (error) return <Card><EmptyState icon={<AlertTriangle className="size-5" />} title="Backend unreachable" body={error} /></Card>
  if (!data) return <div className="py-16 grid place-items-center"><Spinner /></div>
  const h = hist.current
  const tiles = [
    { label: 'CPU', value: `${data.cpu_percent.toFixed(0)}%`, sub: `${data.cpu_count} threads`, v: h.cpu, c: '#2dd4bf' },
    { label: 'Memory', value: `${formatBytes(data.ram_used)}`, sub: `of ${formatBytes(data.ram_total)}`, v: h.ram, c: '#a78bfa' },
    { label: 'GPU memory', value: data.gpu ? formatBytes(data.gpu.vram_used) : 'n/a', sub: data.gpu ? `of ${formatBytes(data.gpu.vram_total)} · torch ${formatBytes(data.gpu.torch_allocated)}` : 'CUDA unavailable', v: h.vram, c: '#f472b6' },
    { label: 'GPU load', value: data.gpu?.utilization != null ? `${data.gpu.utilization}%` : 'n/a', sub: data.gpu?.temperature != null ? `${data.gpu.temperature}°C` : data.gpu?.name ?? '', v: h.gpu, c: '#fbbf24' },
  ]
  return (
    <div>
      <PageHeader title="System Monitor" description="Live hardware usage, loaded models and service health." />
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3 mb-5">
        {tiles.map((t) => (
          <Card key={t.label} className="p-4"><Stat label={t.label} value={t.value} sub={t.sub} /><div className="mt-3"><Spark values={t.v} max={100} color={t.c} /></div></Card>
        ))}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <Card><CardHeader title="Loaded models" icon={<Cpu className="size-4" />} />
          <div className="px-5 pb-5 flex flex-wrap gap-1.5">{data.loaded_models.length ? data.loaded_models.map((m) => <Badge key={m} tone="ok">{m}</Badge>) : <p className="text-xs text-faint">None — models load on first use.</p>}</div></Card>
        <Card><CardHeader title="Services" />
          <div className="px-5 pb-5 space-y-2 text-sm">
            {[['CUDA', data.cuda_available], ['FFmpeg', data.ffmpeg], [`Ollama (${data.ollama.models.length} models)`, data.ollama.available]].map(([k, ok]) => (
              <div key={String(k)} className="flex justify-between"><span className="text-muted">{k}</span><Badge tone={ok ? 'ok' : 'danger'}>{ok ? 'available' : 'unavailable'}</Badge></div>
            ))}
            <div className="flex justify-between"><span className="text-muted">Job queue</span><span className="tabular-nums">{data.queue.running} running · {data.queue.queued} queued</span></div>
          </div></Card>
        <Card><CardHeader title="Storage" icon={<HardDrive className="size-4" />} />
          <div className="px-5 pb-5 space-y-3">
            <Stat label="EchoMind data" value={formatBytes(data.data_bytes)} />
            <Stat label="Disk" value={`${formatBytes(data.disk_used)} / ${formatBytes(data.disk_total)}`} />
          </div></Card>
      </div>
    </div>
  )
}

const TEMPLATES: Record<string, { method: 'GET' | 'POST' | 'DELETE'; path: string; body?: unknown }> = {
  'List voices': { method: 'GET', path: '/api/voices' },
  'Text to speech (job)': { method: 'POST', path: '/api/tts', body: { text: 'Hello from the EchoMind API.', voice_id: '', language: 'en', speed: 1 } },
  'Transcribe asset (job)': { method: 'POST', path: '/api/stt', body: { asset_id: '', model_size: 'small', diarize: false } },
  'Sound effect (job)': { method: 'POST', path: '/api/sfx', body: { prompt: 'Door slam in a large hallway', duration: 3 } },
  'Get job status': { method: 'GET', path: '/api/jobs/<job_id>' },
  'List models': { method: 'GET', path: '/api/models' },
  'System stats': { method: 'GET', path: '/api/system/stats' },
  'List assets': { method: 'GET', path: '/api/assets?limit=10' },
}

export function ApiPlayground() {
  const { data: voices } = useFetch<{ id: string }[]>('/api/voices')
  const [tpl, setTpl] = useState('Text to speech (job)')
  const [method, setMethod] = useState(TEMPLATES[tpl].method)
  const [path, setPath] = useState(TEMPLATES[tpl].path)
  const [body, setBody] = useState('')
  const [key, setKey] = useState('')
  const [res, setRes] = useState<{ status: number; ms: number; body: string } | null>(null)
  const [sending, setSending] = useState(false)
  const [follow, setFollow] = useState(true)
  const runner = useJobRunner()

  useEffect(() => {
    const t = TEMPLATES[tpl]
    setMethod(t.method); setPath(t.path)
    const b = t.body ? JSON.parse(JSON.stringify(t.body)) : null
    if (b && 'voice_id' in b && voices?.length) b.voice_id = voices[0].id
    setBody(b ? JSON.stringify(b, null, 2) : '')
  }, [tpl, voices])

  const send = async () => {
    setSending(true); setRes(null)
    const t0 = performance.now()
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' }
      if (key) headers.Authorization = `Bearer ${key}`; else headers['X-EchoMind-Client'] = 'web'
      const r = await fetch(path, { method, headers, body: method === 'POST' && body ? body : undefined })
      const txt = await r.text()
      let pretty = txt
      try { pretty = JSON.stringify(JSON.parse(txt), null, 2) } catch { /* not json */ }
      setRes({ status: r.status, ms: performance.now() - t0, body: pretty })
      if (follow && r.status === 202) {
        const j = JSON.parse(txt) as Job
        runner.run(async () => j)
      }
    } catch (e) { setRes({ status: 0, ms: 0, body: String(e) }) } finally { setSending(false) }
  }
  const curl = `curl -X ${method} "http://127.0.0.1:8765${path}" \\\n  -H "Authorization: Bearer ${key || '<your-api-key>'}"${method === 'POST' && body ? ` \\\n  -H "Content-Type: application/json" \\\n  -d '${body.replace(/\n\s*/g, ' ')}'` : ''}`
  return (
    <div>
      <PageHeader title="API Playground" description="Try any endpoint against your local engine and copy the equivalent curl command." />
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <Card className="p-5 space-y-4">
          <Field label="Template"><Select value={tpl} onChange={(e) => setTpl(e.target.value)} options={Object.keys(TEMPLATES).map((k) => ({ value: k, label: k }))} /></Field>
          <div className="grid grid-cols-[110px_1fr] gap-2">
            <Select value={method} onChange={(e) => setMethod(e.target.value as 'GET')} options={['GET', 'POST', 'DELETE'].map((m) => ({ value: m, label: m }))} />
            <Input value={path} onChange={(e) => setPath(e.target.value)} className="font-mono text-[13px]" />
          </div>
          {method === 'POST' && <Field label="JSON body"><Textarea rows={10} value={body} onChange={(e) => setBody(e.target.value)} className="font-mono text-[12.5px]" /></Field>}
          <Field label="API key" hint="Optional in the browser. Required for scripts and other devices."><Input value={key} onChange={(e) => setKey(e.target.value)} placeholder="em_…" className="font-mono" /></Field>
          <label className="flex items-center gap-2 text-xs text-muted"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} className="accent-[#2dd4bf]" />Follow job until finished</label>
          <Button variant="primary" icon={<Play className="size-4" />} loading={sending} onClick={send}>Send request</Button>
        </Card>
        <div className="space-y-4 min-w-0">
          <Card>
            <CardHeader title="Response" action={res && <Badge tone={res.status >= 200 && res.status < 300 ? 'ok' : 'danger'}>{res.status} · {res.ms.toFixed(0)} ms</Badge>} />
            <pre className="border-t border-line px-5 py-4 text-[12px] font-mono overflow-auto max-h-[360px] whitespace-pre-wrap break-all">{res?.body ?? 'Send a request to see the response.'}</pre>
          </Card>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} />
          {runner.result && <Card><CardHeader title="Job result" /><pre className="border-t border-line px-5 py-4 text-[12px] font-mono overflow-auto max-h-[300px]">{JSON.stringify(runner.result, null, 2)}</pre></Card>}
          <Card><CardHeader title="curl" action={<Button size="sm" variant="ghost" icon={<Copy className="size-3.5" />} onClick={() => navigator.clipboard.writeText(curl)}>Copy</Button>} />
            <pre className="border-t border-line px-5 py-4 text-[12px] font-mono overflow-auto whitespace-pre">{curl}</pre></Card>
        </div>
      </div>
    </div>
  )
}

export function ApiDocs() {
  return (
    <div>
      <PageHeader title="API Documentation" description="REST and WebSocket API for your own scripts and apps. Interactive OpenAPI reference below."
        actions={<a href="/docs" target="_blank" rel="noreferrer"><Button icon={<ExternalLink className="size-4" />}>Open in new tab</Button></a>} />
      <ApiKeys />
      <Card className="mb-5 p-5 text-sm space-y-3 leading-relaxed">
        <h3 className="font-semibold">Quick start</h3>
        <ol className="list-decimal pl-5 space-y-1.5 text-muted">
          <li>Create an API key above and send it as <code className="text-fg">Authorization: Bearer em_…</code>.</li>
          <li>Heavy operations (<code className="text-fg">/api/tts</code>, <code className="text-fg">/api/stt</code>, <code className="text-fg">/api/vc</code>, <code className="text-fg">/api/sfx</code>, <code className="text-fg">/api/dubbing/*</code>…) return <code className="text-fg">202</code> with a job. Poll <code className="text-fg">GET /api/jobs/&#123;id&#125;</code> until <code className="text-fg">status</code> is <code className="text-fg">succeeded</code>.</li>
          <li>Download results with <code className="text-fg">GET /api/assets/&#123;id&#125;/content?format=mp3</code>.</li>
          <li>Upload input files with <code className="text-fg">POST /api/assets</code> (multipart field <code className="text-fg">file</code>).</li>
          <li>Streaming: <code className="text-fg">ws://127.0.0.1:8765/ws/tts?api_key=em_…</code> — send the TTS JSON body, receive PCM16 frames and a final <code className="text-fg">done</code> message. Synchronous MP3/WAV streaming over HTTP: <code className="text-fg">POST /api/tts/stream</code>.</li>
        </ol>
      </Card>
      <Card className="overflow-hidden"><iframe title="OpenAPI reference" src="/docs" className="w-full h-[780px] bg-white" /></Card>
    </div>
  )
}

export function ApiKeys() {
  const { data, reload } = useFetch<ApiKey[]>('/api/keys')
  const toast = useToast()
  const [name, setName] = useState('')
  const [secret, setSecret] = useState<string | null>(null)
  const create = async () => {
    try { const r = await api.post<{ key: ApiKey; secret: string }>('/api/keys', { name: name || 'Personal key' }); setSecret(r.secret); setName(''); reload() } catch (e) { toast.error(e) }
  }
  const revoke = async (k: ApiKey) => { if (!confirm(`Revoke “${k.name}”? Apps using it will stop working.`)) return; try { await api.del(`/api/keys/${k.id}`); reload() } catch (e) { toast.error(e) } }
  return (
    <Card className="mb-5">
      <CardHeader title="API keys" subtitle="Keys are stored hashed; the secret is shown once." icon={<Key className="size-4" />} />
      <div className="px-5 pb-5 space-y-3">
        <div className="flex gap-2"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Key name, e.g. Home automation" /><Button variant="primary" onClick={create}>Create key</Button></div>
        <div className="rounded-xl border border-line divide-y divide-line">
          {!data?.length && <p className="text-xs text-faint px-3 py-3">No keys yet.</p>}
          {data?.map((k) => (
            <div key={k.id} className={clsx('flex items-center gap-3 px-3 py-2.5 text-sm', k.revoked && 'opacity-50')}>
              <code className="text-xs text-muted">{k.prefix}…</code><span className="flex-1 truncate">{k.name}</span>
              <span className="text-[11px] text-faint">{k.last_used_at ? `used ${timeAgo(k.last_used_at)}` : 'never used'}</span>
              {k.revoked ? <Badge tone="danger">revoked</Badge> : <Button size="sm" variant="ghost" onClick={() => revoke(k)}>Revoke</Button>}
            </div>
          ))}
        </div>
      </div>
      <Modal open={!!secret} onClose={() => setSecret(null)} title="Your new API key"
        footer={<Button variant="primary" onClick={() => { navigator.clipboard.writeText(secret!); toast.ok('Copied'); setSecret(null) }}>Copy &amp; close</Button>}>
        <p className="text-sm text-muted mb-3">Copy it now — it won't be shown again.</p>
        <code className="block rounded-lg bg-raised border border-line p-3 text-[13px] break-all">{secret}</code>
      </Modal>
    </Card>
  )
}
