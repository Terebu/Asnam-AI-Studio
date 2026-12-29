import type {
  AgentPermissions,
  AgentTask,
  AppSettings,
  AssetRecord,
  GenerateResult,
  ImageStatus,
  ChatJobResponse,
  ChatMessage,
  ChatStreamRequest,
  ConversationDetail,
  ConversationSummary,
  DiagnosticsReport,
  GovernorStatus,
  HardwareReport,
  HealthResponse,
  LiveHardware,
  ModelsResponse,
  ModuleStatus,
  StudioTask,
  TaskCenterPayload,
} from './types'
import { parseSseBuffer, type ChatStreamEvent } from './sse'

const DEFAULT_BASE = 'http://127.0.0.1:8741'

export function apiBase(): string {
  if (import.meta.env.VITE_API_BASE) {
    return import.meta.env.VITE_API_BASE
  }
  if (typeof window !== 'undefined' && window.location.port === '5173') {
    return ''
  }
  return DEFAULT_BASE
}

function readableNetworkError(err: unknown): Error {
  const message = err instanceof Error ? err.message : String(err)
  if (/failed to fetch|networkerror|load failed|fetch/i.test(message)) {
    return new Error('The local backend is not reachable on 127.0.0.1:8741. The desktop app will retry automatically.')
  }
  return err instanceof Error ? err : new Error(message)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let lastError: unknown
  for (let attempt = 0; attempt < 4; attempt += 1) {
    try {
      const response = await fetch(`${apiBase()}${path}`, {
        ...init,
        headers: {
          'Content-Type': 'application/json',
          ...(init?.headers ?? {}),
        },
      })
      if (!response.ok) {
        let detail = `${response.status} ${response.statusText}`
        try {
          const payload = (await response.json()) as { detail?: string | { detail?: string } }
          if (typeof payload.detail === 'string' && payload.detail) {
            detail = payload.detail
          } else if (payload.detail && typeof payload.detail === 'object' && payload.detail.detail) {
            detail = payload.detail.detail
          }
        } catch {
          // Keep the HTTP status text when the body is not JSON.
        }
        throw new Error(detail)
      }
      return (await response.json()) as T
    } catch (err) {
      lastError = err
      const message = err instanceof Error ? err.message : String(err)
      const retryable = (!init?.method || init.method === 'GET') && /failed to fetch|networkerror|load failed|not reachable/i.test(message)
      if (!retryable || attempt === 3) {
        throw readableNetworkError(err)
      }
      await new Promise((resolve) => window.setTimeout(resolve, 400 * (attempt + 1)))
    }
  }
  throw readableNetworkError(lastError)
}

