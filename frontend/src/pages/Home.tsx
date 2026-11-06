import clsx from 'clsx'
import { Activity as ActivityIcon, AudioLines, Bot, Clapperboard, Folder, Mic2, Palette, Speech, SpeakerIcon, Waves, X } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { AudioPlayer } from '../components/audio'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, ProgressBar, Select, Spinner } from '../components/ui'
import { useState } from 'react'
import { api, formatBytes, timeAgo } from '../lib/api'
import { useFetch, usePoll } from '../lib/hooks'
import type { Asset, Job, ModelInfo, Project, SystemStats, Voice } from '../lib/types'
import { VoiceAvatar } from './VoiceLibrary'

const QUICK = [
  { to: '/tts', label: 'Text to Speech', desc: 'Generate lifelike speech', icon: Speech },
  { to: '/voice-cloning', label: 'Clone a Voice', desc: 'From your own samples', icon: Mic2 },
  { to: '/voice-design', label: 'Design a Voice', desc: 'Describe it in words', icon: Palette },
  { to: '/stt', label: 'Transcribe', desc: 'Speech to text + speakers', icon: AudioLines },
  { to: '/dubbing', label: 'Dub a Video', desc: 'Translate & re-voice', icon: Clapperboard },
  { to: '/sfx', label: 'Sound Effects', desc: 'Text to sound', icon: SpeakerIcon },
  { to: '/isolation', label: 'Isolate Voice', desc: 'Remove music & noise', icon: Waves },
  { to: '/agents', label: 'Voice Agents', desc: 'Talk to local AI', icon: Bot },
]

