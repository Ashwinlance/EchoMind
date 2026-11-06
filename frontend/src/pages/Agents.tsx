import clsx from 'clsx'
import { Bot, MessageSquare, Mic, PhoneOff, Plus, Send, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Slider, Spinner, Textarea } from '../components/ui'
import { LanguageSelect, VoiceSelect } from '../components/workflow'
import { api, timeAgo } from '../lib/api'
import { useFetch } from '../lib/hooks'
import { MicCapture, concatPcm } from '../lib/mic'
import { openAudioSocket, PcmStreamPlayer } from '../lib/stream'
import type { Agent, Conversation } from '../lib/types'

export function AgentsList() {
  const { data, loading, reload } = useFetch<Agent[]>('/api/agents')
  const nav = useNavigate()
  const toast = useToast()
  const remove = async (a: Agent) => {
    if (!confirm(`Delete agent “${a.name}”?`)) return
    try { await api.del(`/api/agents/${a.id}`); reload() } catch (e) { toast.error(e) }
  }
  return (
    <div>
      <PageHeader title="Voice Agents" description="Conversational assistants that listen, think with a local LLM, and talk back."
        actions={<Button variant="primary" icon={<Plus className="size-4" />} onClick={() => nav('/agents/builder')}>New agent</Button>} />
      {loading && !data ? <div className="py-16 grid place-items-center"><Spinner /></div> : !data?.length ? (
        <Card><EmptyState icon={<Bot className="size-5" />} title="No agents yet" body="Create an agent with its own instructions, voice and personality."
          action={<Button variant="primary" onClick={() => nav('/agents/builder')}>Create your first agent</Button>} /></Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {data.map((a) => (
            <Card key={a.id} className="p-4 flex flex-col">
              <div className="flex items-start gap-3">
                <div className="size-10 rounded-xl brand-gradient grid place-items-center text-black"><Bot className="size-5" /></div>
                <div className="min-w-0 flex-1"><p className="text-sm font-medium truncate">{a.name}</p><p className="text-xs text-muted line-clamp-2">{a.description || a.system_prompt}</p></div>
              </div>
              <div className="flex flex-wrap gap-1.5 mt-3"><Badge>{a.llm_model}</Badge><Badge>{a.language.toUpperCase()}</Badge></div>
              <div className="flex gap-2 mt-4 pt-3 border-t border-line">
                <Button size="sm" variant="primary" icon={<Mic className="size-3.5" />} onClick={() => nav(`/agents/test?agent=${a.id}`)}>Talk</Button>
                <Button size="sm" onClick={() => nav(`/agents/builder?id=${a.id}`)}>Edit</Button>
                <Button size="sm" variant="ghost" onClick={() => nav(`/conversations?agent=${a.id}`)}>History</Button>
                <button aria-label="Delete agent" onClick={() => remove(a)} className="ml-auto text-faint hover:text-danger"><Trash2 className="size-4" /></button>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}

export function AgentBuilder() {
  const [params] = useSearchParams()
  const id = params.get('id')
  const nav = useNavigate()
  const toast = useToast()
  const { data: llms } = useFetch<{ models: string[]; available: boolean; default: string }>('/api/llm/models')
  const [a, setA] = useState<Partial<Agent>>({
    name: '', description: '', language: 'en', temperature: 0.7, llm_model: '', voice_id: null,
    system_prompt: 'You are a friendly, concise voice assistant. Keep answers short and conversational — one to three sentences — because they will be spoken aloud. Never use markdown, lists or emoji.',
    first_message: 'Hi! How can I help you today?',
  })
  const [saving, setSaving] = useState(false)
  useEffect(() => { if (id) api.get<Agent>(`/api/agents/${id}`).then(setA).catch(toast.error) }, [id]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!a.llm_model && llms?.default) setA((x) => ({ ...x, llm_model: llms.default })) }, [llms, a.llm_model])
  const set = <K extends keyof Agent>(k: K, v: Agent[K]) => setA((x) => ({ ...x, [k]: v }))

  const save = async (andTest = false) => {
    if (!a.name?.trim()) return toast.error('Give the agent a name')
    setSaving(true)
    try {
      const saved = id ? await api.patch<Agent>(`/api/agents/${id}`, a) : await api.post<Agent>('/api/agents', a)
      toast.ok('Agent saved')
      nav(andTest ? `/agents/test?agent=${saved.id}` : '/agents')
    } catch (e) { toast.error(e) } finally { setSaving(false) }
  }

  return (
    <div>
      <PageHeader title={id ? 'Edit agent' : 'Agent Builder'} description="Configure the agent's personality, knowledge, language and voice."
        actions={<><Button onClick={() => save(false)} loading={saving}>Save</Button><Button variant="primary" icon={<Mic className="size-4" />} onClick={() => save(true)} loading={saving}>Save &amp; test</Button></>} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_340px] gap-5">
        <Card className="p-5 space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Name"><Input value={a.name} onChange={(e) => set('name', e.target.value)} placeholder="Support assistant" /></Field>
            <Field label="Description"><Input value={a.description} onChange={(e) => set('description', e.target.value)} placeholder="What this agent is for" /></Field>
          </div>
          <Field label="Instructions (system prompt)" hint="Describe role, tone, constraints and any knowledge the agent needs."><Textarea rows={12} value={a.system_prompt} onChange={(e) => set('system_prompt', e.target.value)} /></Field>
          <Field label="First message" hint="Spoken when a conversation starts. Leave empty to wait for the user."><Input value={a.first_message} onChange={(e) => set('first_message', e.target.value)} /></Field>
        </Card>
        <Card className="p-4 space-y-4 h-fit">
          <Field label="Voice"><VoiceSelect value={a.voice_id ?? ''} onChange={(v) => set('voice_id', v || null)} /></Field>
          <Field label="Language"><LanguageSelect task="tts" value={a.language ?? 'en'} onChange={(v) => set('language', v)} /></Field>
          <Field label="Language model" hint={llms && !llms.available ? 'Ollama is not running — start it to use agents.' : 'Served locally by Ollama. Smaller models respond faster.'}>
            <Select value={a.llm_model ?? ''} onChange={(e) => set('llm_model', e.target.value)}
              options={(llms?.models ?? []).length ? llms!.models.map((m) => ({ value: m, label: m })) : [{ value: '', label: 'No local models found' }]} />
          </Field>
          <Slider label="Creativity" value={a.temperature ?? 0.7} min={0} max={1.5} onChange={(v) => set('temperature', v)} />
        </Card>
      </div>
    </div>
  )
}

export function ConversationHistory() {
  const [params] = useSearchParams()
  const agentFilter = params.get('agent') ?? ''
  const { data, reload } = useFetch<Conversation[]>(`/api/conversations${agentFilter ? `?agent_id=${agentFilter}` : ''}`)
  const { data: agents } = useFetch<Agent[]>('/api/agents')
  const [sel, setSel] = useState<Conversation | null>(null)
  const toast = useToast()
  const name = (id: string) => agents?.find((a) => a.id === id)?.name ?? 'Deleted agent'
  const remove = async (c: Conversation) => { try { await api.del(`/api/conversations/${c.id}`); setSel(null); reload() } catch (e) { toast.error(e) } }
  return (
    <div>
      <PageHeader title="Conversation History" description="Every agent conversation with its full transcript and audio." />
      <div className="grid grid-cols-1 lg:grid-cols-[320px_1fr] gap-5">
        <Card className="overflow-hidden h-fit">
          {!data?.length ? <EmptyState icon={<MessageSquare className="size-5" />} title="No conversations yet" /> : (
            <ul className="divide-y divide-line max-h-[640px] overflow-y-auto">
              {data.map((c) => (
                <li key={c.id}><button onClick={() => setSel(c)} className={clsx('w-full text-left px-4 py-3 hover:bg-hover', sel?.id === c.id && 'bg-hover')}>
                  <p className="text-sm truncate">{c.title || 'Conversation'}</p>
                  <p className="text-[11px] text-faint">{name(c.agent_id)} · {c.messages.length} messages · {timeAgo(c.created_at)}</p>
                </button></li>
              ))}
            </ul>
          )}
        </Card>
        {sel ? (
          <Card>
            <CardHeader title={sel.title || 'Conversation'} subtitle={`${name(sel.agent_id)} · ${new Date(sel.created_at).toLocaleString()}`}
              action={<Button size="sm" variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => remove(sel)}>Delete</Button>} />
            <div className="border-t border-line p-5 space-y-3 max-h-[640px] overflow-y-auto"><Transcript messages={sel.messages} /></div>
          </Card>
        ) : <Card><EmptyState icon={<MessageSquare className="size-5" />} title="Select a conversation" /></Card>}
      </div>
    </div>
  )
}

function Transcript({ messages, partial }: { messages: Conversation['messages']; partial?: string }) {
  return (
    <>
      {messages.map((m, i) => (
        <div key={i} className={clsx('flex', m.role === 'user' ? 'justify-end' : 'justify-start')}>
          <div className={clsx('max-w-[80%] rounded-2xl px-3.5 py-2 text-sm leading-relaxed', m.role === 'user' ? 'bg-fg text-bg rounded-br-md' : 'bg-raised border border-line rounded-bl-md')}>
            {m.content}
            {m.asset_id && <audio controls src={`/api/assets/${m.asset_id}/content`} className="mt-2 h-8 w-full" />}
          </div>
        </div>
      ))}
      {partial && <div className="flex justify-start"><div className="max-w-[80%] rounded-2xl rounded-bl-md px-3.5 py-2 text-sm bg-raised border border-line">{partial}<span className="inline-block w-1.5 h-3.5 bg-accent ml-0.5 animate-pulse align-middle" /></div></div>}
    </>
  )
}

type CallState = 'idle' | 'connecting' | 'listening' | 'user_speaking' | 'thinking' | 'speaking'
const MIC_RATE = 16000

export function AgentTesting() {
  const [params] = useSearchParams()
  const toast = useToast()
  const { data: agents } = useFetch<Agent[]>('/api/agents')
  const [agentId, setAgentId] = useState(params.get('agent') ?? '')
  const [state, setState] = useState<CallState>('idle')
  const [messages, setMessages] = useState<Conversation['messages']>([])
  const [partial, setPartial] = useState('')
  const [typed, setTyped] = useState('')
  const [level, setLevel] = useState(0)
  const [threshold, setThreshold] = useState(0.02)
  const [latency, setLatency] = useState<number | null>(null)
  const ws = useRef<WebSocket | null>(null)
  const mic = useRef<MicCapture | null>(null)
  const player = useRef<PcmStreamPlayer | null>(null)
  const stateRef = useRef<CallState>('idle')
  const vad = useRef({ speaking: false, silentMs: 0, speechMs: 0, buf: [] as Int16Array[], pre: [] as Int16Array[] })
  const sentAt = useRef(0)
  const scroller = useRef<HTMLDivElement>(null)
  const thresholdRef = useRef(threshold)
  thresholdRef.current = threshold

  useEffect(() => { if (!agentId && agents?.length) setAgentId(agents[0].id) }, [agents, agentId])
  useEffect(() => { scroller.current?.scrollTo({ top: 1e9 }) }, [messages, partial])
  const setS = (s: CallState) => { stateRef.current = s; setState(s) }

  const hangup = () => {
    mic.current?.stop(); mic.current = null
    player.current?.stop()
    ws.current?.close(1000); ws.current = null
    setS('idle'); setPartial(''); setLevel(0)
  }
  useEffect(() => () => { hangup(); player.current?.close() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const onFrame = (pcm: Int16Array, rms: number) => {
    setLevel(rms)
    const v = vad.current
    const ms = (pcm.length / MIC_RATE) * 1000
    const loud = rms > thresholdRef.current
    if (!v.speaking) {
      v.pre.push(pcm); if (v.pre.length > 3) v.pre.shift()
      if (loud) {
        v.speechMs += ms
        if (v.speechMs > 120) {
          v.speaking = true; v.silentMs = 0; v.buf = [...v.pre]
          // barge-in: user starts talking while the agent is speaking/thinking
          if (stateRef.current === 'speaking' || stateRef.current === 'thinking') {
            player.current?.stop()
            ws.current?.send(JSON.stringify({ type: 'interrupt' }))
            setPartial('')
          }
          setS('user_speaking')
        }
      } else v.speechMs = 0
    } else {
      v.buf.push(pcm)
      v.silentMs = loud ? 0 : v.silentMs + ms
      if (v.silentMs > 700) {
        const audio = concatPcm(v.buf)
        v.speaking = false; v.speechMs = 0; v.buf = []; v.pre = []
        if (audio.length > MIC_RATE * 0.4 && ws.current?.readyState === WebSocket.OPEN) {
          ws.current.send(audio.buffer)
          ws.current.send(JSON.stringify({ type: 'end_of_utterance', sample_rate: MIC_RATE }))
          sentAt.current = performance.now()
          setS('thinking')
        } else setS('listening')
      }
    }
  }

  const call = async () => {
    if (!agentId) return toast.error('Choose an agent')
    player.current ??= new PcmStreamPlayer()
    setMessages([]); setPartial(''); setLatency(null); setS('connecting')
    let firstAudio = true
    const sock = openAudioSocket(`/ws/agents/${agentId}`, { type: 'start' }, {
      onStart: (sr) => player.current!.start(sr),
      onAudio: (b) => {
        if (firstAudio && sentAt.current) { setLatency((performance.now() - sentAt.current) / 1000); firstAudio = false }
        player.current!.push(b)
        if (stateRef.current === 'thinking') setS('speaking')
      },
      onEvent: (e) => {
        if (e.type === 'user_transcript') setMessages((m) => [...m, { role: 'user', content: String(e.text), at: new Date().toISOString() }])
        if (e.type === 'assistant_delta') setPartial((p) => p + String(e.text))
        if (e.type === 'assistant_done') {
          setMessages((m) => [...m, { role: 'assistant', content: String(e.text), at: new Date().toISOString() }])
          setPartial(''); firstAudio = true
          if (stateRef.current !== 'user_speaking') setS('listening')
        }
        if (e.type === 'ready') setS('listening')
      },
      onError: (m) => { toast.error(m); hangup() },
    })
    ws.current = sock
    sock.addEventListener('open', async () => {
      try { const m = new MicCapture(MIC_RATE, onFrame); await m.start(); mic.current = m }
      catch (e) { toast.error(e); hangup() }
    })
  }

  const sendText = () => {
    if (!typed.trim() || ws.current?.readyState !== WebSocket.OPEN) return
    player.current?.stop()
    ws.current.send(JSON.stringify({ type: 'text', text: typed }))
    sentAt.current = performance.now()
    setTyped(''); setS('thinking')
  }

  const live = state !== 'idle'
  const label: Record<CallState, string> = { idle: 'Not connected', connecting: 'Connecting…', listening: 'Listening', user_speaking: 'Hearing you…', thinking: 'Thinking…', speaking: 'Speaking — talk to interrupt' }

  return (
    <div>
      <PageHeader title="Agent Testing" description="Talk to an agent live. Start speaking at any time to interrupt it." />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-5">
        <Card className="flex flex-col h-[640px]">
          <div className="flex items-center justify-between px-5 py-3 border-b border-line">
            <div className="flex items-center gap-2 text-sm"><span className={clsx('size-2 rounded-full', live ? 'bg-ok animate-pulse' : 'bg-faint')} />{label[state]}</div>
            {latency != null && <Badge>First audio {latency.toFixed(1)}s</Badge>}
          </div>
          <div ref={scroller} className="flex-1 overflow-y-auto p-5 space-y-3">
            {!messages.length && !partial && <EmptyState icon={<Bot className="size-5" />} title={live ? 'Say something…' : 'Start a call to begin'} />}
            <Transcript messages={messages} partial={partial} />
          </div>
          <div className="border-t border-line p-3 flex gap-2">
            <Input value={typed} onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && sendText()} placeholder={live ? 'Or type a message…' : 'Start a call first'} disabled={!live} />
            <Button icon={<Send className="size-4" />} onClick={sendText} disabled={!live || !typed.trim()}>Send</Button>
          </div>
        </Card>
        <div className="space-y-4">
          <Card className="p-4 space-y-4">
            <Field label="Agent"><Select value={agentId} onChange={(e) => setAgentId(e.target.value)} disabled={live}
              options={(agents ?? []).length ? agents!.map((a) => ({ value: a.id, label: a.name })) : [{ value: '', label: 'No agents — create one first' }]} /></Field>
            <div className="flex flex-col items-center py-4">
              <div className="relative grid place-items-center">
                <div className="absolute rounded-full bg-accent/15 transition-all duration-100" style={{ width: 88 + Math.min(1, level * 10) * 70, height: 88 + Math.min(1, level * 10) * 70 }} />
                <button onClick={live ? hangup : call} aria-label={live ? 'End call' : 'Start call'}
                  className={clsx('relative size-20 rounded-full grid place-items-center transition', live ? 'bg-danger text-white' : 'bg-fg text-bg hover:bg-white')}>
                  {live ? <PhoneOff className="size-7" /> : <Mic className="size-7" />}
                </button>
              </div>
            </div>
            <Slider label="Mic sensitivity (speech threshold)" value={threshold} min={0.005} max={0.08} step={0.001} onChange={setThreshold} format={(v) => v.toFixed(3)} left="Sensitive" right="Strict" />
            <div className="h-1.5 rounded-full bg-line overflow-hidden relative">
              <div className="h-full bg-accent transition-all duration-75" style={{ width: `${Math.min(100, (level / 0.1) * 100)}%` }} />
              <div className="absolute inset-y-0 w-px bg-warn" style={{ left: `${(threshold / 0.1) * 100}%` }} />
            </div>
            <p className="text-[11px] text-faint">Use headphones so the agent doesn't hear itself.</p>
          </Card>
        </div>
      </div>
    </div>
  )
}
