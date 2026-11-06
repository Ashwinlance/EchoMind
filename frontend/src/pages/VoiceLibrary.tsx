import clsx from 'clsx'
import { Heart, Mic2, Palette, Play, Search, ShieldCheck, Speech, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AudioPlayer } from '../components/audio'
import { useToast } from '../components/toast'
import { Badge, Button, Card, EmptyState, Field, Input, Modal, PageHeader, Spinner, Tabs, Textarea } from '../components/ui'
import { JobProgress } from '../components/workflow'
import { api, timeAgo } from '../lib/api'
import { useFetch, useJobRunner } from '../lib/hooks'
import type { Asset, Job, Voice } from '../lib/types'

const KIND_LABEL: Record<Voice['kind'], string> = { preset: 'Preset', instant: 'Instant clone', professional: 'Professional', designed: 'Designed' }

export default function VoiceLibrary() {
  const { data, loading, reload } = useFetch<Voice[]>('/api/voices')
  const [tab, setTab] = useState<'all' | 'mine' | 'preset' | 'favorites'>('all')
  const [q, setQ] = useState('')
  const [open, setOpen] = useState<Voice | null>(null)
  const nav = useNavigate()

  const voices = useMemo(() => (data ?? []).filter((v) => {
    if (tab === 'mine' && v.kind === 'preset') return false
    if (tab === 'preset' && v.kind !== 'preset') return false
    if (tab === 'favorites' && !v.favorite) return false
    const s = `${v.name} ${v.description} ${v.tags.join(' ')} ${v.accent ?? ''} ${v.language}`.toLowerCase()
    return s.includes(q.toLowerCase())
  }), [data, tab, q])

  return (
    <div>
      <PageHeader title="Voice Library" description="Preset voices plus every voice you have cloned or designed."
        actions={<>
          <Button icon={<Palette className="size-4" />} onClick={() => nav('/voice-design')}>Design a voice</Button>
          <Button variant="primary" icon={<Mic2 className="size-4" />} onClick={() => nav('/voice-cloning')}>Clone a voice</Button>
        </>} />
      <div className="flex flex-wrap items-center gap-3 mb-5">
        <Tabs value={tab} onChange={setTab} tabs={[
          { value: 'all', label: 'All' }, { value: 'mine', label: 'My voices' }, { value: 'preset', label: 'Presets' }, { value: 'favorites', label: 'Favorites' },
        ]} />
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="size-4 absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search voices, accents, tags…" className="pl-9" />
        </div>
        <span className="text-xs text-muted ml-auto">{voices.length} voices</span>
      </div>
      {loading && !data ? <div className="py-16 grid place-items-center"><Spinner className="size-5" /></div>
        : !voices.length ? <Card><EmptyState icon={<Mic2 className="size-5" />} title="No voices match" body="Clone or design a voice to add it to your library." /></Card>
          : (
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
              {voices.map((v) => <VoiceCard key={v.id} v={v} onOpen={() => setOpen(v)} onChange={reload} />)}
            </div>
          )}
      {open && <VoiceDetail voice={open} onClose={() => setOpen(null)} onChanged={() => { reload(); setOpen(null) }} />}
    </div>
  )
}

function initials(name: string) { return name.split(/\s+/).map((s) => s[0]).join('').slice(0, 2).toUpperCase() }

function hue(id: string) { let h = 0; for (const c of id) h = (h * 31 + c.charCodeAt(0)) % 360; return h }

export function VoiceAvatar({ v, size = 40 }: { v: Voice; size?: number }) {
  const h = hue(v.id)
  return (
    <div className="rounded-full grid place-items-center text-[12px] font-semibold text-black shrink-0"
      style={{ width: size, height: size, background: `linear-gradient(135deg, hsl(${h} 70% 70%), hsl(${(h + 60) % 360} 70% 65%))` }}>
      {initials(v.name)}
    </div>
  )
}

function VoiceCard({ v, onOpen, onChange }: { v: Voice; onOpen: () => void; onChange: () => void }) {
  const toast = useToast()
  const fav = async (e: React.MouseEvent) => {
    e.stopPropagation()
    try { await api.patch(`/api/voices/${v.id}`, { favorite: !v.favorite }); onChange() } catch (err) { toast.error(err) }
  }
  return (
    <Card className="p-4 hover:border-line-strong transition cursor-pointer group" onClick={onOpen}>
      <div className="flex items-start gap-3">
        <VoiceAvatar v={v} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="text-sm font-medium truncate">{v.name}</p>
            {v.consent && <span title="Consent on file"><ShieldCheck className="size-3.5 text-ok" /></span>}
          </div>
          <p className="text-xs text-muted line-clamp-2 mt-0.5 min-h-[32px]">{v.description || '—'}</p>
        </div>
        <button aria-label="Favorite" onClick={fav} className={clsx('p-1 rounded-md hover:bg-hover', v.favorite ? 'text-danger' : 'text-faint opacity-0 group-hover:opacity-100')}>
          <Heart className="size-4" fill={v.favorite ? 'currentColor' : 'none'} />
        </button>
      </div>
      <div className="flex flex-wrap gap-1.5 mt-3">
        <Badge tone={v.kind === 'preset' ? 'default' : v.kind === 'designed' ? 'violet' : 'accent'}>{KIND_LABEL[v.kind]}</Badge>
        <Badge>{v.language.toUpperCase()}</Badge>
        {v.accent && <Badge>{v.accent}</Badge>}
        {v.gender && <Badge>{v.gender}</Badge>}
        <Badge>{v.engine}</Badge>
      </div>
    </Card>
  )
}