export const api = {
  health: () => request<HealthResponse>('/api/health'),
  hardware: () => request<HardwareReport>('/api/hardware'),
  liveHardware: () => request<LiveHardware>('/api/hardware/live'),
  settings: () => request<AppSettings>('/api/settings'),
  updateSettings: (patch: Partial<AppSettings>) =>
    request<AppSettings>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(patch),
    }),
  modules: () => request<ModuleStatus[]>('/api/modules'),
  diagnostics: () => request<DiagnosticsReport>('/api/diagnostics'),
  logs: () => request<{ path: string; lines: string[] }>('/api/logs'),
  dependencies: () => request<Record<string, unknown>>('/api/dependencies'),
  models: () => request<ModelsResponse>('/api/models'),
  engines: () => request<Record<string, unknown>>('/api/engines'),
  loadModel: (payload: { model_id: string; backend: 'llama.cpp' | 'ollama' | 'lmstudio' }) =>
    request<Record<string, unknown>>('/api/models/load', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  unloadModel: () =>
    request<Record<string, unknown>>('/api/models/unload', {
      method: 'POST',
    }),
  conversations: (query?: string) =>
    request<ConversationSummary[]>(query ? `/api/chat/conversations?q=${encodeURIComponent(query)}` : '/api/chat/conversations'),
  conversation: (id: number) => request<ConversationDetail>(`/api/chat/conversations/${id}`),
  renameConversation: (id: number, title: string) =>
    request<ConversationSummary>(`/api/chat/conversations/${id}`, { method: 'PUT', body: JSON.stringify({ title }) }),
  deleteConversation: (id: number) =>
    request<{ deleted: boolean }>(`/api/chat/conversations/${id}`, { method: 'DELETE' }),
  editMessage: (id: number, content: string) =>
    request<ChatMessage>(`/api/chat/messages/${id}`, { method: 'PUT', body: JSON.stringify({ content }) }),
  chatImage: (payload: { conversation_id: number | null; prompt: string; approved: boolean; model_id: string; checkpoint?: string }) =>
    request<ConversationDetail>('/api/chat/images', { method: 'POST', body: JSON.stringify(payload) }),
  startChatJob: (payload: ChatStreamRequest) =>
    request<ChatJobResponse>('/api/chat/jobs', { method: 'POST', body: JSON.stringify(payload) }),
  activeChatJob: (conversationId: number) =>
    request<{ active: boolean; task: StudioTask | null }>(`/api/chat/conversations/${conversationId}/active-job`),
  tasks: () => request<TaskCenterPayload>('/api/tasks'),
  task: (id: number) => request<StudioTask>(`/api/tasks/${id}`),
  cancelTask: (id: number) => request<StudioTask>(`/api/tasks/${id}/cancel`, { method: 'POST' }),
  pauseTask: (id: number) => request<StudioTask>(`/api/tasks/${id}/pause`, { method: 'POST' }),
  resumeTask: (id: number) => request<StudioTask>(`/api/tasks/${id}/resume`, { method: 'POST' }),
  decideChatPermission: (taskId: number, decision: 'approve' | 'reject') =>
    request<Record<string, unknown>>(`/api/chat/jobs/${taskId}/permission`, {
      method: 'POST',
      body: JSON.stringify({ decision }),
    }),
  agentPermissions: () => request<AgentPermissions>('/api/agent/permissions'),
  updateAgentPermissions: (patch: Partial<AgentPermissions> & { levels?: Record<string, string> }) =>
    request<AgentPermissions>('/api/agent/permissions', {
      method: 'PUT',
      body: JSON.stringify(patch),
    }),
  approvePermission: (permission: string) =>
    request<Record<string, unknown>>(`/api/agent/permissions/approve?permission=${encodeURIComponent(permission)}`, {
      method: 'POST',
    }),
  mediaStatus: () => request<Record<string, unknown>>('/api/media/status'),
  mediaUpload: async (file: File): Promise<{ upload_id:string; filename:string; bytes:number }> => {
    const response=await fetch(`${apiBase()}/api/media/upload?filename=${encodeURIComponent(file.name)}`, {method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file})
    if(!response.ok){const err=await response.json().catch(()=>({detail:response.statusText}));throw new Error(typeof err.detail==='string'?err.detail:`Upload error ${response.status}`)}
    return response.json()
  },
  mediaAnalyze: (upload_id: string) => request<Record<string,unknown>>('/api/media/analyze',{method:'POST',body:JSON.stringify({upload_id})}),
  imageStatus: () => request<ImageStatus>('/api/image/status'),
  generateImage: (payload: Record<string, unknown>) =>
    request<GenerateResult>('/api/image/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  cancelImage: () => request<Record<string, unknown>>('/api/image/cancel', { method: 'POST' }),
  assets: (project?: string) =>
    request<AssetRecord[]>(project ? `/api/assets?project=${encodeURIComponent(project)}` : '/api/assets'),
  researchStatus: () => request<Record<string, unknown>>('/api/research/status'),
  researchSearch: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/research/search', { method: 'POST', body: JSON.stringify(payload) }),
  researchOpen: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/research/open', { method: 'POST', body: JSON.stringify(payload) }),
  researchSave: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/research/notes', { method: 'POST', body: JSON.stringify(payload) }),
  researchClose: () => request<Record<string, unknown>>('/api/research/close', { method: 'POST' }),
  securityStatus: () => request<Record<string, unknown>>('/api/security/status'),
  scanFile: (path: string) =>
    request<Record<string, unknown>>('/api/security/scan', { method: 'POST', body: JSON.stringify({ path }) }),
  storageStatus: () => request<Record<string, unknown>>('/api/storage/status'),
  storageCleanup: () => request<Record<string, unknown>>('/api/storage/cleanup', { method: 'POST' }),
  runAudit: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/audit/run', { method: 'POST', body: JSON.stringify(payload) }),
  plugins: () => request<Record<string, unknown>>('/api/plugins'),
  computerStatus: () => request<Record<string, unknown>>('/api/computer/status'),
  updateComputerPolicy: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/computer/policy', { method: 'PUT', body: JSON.stringify(payload) }),
  computerObserve: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/computer/observe', { method: 'POST', body: JSON.stringify(payload) }),
  computerScreenshot: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/computer/screenshot', { method: 'POST', body: JSON.stringify(payload) }),
  computerStop: () => request<Record<string, unknown>>('/api/computer/stop', { method: 'POST' }),
  computerPause: () => request<Record<string, unknown>>('/api/computer/pause', { method: 'POST' }),
  computerResume: () => request<Record<string, unknown>>('/api/computer/resume', { method: 'POST' }),
  computerLaunch: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/computer/launch', { method: 'POST', body: JSON.stringify(payload) }),
  computerType: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/computer/type', { method: 'POST', body: JSON.stringify(payload) }),
  voiceStatus: () => request<Record<string, unknown>>('/api/voice/status'),
  voiceSynthesize: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/voice/synthesize', { method: 'POST', body: JSON.stringify(payload) }),
  voiceProfiles: () => request<Record<string, unknown>>('/api/voice/profiles'),
  updateVoiceProfiles: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/voice/profiles', { method: 'PUT', body: JSON.stringify(payload) }),
  securityProfile: () => request<Record<string, unknown>>('/api/security/profile'),
  updateSecurityProfile: (profile: string) =>
    request<Record<string, unknown>>('/api/security/profile', { method: 'PUT', body: JSON.stringify({ profile }) }),
  agentTasks: () => request<AgentTask[]>('/api/agent/tasks'),
  agentTask: (id: number) => request<AgentTask>(`/api/agent/tasks/${id}`),
  createAgentTask: (payload: Record<string, unknown>) =>
    request<AgentTask>('/api/agent/tasks', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runAgentTask: (id: number) =>
    request<Record<string, unknown>>(`/api/agent/tasks/${id}/run`, { method: 'POST' }),
  pauseAgentTask: (id: number) =>
    request<Record<string, unknown>>(`/api/agent/tasks/${id}/pause`, { method: 'POST' }),
  resumeAgentTask: (id: number) =>
    request<Record<string, unknown>>(`/api/agent/tasks/${id}/resume`, { method: 'POST' }),
  stopAgentTask: (id: number) =>
    request<Record<string, unknown>>(`/api/agent/tasks/${id}/stop`, { method: 'POST' }),
  governor: () => request<GovernorStatus>('/api/resources/governor'),
  updateGovernor: (patch: Record<string, unknown>) =>
    request<{ policy: GovernorStatus['policy']; status: GovernorStatus }>('/api/resources/governor', {
      method: 'PUT',
      body: JSON.stringify(patch),
    }),
  setupStatus: () => request<Record<string, unknown>>('/api/setup/status'),
  saveSetupPaths: (payload: { data_dir?: string; models_dir?: string }) =>
    request<Record<string, unknown>>('/api/setup/paths', { method: 'PUT', body: JSON.stringify(payload) }),
  previewStatus: () => request<Record<string, unknown>>('/api/preview/status'),
  previewChannel: (channel: string) => request<Record<string, unknown>>(`/api/preview/${channel}`),
  visionStatus: () => request<Record<string, unknown>>('/api/vision/status'),
  computerPreview: () => request<Record<string, unknown>>('/api/computer/preview', { method: 'POST' }),
  computerUia: () => request<Record<string, unknown>>('/api/computer/uia'),
  voiceNarrate: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/voice/narrate', { method: 'POST', body: JSON.stringify(payload) }),
  exportConversation: async (id: number, format: 'markdown' | 'json') => {
    const response = await fetch(`${apiBase()}/api/chat/conversations/${id}/export?format=${format}`)
    if (!response.ok) {
      throw new Error(`${response.status} ${response.statusText}`)
    }
    if (format === 'json') {
      return JSON.stringify(await response.json(), null, 2)
    }
    return response.text()
  },
}

async function readSse(
  response: Response,
  onEvent: (event: ChatStreamEvent) => void,
): Promise<void> {
  if (!response.body) {
    throw new Error('The chat stream did not return a body.')
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) {
      break
    }
    buffer += decoder.decode(value, { stream: true })
    const parsed = parseSseBuffer(buffer)
    buffer = parsed.rest
    for (const event of parsed.events) {
      onEvent(event)
    }
  }
}

export async function followTaskStream(
  taskId: number,
  onEvent: (event: ChatStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${apiBase()}/api/tasks/${taskId}/stream`, { signal })
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}`)
  }
  await readSse(response, onEvent)
}

export async function streamChat(
  payload: ChatStreamRequest,
  onToken: (token: string, conversationId: number | null) => void,
  signal?: AbortSignal,
  onEvent?: (event: ChatStreamEvent) => void,
): Promise<{ conversationId: number | null; text: string; taskId: number | null }> {
  const job = await api.startChatJob(payload)
  let conversationId: number | null = job.conversation_id
  let text = ''
  await followTaskStream(
    job.task_id,
    (event) => {
      onEvent?.(event)
      if (event.conversation_id) {
        conversationId = event.conversation_id
      }
      if (event.error) {
        throw new Error(event.error)
      }
      if (event.type === 'snapshot_text' && event.text) {
        text = event.text
      }
      if (event.token) {
        text += event.token
        onToken(event.token, conversationId)
      }
      if ((event.done || event.type === 'done' || event.status === 'completed') && event.text) {
        text = event.text
      }
      if (event.status === 'failed' || event.type === 'failed') {
        throw new Error(event.error || event.message || 'Generation failed.')
      }
    },
    signal,
  )
  return { conversationId, text, taskId: job.task_id }
}
