import { apiBase } from './client'
import type { ConversationSummary } from './types'

export interface ProjectSummary {
  id: number
  name: string
  created_at: string
  updated_at: string
  conversation_ids: number[]
  conversation_count: number
}

export interface ProjectDetail extends ProjectSummary {
  conversations: ConversationSummary[]
}

export interface NewProjectConversation {
  title?: string
  backend?: 'llama.cpp' | 'ollama' | 'lmstudio'
  model_id?: string
  system_prompt?: string
}

async function requestProject<T>(path = '', method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(`${apiBase()}/api/projects${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => null) as { detail?: unknown } | null
    throw new Error(typeof error?.detail === 'string' ? error.detail : `${response.status} ${response.statusText}`)
  }
  return response.json() as Promise<T>
}

export const projectApi = {
  list: () => requestProject<ProjectSummary[]>(),
  get: (id: number) => requestProject<ProjectDetail>(`/${id}`),
  create: (name: string) => requestProject<ProjectDetail>('', 'POST', { name }),
  rename: (id: number, name: string) => requestProject<ProjectDetail>(`/${id}`, 'PUT', { name }),
  assign: (projectId: number, conversationId: number) => requestProject<ProjectDetail>(`/${projectId}/conversations/${conversationId}`, 'PUT'),
  detach: (projectId: number, conversationId: number) => requestProject<ProjectDetail>(`/${projectId}/conversations/${conversationId}`, 'DELETE'),
  newChat: (projectId: number, payload: NewProjectConversation = {}) => requestProject<ConversationSummary>(`/${projectId}/conversations`, 'POST', payload),
  remove: (id: number) => requestProject<{ deleted: boolean; preserved_conversations: boolean }>(`/${id}`, 'DELETE'),
}
