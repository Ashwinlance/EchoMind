import { FileAudio, FileText, Film, Folder, Pencil, Plus, Search, Trash2, Upload } from 'lucide-react'
import { Fragment, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AudioPlayer, DownloadMenu, FileDrop } from '../components/audio'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Modal, PageHeader, Select, Spinner, Textarea, Toggle } from '../components/ui'
import { api, formatBytes, formatDuration, timeAgo } from '../lib/api'
import { useFetch } from '../lib/hooks'
import type { Asset, Project } from '../lib/types'

export function Projects() {
  const { data, reload } = useFetch<Project[]>('/api/projects')
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const create = async () => {
    try { await api.post('/api/projects', { name, description: desc }); setOpen(false); setName(''); setDesc(''); reload() } catch (e) { toast.error(e) }
  }
  const remove = async (p: Project) => {
    if (!confirm(`Delete project “${p.name}”? Its files are kept and moved to “No project”.`)) return
    try { await api.del(`/api/projects/${p.id}`); reload() } catch (e) { toast.error(e) }
  }
  return (
    <div>
      <PageHeader title="Projects" description="Group related generations, uploads and edits." actions={<Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setOpen(true)}>New project</Button>} />
      {!data ? <Spinner /> : !data.length ? <Card><EmptyState icon={<Folder className="size-5" />} title="No projects yet" body="Projects keep audiobooks, dubs and campaigns organized." /></Card> : (
        <Card className="divide-y divide-line">
          {data.map((p) => (
            <div key={p.id} className="flex items-center gap-4 px-5 py-3.5 hover:bg-hover/40">
              <Folder className="size-4 text-accent" />
              <Link to={`/projects/${p.id}`} className="flex-1 min-w-0"><p className="text-sm font-medium truncate">{p.name}</p><p className="text-xs text-muted truncate">{p.description || '—'}</p></Link>
              <span className="text-xs text-faint">{p.asset_count} files</span>
              <span className="text-xs text-faint w-24 text-right">{timeAgo(p.updated_at)}</span>
              <button aria-label="Delete project" onClick={() => remove(p)} className="text-faint hover:text-danger"><Trash2 className="size-4" /></button>
            </div>
          ))}
        </Card>
      )}
      <Modal open={open} onClose={() => setOpen(false)} title="New project" footer={<><Button onClick={() => setOpen(false)}>Cancel</Button><Button variant="primary" disabled={!name.trim()} onClick={create}>Create</Button></>}>
        <div className="space-y-3"><Field label="Name"><Input autoFocus value={name} onChange={(e) => setName(e.target.value)} /></Field><Field label="Description"><Textarea rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} /></Field></div>
      </Modal>
    </div>
  )
}

export function ProjectDetail() {
  const { id } = useParams()
  const { data: project, reload: reloadP } = useFetch<Project>(`/api/projects/${id}`)
  const toast = useToast()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  useEffect(() => { if (project) { setName(project.name); setDesc(project.description) } }, [project])
  const save = async () => { try { await api.patch(`/api/projects/${id}`, { name, description: desc }); setEditing(false); reloadP() } catch (e) { toast.error(e) } }
  if (!project) return <Spinner />
  return (
    <div>
      <PageHeader title={project.name} description={project.description || 'Project files'}
        actions={<Button icon={<Pencil className="size-4" />} onClick={() => setEditing(true)}>Edit</Button>} />
      <FileBrowser projectId={id!} />
      <Modal open={editing} onClose={() => setEditing(false)} title="Edit project" footer={<Button variant="primary" onClick={save}>Save</Button>}>
        <div className="space-y-3"><Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field><Field label="Description"><Textarea rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} /></Field></div>
      </Modal>
    </div>
  )
}

export function Files() {
  return (
    <div>
      <PageHeader title="Files" description="All uploads and generated outputs stored by EchoMind." />
      <FileBrowser />
    </div>
  )
}

function icon(a: Asset) { return a.mime.startsWith('video/') ? Film : a.mime.startsWith('audio/') ? FileAudio : FileText }

