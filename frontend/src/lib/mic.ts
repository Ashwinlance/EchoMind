/**
 * Microphone capture that delivers mono PCM16 frames at a target sample rate.
 * Uses a ScriptProcessorNode for broad compatibility (no worklet file needed).
 */
export class MicCapture {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private node: ScriptProcessorNode | null = null
  private src: MediaStreamAudioSourceNode | null = null
  level = 0
  private targetRate: number
  private onFrame: (pcm: Int16Array, rms: number) => void

  constructor(targetRate: number, onFrame: (pcm: Int16Array, rms: number) => void) {
    this.targetRate = targetRate
    this.onFrame = onFrame
  }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } })
    this.ctx = new AudioContext()
    this.src = this.ctx.createMediaStreamSource(this.stream)
    this.node = this.ctx.createScriptProcessor(4096, 1, 1)
    const ratio = this.ctx.sampleRate / this.targetRate
    this.node.onaudioprocess = (e) => {
      const input = e.inputBuffer.getChannelData(0)
      const outLen = Math.floor(input.length / ratio)
      const out = new Int16Array(outLen)
      let sum = 0
      for (let i = 0; i < outLen; i++) {
        // simple averaging decimator
        const s0 = Math.floor(i * ratio), s1 = Math.min(input.length, Math.floor((i + 1) * ratio))
        let acc = 0
        for (let j = s0; j < s1; j++) acc += input[j]
        const v = acc / Math.max(1, s1 - s0)
        sum += v * v
        out[i] = Math.max(-1, Math.min(1, v)) * 32767
      }
      const rms = Math.sqrt(sum / Math.max(1, outLen))
      this.level = rms
      this.onFrame(out, rms)
    }
    this.src.connect(this.node)
    // ScriptProcessor only runs when connected; route through a muted gain.
    const mute = this.ctx.createGain()
    mute.gain.value = 0
    this.node.connect(mute).connect(this.ctx.destination)
  }

  stop() {
    this.node?.disconnect(); this.src?.disconnect()
    this.stream?.getTracks().forEach((t) => t.stop())
    void this.ctx?.close()
    this.ctx = null; this.stream = null; this.node = null; this.src = null
  }
}

export function concatPcm(chunks: Int16Array[]): Int16Array {
  const n = chunks.reduce((a, c) => a + c.length, 0)
  const out = new Int16Array(n)
  let o = 0
  for (const c of chunks) { out.set(c, o); o += c.length }
  return out
}
