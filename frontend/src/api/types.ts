export type ThemeName = 'dark' | 'light'
export type LanguageCode = 'en' | 'ru'

export interface HealthResponse {
  status: string
  app: string
  version: string
  localhost_only: boolean
}

export interface CpuInfo {
  name: string
  physical_cores: number
  logical_cores: number
  max_frequency_mhz: number | null
  architecture: string
}

export interface MemoryInfo {
  total_bytes: number
  available_bytes: number
  used_bytes: number
  percent: number
}

export interface GpuInfo {
  index: number
  name: string
  vendor: string
  vram_total_bytes: number | null
  vram_used_bytes: number | null
  vram_free_bytes: number | null
  temperature_c: number | null
  utilization_percent: number | null
  driver_version: string | null
  compute_capability: string | null
  cuda_available: boolean
}

export interface DiskInfo {
  path: string
  total_bytes: number
  used_bytes: number
  free_bytes: number
  percent: number
}

export interface HardwareReport {
  os: {
    system: string
    release: string
    version: string
    architecture: string
    hostname: string
  }
  cpu: CpuInfo
  memory: MemoryInfo
  gpus: GpuInfo[]
  disks: DiskInfo[]
  cuda: {
    toolkit_nvcc_found: boolean
    nvidia_smi_found: boolean
    driver_cuda_version: string | null
    gpu_cuda_compatible: boolean
    notes: string
  }
  recommendations: {
    profile: string
    recommended_llm_quantization: string
    recommended_llm_size: string
    recommended_image_profile: string
    training_outlook: string
    ram_note: string
    simultaneous_large_models: boolean
  }
}

export interface LiveHardware {
  cpu_percent: number
  memory: MemoryInfo
  gpus: GpuInfo[]
  process_rss_bytes: number
}

export interface AppSettings {
  theme: ThemeName
  language: LanguageCode
  ui_scale: number
  models_dir: string
  confirm_large_downloads: boolean
  large_download_threshold_gb: number
  auto_unload_models: boolean
  prefer_gpu: boolean
  log_level: string
  minimize_to_tray: boolean
  close_to_tray: boolean
  ui_mode: 'simple' | 'advanced'
  preview_quality: 'off' | 'economy' | 'balanced' | 'high'
  first_launch_complete: boolean
  speak_replies: boolean
}

export type ModuleState =
  | 'planned'
  | 'in_development'
  | 'implemented'
  | 'partially_verified'
  | 'fully_verified'
  | 'user_accepted'
  | 'unavailable'

export interface ModuleStatus {
  id: string
  name: string
  phase: number
  implemented: boolean
  summary: string
  state?: ModuleState
  verification?: string
}

export interface LocalModel {
  id: string
  name: string
  filename: string
  path: string
  size_bytes: number | null
  format: string
  architecture: string
  quantization?: string | null
  context_length?: number | null
  block_count?: number | null
  license?: string | null
  readable: boolean
  error?: string | null
  backend?: string
  shards?: string[]
}

export interface EngineStatus {
  backend: string
  available: boolean
  running: boolean
  server_path: string
  model_path: string | null
  gpu_layers: number
  context_length: number
  base_url: string
  log_path: string | null
}

export interface ModelsResponse {
  models_dir: string
  local: LocalModel[]
  optional: LocalModel[]
  loaded_model_id: string | null
  engine: EngineStatus
}

export interface ConversationSummary {
  id: number
  title: string
  backend: string
  model_id: string
  system_prompt: string
  created_at: string | null
  updated_at: string | null
}

export interface ChatArtifact { id: number; name: string; kind: 'image'; url: string }

export interface ChatMessage {
  id: number
  role: string
  content: string
  artifacts?: ChatArtifact[]
}

export interface ConversationDetail extends ConversationSummary {
  messages: ChatMessage[]
}

export interface ChatStreamRequest {
  message: string
  model_id: string
  backend: 'llama.cpp' | 'ollama' | 'lmstudio'
  conversation_id: number | null
  system_prompt: string
  temperature: number
  top_p: number
  max_tokens: number
  regenerate?: boolean
  tools_enabled?: boolean
  allow_project_changes?: boolean
  auto_research?: boolean
}