function FileBrowser({ projectId }: { projectId?: string }) {
  const [origin, setOrigin] = useState('')
  const [q, setQ] = useState('')
  const { data, reload, loading } = useFetch<Asset[]>(`/api/assets?limit=500${origin ? `&origin=${origin}` : ''}${projectId ? `&project_id=${projectId}` : ''}${q ? `&q=${encodeURIComponent(q)}` : ''}`)
  const { data: projects } = useFetch<Project[]>('/api/projects')
  const toast = useToast()
  const [sel, setSel] = useState<Asset | null>(null)
  const [uploading, setUploading] = useState(false)
  const [showUpload, setShowUpload] = useState(false)

  const upload = async (files: File[]) => {
    setUploading(true)
    try {
      for (const f of files) { const fd = new FormData(); fd.append('file', f); if (projectId) fd.append('project_id', projectId); await api.upload('/api/assets', fd) }
      toast.ok(`Uploaded ${files.length} file(s)`); setShowUpload(false); reload()
    } catch (e) { toast.error(e) } finally { setUploading(false) }
  }
  const remove = async (a: Asset) => { if (!confirm(`Delete “${a.title}”?`)) return; try { await api.del(`/api/assets/${a.id}`); setSel(null); reload() } catch (e) { toast.error(e) } }
  const update = async (a: Asset, patch: Partial<Asset>) => { try { const n = await api.patch<Asset>(`/api/assets/${a.id}`, patch); setSel(n); reload() } catch (e) { toast.error(e) } }

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[1fr_360px] gap-5">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2 mb-3">
          <div className="relative flex-1 min-w-[200px]"><Search className="size-4 absolute left-3 top-1/2 -translate-y-1/2 text-faint" /><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search files…" className="pl-9" /></div>
          <Select value={origin} onChange={(e) => setOrigin(e.target.value)} className="w-40" options={[{ value: '', label: 'All files' }, { value: 'generated', label: 'Generated' }, { value: 'upload', label: 'Uploads' }, { value: 'sample', label: 'Voice samples' }]} />
          <Button icon={<Upload className="size-4" />} onClick={() => setShowUpload((s) => !s)}>Upload</Button>
        </div>
        {showUpload && <div className="mb-3">{uploading ? <div className="py-8 grid place-items-center"><Spinner /></div> : <FileDrop accept="audio/*,video/*" multiple onFiles={upload} />}</div>}
        <Card className="overflow-hidden">
          {loading && !data ? <div className="p-6"><Spinner /></div> : !data?.length ? <EmptyState icon={<FileAudio className="size-5" />} title="No files" /> : (
            <div className="overflow-x-auto"><table className="w-full text-sm">
              <thead className="text-[11px] uppercase tracking-wider text-faint"><tr className="border-b border-line">
                <th className="text-left font-medium px-4 py-2.5">Name</th><th className="text-left font-medium px-2">Type</th><th className="text-right font-medium px-2">Length</th><th className="text-right font-medium px-2">Size</th><th className="text-right font-medium px-4">Created</th></tr></thead>
              <tbody className="divide-y divide-line">
                {data.map((a) => { const I = icon(a); return (
                  <tr key={a.id} onClick={() => setSel(a)} className={`cursor-pointer hover:bg-hover/50 ${sel?.id === a.id ? 'bg-hover' : ''}`}>
                    <td className="px-4 py-2.5"><div className="flex items-center gap-2.5 min-w-0"><I className="size-4 text-muted shrink-0" /><span className="truncate max-w-[340px]">{a.title}</span></div></td>
                    <td className="px-2"><Badge tone={a.origin === 'generated' ? 'accent' : 'default'}>{a.kind}</Badge></td>
                    <td className="px-2 text-right tabular-nums text-muted">{formatDuration(a.duration)}</td>
                    <td className="px-2 text-right tabular-nums text-muted">{formatBytes(a.size)}</td>
                    <td className="px-4 text-right text-faint text-xs whitespace-nowrap">{timeAgo(a.created_at)}</td>
                  </tr>) })}
              </tbody>
            </table></div>
          )}
        </Card>
      </div>
      {sel && (
        <Card className="h-fit xl:sticky xl:top-4">
          <CardHeader title="Details" />
          <div className="px-5 pb-5 space-y-3">
            {sel.mime.startsWith('audio/') && <AudioPlayer asset={sel} />}
            {sel.mime.startsWith('video/') && <video controls src={`/api/assets/${sel.id}/content`} className="w-full rounded-lg bg-black" />}
            <Field label="Title"><Input defaultValue={sel.title} key={sel.id} onBlur={(e) => e.target.value !== sel.title && update(sel, { title: e.target.value })} /></Field>
            <Field label="Project"><Select value={sel.project_id ?? ''} onChange={(e) => update(sel, { project_id: e.target.value || null })}
              options={[{ value: '', label: 'No project' }, ...(projects ?? []).map((p) => ({ value: p.id, label: p.name }))]} /></Field>
            <dl className="text-xs grid grid-cols-[90px_1fr] gap-y-1.5 text-muted">
              <dt>File</dt><dd className="text-fg truncate">{sel.filename}</dd>
              <dt>Format</dt><dd className="text-fg">{sel.mime}{sel.sample_rate ? ` · ${sel.sample_rate} Hz` : ''}</dd>
              <dt>Origin</dt><dd className="text-fg">{sel.origin} · {sel.kind}</dd>
              {Object.entries(sel.meta).filter(([, v]) => typeof v !== 'object').slice(0, 8).map(([k, v]) => (<Fragment key={k}><dt>{k}</dt><dd className="text-fg truncate">{String(v)}</dd></Fragment>))}
            </dl>
            <div className="flex items-center justify-between pt-2">
              {sel.mime.startsWith('audio/') ? <DownloadMenu asset={sel} /> : <a href={`/api/assets/${sel.id}/content?download=1`} className="text-xs text-accent hover:underline">Download</a>}
              <Button size="sm" variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => remove(sel)}>Delete</Button>
            </div>
          </div>
        </Card>
      )}
    </div>
  )
}

