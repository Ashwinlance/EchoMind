export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Asset {
  id: string
  kind: string
  title: string
  filename: string
  mime: string
  size: number
  duration: number | null
  sample_rate: number | null
  origin: 'upload' | 'generated' | 'sample'
  project_id: string | null
  meta: Record<string, unknown>
  created_at: string
  url: string
}

export interface Job {
  id: string
  type: string
  status: JobStatus
  progress: number
  message: string
  params: Record<string, unknown>
  result: Record<string, unknown> | null
  error: string | null
  project_id: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface Consent {
  speaker_name: string
  relationship: 'self' | 'authorized'
  statement: string
  attested: boolean
  consent_asset_id: string | null
  created_at: string
}

export interface Voice {
  id: string
  name: string
  description: string
  engine: string
  kind: 'preset' | 'instant' | 'professional' | 'designed'
  language: string
  gender: string | null
  accent: string | null
  tags: string[]
  category: string
  favorite: boolean
  preview_asset_id: string | null
  sample_asset_ids: string[]
  consent: Consent | null
  settings: Record<string, unknown>
  created_at: string
}

export type ModelStatus = 'not_installed' | 'downloading' | 'installed' | 'loading' | 'loaded' | 'error' | 'unavailable'

export interface ModelInfo {
  id: string
  name: string
  task: string
  description: string
  license: string
  commercial_use: boolean
  languages: string[]
  capabilities: Record<string, unknown>
  status: ModelStatus
  device: string | null
  vram_mb: number
  size_mb: number
  heavy: boolean
  error: string | null
  requires: string[]
  can_uninstall?: boolean
}

export interface Project {
  id: string
  name: string
  description: string
  created_at: string
  updated_at: string
  asset_count: number
}

export interface Agent {
  id: string
  name: string
  description: string
  system_prompt: string
  first_message: string
  voice_id: string | null
  llm_model: string
  language: string
  temperature: number
  created_at: string
}

export interface Conversation {
  id: string
  agent_id: string
  title: string
  messages: { role: 'user' | 'assistant'; content: string; at: string; asset_id?: string | null }[]
  created_at: string
}

export interface ApiKey {
  id: string
  name: string
  prefix: string
  created_at: string
  last_used_at: string | null
  revoked: boolean
}

export interface SystemStats {
  cpu_percent: number
  cpu_count: number
  ram_total: number
  ram_used: number
  disk_total: number
  disk_used: number
  data_bytes: number
  gpu: null | { name: string; vram_total: number; vram_used: number; utilization: number | null; temperature: number | null; torch_allocated: number }
  cuda_available: boolean
  loaded_models: string[]
  queue: { queued: number; running: number }
  ollama: { available: boolean; models: string[] }
  ffmpeg: boolean
  version: string
}

export interface LanguageOption { code: string; name: string }

export interface TranscriptSegment {
  start: number
  end: number
  text: string
  speaker?: string | null
  words?: { start: number; end: number; word: string; probability: number }[]
}