export interface ChatMetrics {
  elapsed_ms?: number
  ttft_ms?: number | null
  tokens_per_second?: number | null
  token_events?: number
  generated_tokens?: number
  characters?: number
}

export interface StudioTask {
  id: number
  kind: string
  title: string
  status: string
  progress: number
  conversation_id: number | null
  assistant_message_id: number | null
  ref_id: number | null
  message: string
  error: string
  partial_text: string
  metrics: ChatMetrics
  payload: Record<string, unknown>
  resources: Record<string, unknown>
  supports_pause: boolean
  supports_resume: boolean
  created_at: string | null
  updated_at: string | null
  started_at: string | null
  finished_at: string | null
  active: boolean
  terminal: boolean
  logs?: Array<{ id: number; created_at: string | null; level: string; message: string }>
  agent_task_id?: number
}

export interface TaskCenterPayload {
  tasks: StudioTask[]
  groups: Record<string, StudioTask[]>
  resources: Record<string, unknown>
  gpu_slot: string
}

export interface ChatJobResponse {
  task_id: number
  conversation_id: number
  assistant_message_id: number
  user_message_id: number
  task: StudioTask
}

export type PermissionLevel = 'deny' | 'ask' | 'allow_project'

export interface AgentPermissions {
  roots: string[]
  levels?: Record<string, PermissionLevel>
  read: boolean
  write: boolean
  create: boolean
  delete: boolean
  terminal: boolean
  git: boolean
  git_commit: boolean
  network: boolean
}

export interface ImageModel {
  id: string
  name: string
  filename: string
  path: string
  size_bytes: number
  kind: string
}

export interface ImageStatus {
  comfyui: { available: boolean; running: boolean; base_url: string }
  a1111: { available: boolean; running: boolean; base_url: string }
  scheduler: { active: string; history: string[] }
  models: {
    checkpoint: ImageModel[]
    lora: ImageModel[]
    controlnet: ImageModel[]
    vae: ImageModel[]
  }
  vision_model_available: boolean
  visual_verification: boolean
  notes: string[]
}

export interface AssetRecord {
  id: number
  project: string
  kind: string
  name: string
  path: string
  source_url: string
  sha256: string
  license: string
  attribution: string
}

export interface GenerateResult {
  ok: boolean
  path: string
  backend: string
  inspection: Record<string, unknown>
  visual_verification: boolean
}

export interface AgentLogEntry {
  id: number
  created_at: string | null
  level: string
  kind: string
  message: string
  details: unknown
}

export interface AgentTask {
  id: number
  title: string
  goal: string
  workspace: string
  status: string
  planner: string
  model_id: string
  backend: string
  acceptance: Array<Record<string, unknown>>
  scripted_actions: Array<Record<string, unknown>>
  budget: Record<string, unknown>
  checkpoint: Record<string, unknown>
  strategy: string
  iteration: number
  last_error: string
  created_at: string | null
  updated_at: string | null
  logs?: AgentLogEntry[]
  busy?: boolean
}

export interface GovernorPolicy {
  mode: string
  ram_reserve_mb: number
  ram_critical_mb: number
  vram_reserve_mb: number
  idle_unload_seconds: number
  close_allowlist: string[]
  auto_unload_idle: boolean
}

export interface GovernorStatus {
  policy: GovernorPolicy
  snapshot: {
    cpu_percent: number
    memory_total_bytes: number
    memory_available_bytes: number
    llama_server_rss_bytes: number | null
    gpus: Array<{
      name: string
      vram_free_bytes: number | null
      temperature_c: number | null
    }>
    temperatures: Array<{ name: string; celsius: number; source: string }>
  }
  last_actions: string[]
  idle_seconds: number
  pressure: string
}

export interface DiagnosticsReport {
  generated_at: string
  application: Record<string, unknown>
  paths: Record<string, string>
  bind: Record<string, unknown>
  hardware: HardwareReport
  recent_logs: string[]
  privacy: {
    uploads_user_data: boolean
    telemetry: boolean
    notes: string
  }
}