interface SettingsData {
  device_preference: 'auto' | 'cuda' | 'cpu'
  whisper_default_model: string
  llm_default_model: string
  ollama_url: string
  require_api_key: boolean
  keep_models_loaded: boolean
  hf_token_set: boolean
  max_upload_mb: number
  data_dir: string
  default_output_format: 'wav' | 'mp3'
}

export function Settings() {
  const { data, reload } = useFetch<SettingsData>('/api/settings')
  const { data: llms } = useFetch<{ models: string[] }>('/api/llm/models')
  const toast = useToast()
  const [s, setS] = useState<SettingsData | null>(null)
  const [hf, setHf] = useState('')
  useEffect(() => { if (data) setS(data) }, [data])
  if (!s) return <Spinner />
  const set = <K extends keyof SettingsData>(k: K, v: SettingsData[K]) => setS({ ...s, [k]: v })
  const save = async () => {
    try {
      const body: Record<string, unknown> = { ...s }
      delete body.hf_token_set; delete body.data_dir
      if (hf) body.hf_token = hf
      await api.patch('/api/settings', body); setHf(''); toast.ok('Settings saved'); reload()
    } catch (e) { toast.error(e) }
  }
  return (
    <div>
      <PageHeader title="Settings" description="Hardware, models, security and storage preferences." actions={<Button variant="primary" onClick={save}>Save settings</Button>} />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card><CardHeader title="Hardware" />
          <div className="px-5 pb-5 space-y-4">
            <Field label="Inference device" hint="Auto uses CUDA when available and falls back to CPU on failure.">
              <Select value={s.device_preference} onChange={(e) => set('device_preference', e.target.value as SettingsData['device_preference'])} options={[{ value: 'auto', label: 'Auto (GPU with CPU fallback)' }, { value: 'cuda', label: 'GPU only' }, { value: 'cpu', label: 'CPU only' }]} />
            </Field>
            <Toggle checked={s.keep_models_loaded} onChange={(v) => set('keep_models_loaded', v)} label="Keep light models loaded between jobs" />
          </div></Card>
        <Card><CardHeader title="Models" />
          <div className="px-5 pb-5 space-y-4">
            <Field label="Default transcription model"><Select value={s.whisper_default_model} onChange={(e) => set('whisper_default_model', e.target.value)} options={['tiny', 'base', 'small', 'medium', 'large-v3-turbo'].map((m) => ({ value: m, label: m }))} /></Field>
            <Field label="Default LLM (translation & agents)"><Select value={s.llm_default_model} onChange={(e) => set('llm_default_model', e.target.value)} options={[...new Set([s.llm_default_model, ...(llms?.models ?? [])])].filter(Boolean).map((m) => ({ value: m, label: m }))} /></Field>
            <Field label="Ollama URL"><Input value={s.ollama_url} onChange={(e) => set('ollama_url', e.target.value)} /></Field>
            <Field label="Default download format"><Select value={s.default_output_format} onChange={(e) => set('default_output_format', e.target.value as 'wav' | 'mp3')} options={[{ value: 'wav', label: 'WAV' }, { value: 'mp3', label: 'MP3' }]} /></Field>
          </div></Card>
        <Card><CardHeader title="Security" />
          <div className="px-5 pb-5 space-y-4">
            <Toggle checked={s.require_api_key} onChange={(v) => set('require_api_key', v)} label="Require an API key for every request (including this browser)" />
            <p className="text-[11px] text-faint">When off, requests from this computer's browser UI are trusted; scripts and other devices always need a key. The server only listens on 127.0.0.1 unless ECHOMIND_HOST is changed.</p>
            <Field label="Hugging Face token (optional)" hint={s.hf_token_set ? 'A token is saved. Enter a new one to replace it.' : 'Only needed for gated models such as pyannote diarization.'}>
              <Input type="password" value={hf} onChange={(e) => setHf(e.target.value)} placeholder="hf_…" />
            </Field>
            <Field label="Max upload size (MB)"><Input type="number" min={10} max={4096} value={s.max_upload_mb} onChange={(e) => set('max_upload_mb', Number(e.target.value))} /></Field>
          </div></Card>
        <Card><CardHeader title="Storage" />
          <div className="px-5 pb-5 text-sm space-y-2"><p className="text-muted text-xs">Data directory</p><code className="block text-xs rounded-lg bg-raised border border-line p-2.5 break-all">{s.data_dir}</code>
            <p className="text-[11px] text-faint">Set the ECHOMIND_DATA_DIR environment variable before starting to move it.</p></div></Card>
      </div>
    </div>
  )
}
