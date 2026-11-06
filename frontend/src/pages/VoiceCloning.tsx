import { CheckCircle2, Info, Mic2, ShieldCheck, Sparkles, Trash2, Zap } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileDrop, Recorder } from '../components/audio'
import { ConsentPanel, type ConsentReport } from '../components/consent'
import { useToast } from '../components/toast'
import { Badge, Button, Card, CardHeader, Field, Input, PageHeader, Select, Textarea } from '../components/ui'
import { JobProgress, LanguageSelect } from '../components/workflow'
import { api } from '../lib/api'
import { useJobRunner } from '../lib/hooks'
import type { Job, Voice } from '../lib/types'

const CONSENT_SCRIPT = 'I, {name}, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use.'

export default function VoiceCloning() {
  const toast = useToast()
  const nav = useNavigate()
  const [mode, setMode] = useState<'instant' | 'professional'>('instant')
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [language, setLanguage] = useState('en')
  const [gender, setGender] = useState('')
  const [accent, setAccent] = useState('')
  const [samples, setSamples] = useState<File[]>([])
  const [speaker, setSpeaker] = useState('')
  const [relationship, setRelationship] = useState<'self' | 'authorized'>('self')
  const [attested, setAttested] = useState(false)
  const [consentFile, setConsentFile] = useState<File | null>(null)
  const [consentReport, setConsentReport] = useState<ConsentReport | null>(null)
  const [busy, setBusy] = useState(false)
  const runner = useJobRunner<{ voice: Voice }>()

  const statement = CONSENT_SCRIPT.replace('{name}', speaker.trim() || '[speaker name]')
  const minSamples = mode === 'professional' ? 3 : 1
  // The consent check must pass before submitting; the server re-verifies the recording independently.
  const ready = name.trim() && samples.length >= minSamples && speaker.trim() && attested && consentFile && consentReport?.passed

  const submit = async () => {
    if (!ready) return
    const fd = new FormData()
    fd.append('name', name); fd.append('description', description); fd.append('language', language)
    fd.append('mode', mode); fd.append('gender', gender); fd.append('accent', accent)
    fd.append('speaker_name', speaker.trim()); fd.append('relationship', relationship)
    fd.append('statement', statement); fd.append('attested', String(attested))
    samples.forEach((f) => fd.append('samples', f))
    fd.append('consent_recording', consentFile!)
    setBusy(true)
    try {
      const r = await runner.run(() => api.upload<Job>('/api/voices/clone', fd))
      if (r?.voice) { toast.ok(`“${r.voice.name}” added to your library`); nav('/voices') }
    } finally { setBusy(false) }
  }

  return (
    <div>
      <PageHeader title="Voice Cloning" description="Create a voice from recordings you own or are authorized to use." />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-6">
        {([
          { k: 'instant', icon: Zap, title: 'Instant voice clone', body: 'One clean 10–30 s sample. Zero-shot — ready in seconds. Best for quick results.' },
          { k: 'professional', icon: Sparkles, title: 'Professional voice clone', body: '3+ samples (ideally 2–10 min total). EchoMind cleans each sample, selects the best reference segments and builds a multi-reference profile for more consistent output.' },
        ] as const).map((o) => (
          <button key={o.k} onClick={() => setMode(o.k)}
            className={`text-left rounded-xl border p-4 transition ${mode === o.k ? 'border-accent/50 bg-accent/5' : 'border-line bg-panel hover:border-line-strong'}`}>
            <div className="flex items-center gap-2 mb-1.5"><o.icon className="size-4 text-accent" /><span className="text-sm font-semibold">{o.title}</span>
              {mode === o.k && <CheckCircle2 className="size-4 text-accent ml-auto" />}</div>
            <p className="text-xs text-muted leading-relaxed">{o.body}</p>
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <Card>
          <CardHeader title="1 · Voice samples" subtitle={`${samples.length} added · minimum ${minSamples}`} icon={<Mic2 className="size-4" />} />
          <div className="px-5 pb-5 space-y-3">
            <FileDrop accept="audio/*,.wav,.mp3,.flac,.ogg,.m4a,.webm" multiple onFiles={(f) => setSamples((s) => [...s, ...f])}
              label="Drop voice recordings" hint="Clear speech, one speaker, minimal background noise" />
            <div className="flex items-center gap-3"><span className="text-xs text-muted">or</span><Recorder onRecorded={(f) => setSamples((s) => [...s, f])} /></div>
            {samples.length > 0 && (
              <ul className="rounded-xl border border-line divide-y divide-line">
                {samples.map((f, i) => (
                  <li key={i} className="flex items-center justify-between px-3 py-2 text-sm">
                    <span className="truncate">{f.name}</span>
                    <span className="flex items-center gap-2 text-xs text-faint">{(f.size / 1024 / 1024).toFixed(1)} MB
                      <button aria-label="Remove sample" onClick={() => setSamples((s) => s.filter((_, j) => j !== i))} className="hover:text-danger"><Trash2 className="size-3.5" /></button></span>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex gap-2 rounded-lg bg-raised border border-line p-3 text-[11.5px] text-muted">
              <Info className="size-3.5 shrink-0 mt-0.5 text-accent" />
              <p>Cloning is zero-shot: the model conditions on your reference audio at generation time — no training run is required. Professional mode improves consistency by cleaning every sample, picking the best reference segments and averaging the speaker embedding across all samples; it does not fine-tune model weights.</p>
            </div>
          </div>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title="2 · Voice details" />
            <div className="px-5 pb-5 grid grid-cols-2 gap-3">
              <Field label="Name" className="col-span-2"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. My narration voice" /></Field>
              <Field label="Description" className="col-span-2"><Textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Warm, mid-paced, slight smile…" /></Field>
              <Field label="Primary language"><LanguageSelect task="tts" engine="chatterbox-multilingual" value={language} onChange={setLanguage} /></Field>
              <Field label="Gender"><Select value={gender} onChange={(e) => setGender(e.target.value)} options={[{ value: '', label: 'Unspecified' }, { value: 'female', label: 'Female' }, { value: 'male', label: 'Male' }, { value: 'neutral', label: 'Neutral' }]} /></Field>
              <Field label="Accent" className="col-span-2"><Input value={accent} onChange={(e) => setAccent(e.target.value)} placeholder="e.g. Indian English" /></Field>
            </div>
          </Card>

          <Card className="border-accent/20">
            <CardHeader title="3 · Consent verification" subtitle="Required for every cloned voice" icon={<ShieldCheck className="size-4 text-ok" />} />
            <div className="px-5 pb-5 space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <Field label="Speaker's full name"><Input value={speaker} onChange={(e) => setSpeaker(e.target.value)} /></Field>
                <Field label="Whose voice is this?"><Select value={relationship} onChange={(e) => setRelationship(e.target.value as 'self' | 'authorized')}
                  options={[{ value: 'self', label: 'My own voice' }, { value: 'authorized', label: 'Someone who authorized me' }]} /></Field>
              </div>
              <ConsentPanel speaker={speaker} statement={statement} file={consentFile} onFile={setConsentFile} samples={samples} onResult={setConsentReport} />
              <label className="flex items-start gap-2.5 text-xs text-muted cursor-pointer">
                <input type="checkbox" checked={attested} onChange={(e) => setAttested(e.target.checked)} className="mt-0.5 accent-[#2dd4bf]" />
                <span>I confirm I have the right to clone this voice, the speaker gave informed consent, and I will not use it to impersonate, deceive or harm anyone.</span>
              </label>
              <p className="text-[11px] text-faint">Before saving, EchoMind transcribes the consent recording to check it matches the statement and speaker's name, and compares speaker embeddings to confirm the same person recorded the consent and the samples.</p>
            </div>
          </Card>

          <JobProgress job={runner.job} running={runner.running} error={runner.error} />
          <div className="flex items-center justify-end gap-3">
            {!ready && <Badge tone="warn">{!name.trim() ? 'Add a name' : samples.length < minSamples ? `Add ${minSamples - samples.length} more sample(s)` : !speaker.trim() ? 'Add speaker name' : !consentFile ? 'Record consent' : !consentReport ? 'Checking consent recording…' : !consentReport.passed ? 'Consent recording not verified' : 'Confirm attestation'}</Badge>}
            <Button variant="primary" size="lg" disabled={!ready} loading={busy} onClick={submit}>Create {mode === 'instant' ? 'instant' : 'professional'} clone</Button>
          </div>
        </div>
      </div>
    </div>
  )
}