function VoiceDetail({ voice, onClose, onChanged }: { voice: Voice; onClose: () => void; onChanged: () => void }) {
  const toast = useToast()
  const nav = useNavigate()
  const [name, setName] = useState(voice.name)
  const [description, setDescription] = useState(voice.description)
  const [tags, setTags] = useState(voice.tags.join(', '))
  const [previewText, setPreviewText] = useState('Hello! This is a quick preview of how I sound.')
  const [preview, setPreview] = useState<Asset | null>(null)
  const runner = useJobRunner<{ asset: Asset }>()
  const editable = voice.kind !== 'preset'

  const save = async () => {
    try {
      await api.patch(`/api/voices/${voice.id}`, { name, description, tags: tags.split(',').map((t) => t.trim()).filter(Boolean) })
      toast.ok('Voice updated'); onChanged()
    } catch (e) { toast.error(e) }
  }
  const remove = async () => {
    if (!confirm(`Delete “${voice.name}” and its samples? This cannot be undone.`)) return
    try { await api.del(`/api/voices/${voice.id}`); toast.ok('Voice deleted'); onChanged() } catch (e) { toast.error(e) }
  }
  const runPreview = async () => {
    const r = await runner.run(() => api.post<Job>(`/api/voices/${voice.id}/preview`, { text: previewText }))
    if (r?.asset) setPreview(r.asset)
  }

  return (
    <Modal open onClose={onClose} title={voice.name} wide
      footer={<>
        {editable && <Button variant="danger" icon={<Trash2 className="size-4" />} onClick={remove} className="mr-auto">Delete</Button>}
        <Button icon={<Speech className="size-4" />} onClick={() => nav(`/tts?voice=${voice.id}`)}>Use in TTS</Button>
        {editable && <Button variant="primary" onClick={save}>Save changes</Button>}
      </>}>
      <div className="space-y-5">
        <div className="flex items-center gap-3">
          <VoiceAvatar v={voice} size={48} />
          <div className="text-xs text-muted space-y-0.5">
            <p>{KIND_LABEL[voice.kind]} · {voice.engine} · {voice.language.toUpperCase()}{voice.accent ? ` · ${voice.accent}` : ''}</p>
            <p>Created {timeAgo(voice.created_at)} · {voice.sample_asset_ids.length} reference sample(s)</p>
          </div>
        </div>
        {voice.preview_asset_id && <AudioPlayer src={`/api/assets/${voice.preview_asset_id}/content`} title="Reference sample" />}
        {editable && (
          <div className="grid gap-3">
            <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <Field label="Description"><Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} /></Field>
            <Field label="Tags" hint="Comma separated"><Input value={tags} onChange={(e) => setTags(e.target.value)} /></Field>
          </div>
        )}
        {voice.consent && (
          <div className="rounded-xl border border-ok/25 bg-ok/5 p-3.5 text-xs space-y-1">
            <p className="flex items-center gap-1.5 font-medium text-ok"><ShieldCheck className="size-3.5" />Consent on file</p>
            <p className="text-muted">Speaker: {voice.consent.speaker_name} · {voice.consent.relationship === 'self' ? 'My own voice' : 'Authorized by speaker'} · {timeAgo(voice.consent.created_at)}</p>
            <p className="text-muted italic">“{voice.consent.statement}”</p>
            {voice.consent.consent_asset_id && <Link className="text-accent hover:underline" to="#" onClick={(e) => { e.preventDefault(); window.open(`/api/assets/${voice.consent!.consent_asset_id}/content`) }}>Play consent recording</Link>}
          </div>
        )}
        <div className="space-y-2">
          <Field label="Test this voice"><Textarea value={previewText} onChange={(e) => setPreviewText(e.target.value)} rows={2} /></Field>
          <Button icon={<Play className="size-4" />} loading={runner.running} onClick={runPreview}>Generate preview</Button>
          <JobProgress job={runner.job} running={runner.running} error={runner.error} />
          {preview && <AudioPlayer asset={preview} />}
        </div>
      </div>
    </Modal>
  )
}