function greeting() { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening' }

export function JobRow({ j, onCancel }: { j: Job; onCancel?: () => void }) {
  const tone = j.status === 'succeeded' ? 'ok' : j.status === 'failed' ? 'danger' : j.status === 'running' ? 'accent' : 'default'
  return (
    <div className="px-4 py-2.5">
      <div className="flex items-center gap-3">
        <span className="text-[13px] font-medium w-32 truncate">{j.type}</span>
        <Badge tone={tone}>{j.status}</Badge>
        <span className="text-xs text-muted flex-1 truncate">{j.error ?? j.message}</span>
        <span className="text-[11px] text-faint whitespace-nowrap">{timeAgo(j.created_at)}</span>
        {onCancel && (j.status === 'running' || j.status === 'queued') && <button aria-label="Cancel job" onClick={onCancel} className="text-faint hover:text-danger"><X className="size-3.5" /></button>}
      </div>
      {j.status === 'running' && <ProgressBar value={j.progress} className="mt-2" />}
    </div>
  )
}

export function Dashboard() {
  const nav = useNavigate()
  const { data: stats } = usePoll<SystemStats>('/api/system/stats', 4000)
  const { data: jobs, reload: reloadJobs } = usePoll<Job[]>('/api/jobs?limit=8', 2500)
  const { data: recent } = useFetch<Asset[]>('/api/assets?origin=generated&limit=6')
  const { data: projects } = useFetch<Project[]>('/api/projects?limit=4')
  const { data: voices } = useFetch<Voice[]>('/api/voices')
  const { data: models } = useFetch<ModelInfo[]>('/api/models')
  const toast = useToast()
  const active = jobs?.filter((j) => j.status === 'running' || j.status === 'queued') ?? []
  const myVoices = (voices ?? []).filter((v) => v.kind !== 'preset').slice(0, 6)
  const shownVoices = myVoices.length ? myVoices : (voices ?? []).slice(0, 6)
  const ready = models?.filter((m) => m.status === 'installed' || m.status === 'loaded').length ?? 0
  const health = !stats ? 'unknown' : !stats.ffmpeg ? 'degraded' : 'healthy'

  return (
    <div>
      <PageHeader title={`${greeting()}`} description="Your local AI voice studio. Everything runs on this machine." />
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 mb-7">
        {QUICK.map((q) => (
          <Link key={q.to} to={q.to} className="group rounded-xl border border-line bg-panel p-4 hover:border-line-strong hover:bg-raised transition">
            <q.icon className="size-5 text-muted group-hover:text-accent transition" strokeWidth={1.75} />
            <p className="text-sm font-medium mt-3">{q.label}</p>
            <p className="text-xs text-faint mt-0.5">{q.desc}</p>
          </Link>
        ))}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="xl:col-span-2 space-y-4 min-w-0">
          <Card>
            <CardHeader title="Recently generated" action={<Link to="/files" className="text-xs text-muted hover:text-fg">View all</Link>} />
            <div className="px-4 pb-4 space-y-2">
              {!recent ? <Spinner /> : !recent.length ? <EmptyState icon={<Speech className="size-5" />} title="Nothing generated yet" action={<Button variant="primary" onClick={() => nav('/tts')}>Generate speech</Button>} />
                : recent.slice(0, 4).map((a) => <AudioPlayer key={a.id} asset={a} compact actions={<span className="text-[11px] text-faint w-28 truncate text-right">{a.kind} · {timeAgo(a.created_at)}</span>} />)}
            </div>
          </Card>
          <Card>
            <CardHeader title="Active jobs" subtitle={`${active.length} running or queued`} action={<Link to="/activity" className="text-xs text-muted hover:text-fg">History</Link>} />
            <div className="border-t border-line divide-y divide-line">
              {!jobs?.length ? <p className="text-xs text-faint px-4 py-4">No jobs yet.</p>
                : jobs.slice(0, 6).map((j) => <JobRow key={j.id} j={j} onCancel={async () => { try { await api.post(`/api/jobs/${j.id}/cancel`); reloadJobs() } catch (e) { toast.error(e) } }} />)}
            </div>
          </Card>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Card>
              <CardHeader title="Recent projects" action={<Link to="/projects" className="text-xs text-muted hover:text-fg">All</Link>} />
              <div className="px-2 pb-3">
                {!projects?.length ? <p className="text-xs text-faint px-3 py-2">No projects yet.</p> : projects.map((p) => (
                  <Link key={p.id} to={`/projects/${p.id}`} className="flex items-center gap-3 px-3 py-2 rounded-lg hover:bg-hover">
                    <Folder className="size-4 text-muted" /><span className="text-sm flex-1 truncate">{p.name}</span><span className="text-[11px] text-faint">{p.asset_count} files</span>
                  </Link>
                ))}
              </div>
            </Card>
            <Card>
              <CardHeader title={myVoices.length ? 'My voices' : 'Voices'} action={<Link to="/voices" className="text-xs text-muted hover:text-fg">Library</Link>} />
              <div className="px-2 pb-3">
                {shownVoices.map((v) => (
                  <Link key={v.id} to={`/tts?voice=${v.id}`} className="flex items-center gap-3 px-3 py-1.5 rounded-lg hover:bg-hover">
                    <VoiceAvatar v={v} size={26} /><span className="text-sm flex-1 truncate">{v.name}</span><Badge>{v.kind}</Badge>
                  </Link>
                ))}
              </div>
            </Card>
          </div>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader title="System" action={<Badge tone={health === 'healthy' ? 'ok' : health === 'degraded' ? 'warn' : 'default'}>{health}</Badge>} />
            {stats ? (
              <div className="px-5 pb-5 space-y-3.5 text-xs">
                <Meter label="CPU" value={stats.cpu_percent / 100} text={`${stats.cpu_percent.toFixed(0)}%`} />
                <Meter label="RAM" value={stats.ram_used / stats.ram_total} text={`${formatBytes(stats.ram_used)} / ${formatBytes(stats.ram_total)}`} />
                {stats.gpu && <Meter label={`VRAM · ${stats.gpu.name.replace('NVIDIA GeForce ', '')}`} value={stats.gpu.vram_used / stats.gpu.vram_total} text={`${formatBytes(stats.gpu.vram_used)} / ${formatBytes(stats.gpu.vram_total)}`} />}
                <Meter label="Disk" value={stats.disk_used / stats.disk_total} text={`EchoMind data ${formatBytes(stats.data_bytes)}`} />
                <div className="flex flex-wrap gap-1.5 pt-1">
                  <Badge tone={stats.cuda_available ? 'ok' : 'warn'}>CUDA {stats.cuda_available ? 'on' : 'off'}</Badge>
                  <Badge tone={stats.ffmpeg ? 'ok' : 'danger'}>FFmpeg</Badge>
                  <Badge tone={stats.ollama.available ? 'ok' : 'warn'}>Ollama</Badge>
                </div>
              </div>
            ) : <div className="px-5 pb-5"><Spinner /></div>}
          </Card>
          <Card>
            <CardHeader title="Models" subtitle={`${ready} of ${models?.length ?? 0} downloaded`} action={<Link to="/models" className="text-xs text-muted hover:text-fg">Manage</Link>} />
            <div className="px-5 pb-4 space-y-1.5">
              {models?.map((m) => (
                <div key={m.id} className="flex items-center justify-between text-xs">
                  <span className="text-muted truncate">{m.name}</span>
                  <span className={clsx('size-1.5 rounded-full shrink-0', m.status === 'loaded' ? 'bg-ok' : m.status === 'installed' ? 'bg-accent' : m.status === 'error' || m.status === 'unavailable' ? 'bg-danger' : 'bg-line-strong')} title={m.status} />
                </div>
              ))}
            </div>
          </Card>
        </div>
      </div>
    </div>
  )
}

function Meter({ label, value, text }: { label: string; value: number; text: string }) {
  return (
    <div>
      <div className="flex justify-between mb-1.5"><span className="text-muted">{label}</span><span className="tabular-nums">{text}</span></div>
      <ProgressBar value={value} />
    </div>
  )
}

export function Activity() {
  const [status, setStatus] = useState('')
  const { data, reload } = usePoll<Job[]>(`/api/jobs?limit=100${status ? `&status=${status}` : ''}`, 3000)
  const toast = useToast()
  return (
    <div>
      <PageHeader title="Activity" description="Every generation and processing job, with status and errors."
        actions={<Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-40" options={[{ value: '', label: 'All statuses' }, ...['queued', 'running', 'succeeded', 'failed', 'cancelled'].map((s) => ({ value: s, label: s }))]} />} />
      <Card className="divide-y divide-line">
        {!data ? <div className="p-6"><Spinner /></div> : !data.length ? <EmptyState icon={<ActivityIcon className="size-5" />} title="No activity yet" /> :
          data.map((j) => <JobRow key={j.id} j={j} onCancel={async () => { try { await api.post(`/api/jobs/${j.id}/cancel`); reload() } catch (e) { toast.error(e) } }} />)}
      </Card>
    </div>
  )
}

export function RecentProjects() {
  const { data } = useFetch<Project[]>('/api/projects?limit=20')
  return (
    <div>
      <PageHeader title="Recent Projects" description="Projects you've worked on most recently." />
      {!data ? <Spinner /> : !data.length ? <Card><EmptyState icon={<Folder className="size-5" />} title="No projects yet" action={<Link to="/projects"><Button variant="primary">Create a project</Button></Link>} /></Card> : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {data.map((p) => (
            <Link key={p.id} to={`/projects/${p.id}`}><Card className="p-4 hover:border-line-strong transition h-full">
              <Folder className="size-5 text-accent" /><p className="text-sm font-medium mt-3">{p.name}</p>
              <p className="text-xs text-muted mt-0.5 line-clamp-2">{p.description || 'No description'}</p>
              <p className="text-[11px] text-faint mt-3">{p.asset_count} files · updated {timeAgo(p.updated_at)}</p>
            </Card></Link>
          ))}
        </div>
      )}
    </div>
  )
}
