import { wsUrl } from './api'

/**
 * Plays 16-bit mono PCM chunks gaplessly as they arrive over a WebSocket.
 * Protocol (server → client):
 *   text  {"type":"start","sample_rate":24000}
 *   binary  PCM16LE mono samples (any number of frames)
 *   text  {"type":"progress","index":n,"total":m,"text":"..."}
 *   text  {"type":"done","asset":{...}} | {"type":"error","message":"..."}
 */
export class PcmStreamPlayer {
  private ctx: AudioContext | null = null
  private nextTime = 0
  private rate = 24000
  private sources: AudioBufferSourceNode[] = []
  firstAudioAt: number | null = null

  start(sampleRate: number) {
    this.rate = sampleRate
    this.ctx ??= new AudioContext()
    void this.ctx.resume()
    this.nextTime = this.ctx.currentTime + 0.08
  }

  push(buf: ArrayBuffer) {
    if (!this.ctx) return
    const pcm = new Int16Array(buf)
    if (!pcm.length) return
    const audio = this.ctx.createBuffer(1, pcm.length, this.rate)
    const ch = audio.getChannelData(0)
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768
    const src = this.ctx.createBufferSource()
    src.buffer = audio
    src.connect(this.ctx.destination)
    const at = Math.max(this.nextTime, this.ctx.currentTime + 0.02)
    src.start(at)
    this.nextTime = at + audio.duration
    this.sources.push(src)
    src.onended = () => { this.sources = this.sources.filter((s) => s !== src) }
    this.firstAudioAt ??= performance.now()
  }

  stop() {
    this.sources.forEach((s) => { try { s.stop() } catch { /* already stopped */ } })
    this.sources = []
    if (this.ctx) this.nextTime = this.ctx.currentTime
  }

  close() { this.stop(); void this.ctx?.close(); this.ctx = null }
}

export interface StreamHandlers {
  onStart?: (sampleRate: number) => void
  onAudio?: (buf: ArrayBuffer) => void
  onEvent?: (e: Record<string, unknown>) => void
  onDone?: (e: Record<string, unknown>) => void
  onError?: (msg: string) => void
}

/** Opens a JSON+binary WebSocket, sends `init`, routes frames to handlers. */
export function openAudioSocket(path: string, init: unknown, h: StreamHandlers): WebSocket {
  const ws = new WebSocket(wsUrl(path))
  ws.binaryType = 'arraybuffer'
  let finished = false
  ws.onopen = () => ws.send(JSON.stringify(init))
  ws.onmessage = (ev) => {
    if (typeof ev.data !== 'string') { h.onAudio?.(ev.data as ArrayBuffer); return }
    let msg: Record<string, unknown>
    try { msg = JSON.parse(ev.data) } catch { return }
    if (msg.type === 'start') h.onStart?.(Number(msg.sample_rate))
    else if (msg.type === 'done') { finished = true; h.onDone?.(msg) }
    else if (msg.type === 'error') { finished = true; h.onError?.(String(msg.message)) }
    h.onEvent?.(msg)
  }
  ws.onerror = () => { if (!finished) h.onError?.('Connection to the local engine failed') }
  ws.onclose = (ev) => { if (!finished && ev.code !== 1000) h.onError?.(ev.reason || 'Connection closed') }
  return ws
}
