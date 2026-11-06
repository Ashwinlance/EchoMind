import { Info, Mic, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useToast } from '../components/toast'
import { Badge, Card, CardHeader, Field, PageHeader, Select, Stat } from '../components/ui'
import { VoiceSelect } from '../components/workflow'
import { openAudioSocket, PcmStreamPlayer } from '../lib/stream'
import { MicCapture } from '../lib/mic'

const MIC_RATE = 16000

export default function VoiceChanger() {
  const toast = useToast()
  const [voiceId, setVoiceId] = useState('')
  const [chunk, setChunk] = useState('2')
  const [live, setLive] = useState(false)
  const [level, setLevel] = useState(0)
  const [stats, setStats] = useState({ chunks: 0, latency: 0, rtf: 0 })
  const ws = useRef<WebSocket | null>(null)
  const mic = useRef<MicCapture | null>(null)
  const player = useRef<PcmStreamPlayer | null>(null)

  const stop = () => {
    mic.current?.stop(); mic.current = null
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify({ type: 'stop' }))
    ws.current?.close(); ws.current = null
    setLive(false); setLevel(0)
  }
  useEffect(() => () => { stop(); player.current?.close() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    if (!voiceId) return toast.error('Choose a target voice')
    player.current ??= new PcmStreamPlayer()
    const sock = openAudioSocket('/ws/vc', { voice_id: voiceId, sample_rate: MIC_RATE, chunk_seconds: Number(chunk) }, {
      onStart: (sr) => player.current!.start(sr),
      onAudio: (b) => player.current!.push(b),
      onEvent: (e) => { if (e.type === 'stats') setStats({ chunks: Number(e.chunks), latency: Number(e.latency), rtf: Number(e.rtf) }) },
      onError: (m) => { toast.error(m); stop() },
    })
    ws.current = sock
    sock.addEventListener('open', async () => {
      try {
        const m = new MicCapture(MIC_RATE, (pcm, rms) => {
          setLevel(rms)
          if (sock.readyState === WebSocket.OPEN) sock.send(pcm.buffer)
        })
        await m.start()
        mic.current = m
        setLive(true)
      } catch (e) { toast.error(e); stop() }
    })
  }

  return (
    <div>
      <PageHeader title="Voice Changer" description="Speak into your microphone and hear yourself in another voice."
        badge={<Badge tone="warn">Near-real-time</Badge>} />
      <div className="grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-5">
        <Card className="p-8 flex flex-col items-center justify-center min-h-[360px]">
          <div className="relative grid place-items-center mb-6">
            <div className="absolute rounded-full bg-accent/15 transition-all duration-100"
              style={{ width: 120 + Math.min(1, level * 8) * 120, height: 120 + Math.min(1, level * 8) * 120 }} />
            <button onClick={live ? stop : start} aria-label={live ? 'Stop' : 'Start'}
              className={`relative size-28 rounded-full grid place-items-center transition ${live ? 'bg-danger text-white' : 'bg-fg text-bg hover:bg-white'}`}>
              {live ? <Square className="size-8" fill="currentColor" /> : <Mic className="size-9" />}
            </button>
          </div>
          <p className="text-sm text-muted">{live ? 'Listening — converted audio plays back with a short delay' : 'Press to start live conversion'}</p>
          {live && <p className="text-xs text-faint mt-1">Use headphones to avoid feedback.</p>}
        </Card>
        <div className="space-y-4">
          <Card className="p-4 space-y-4">
            <Field label="Target voice"><VoiceSelect value={voiceId} onChange={(id) => setVoiceId(id)} /></Field>
            <Field label="Chunk length" hint="Shorter = lower latency but more artefacts">
              <Select value={chunk} onChange={(e) => setChunk(e.target.value)} disabled={live}
                options={[{ value: '1', label: '1 second' }, { value: '1.5', label: '1.5 seconds' }, { value: '2', label: '2 seconds' }, { value: '3', label: '3 seconds' }]} />
            </Field>
          </Card>
          <Card>
            <CardHeader title="Session" />
            <div className="px-5 pb-5 grid grid-cols-3 gap-3">
              <Stat label="Chunks" value={stats.chunks} />
              <Stat label="Latency" value={`${stats.latency.toFixed(1)}s`} />
              <Stat label="RTF" value={stats.rtf.toFixed(2)} sub="<1 keeps up" />
            </div>
          </Card>
          <div className="flex gap-2 rounded-xl border border-line bg-raised p-3.5 text-[11.5px] text-muted">
            <Info className="size-3.5 shrink-0 mt-0.5 text-accent" />
            <p>Zero-shot conversion runs chunk-by-chunk, so expect roughly chunk length + processing time of delay on a 4 GB GPU. For full-quality offline conversion use <Link to="/speech-to-speech" className="text-accent hover:underline">Speech to Speech</Link>.</p>
          </div>
        </div>
      </div>
    </div>
  )
}
