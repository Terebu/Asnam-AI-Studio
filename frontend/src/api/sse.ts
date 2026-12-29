export interface ChatStreamEvent {
  type?: string
  token?: string
  text?: string
  done?: boolean
  error?: string
  conversation_id?: number
  task_id?: number
  status?: string
  message?: string
  metrics?: {
    elapsed_ms?: number
    ttft_ms?: number | null
    tokens_per_second?: number | null
    token_events?: number
    generated_tokens?: number
    characters?: number
  }
  partial_text?: string
  tool?: string
  activity?: string
  permission?: string
  arguments?: Record<string, unknown>
  result?: unknown
  ok?: boolean
  payload?: Record<string, unknown>
}

export function parseSseBuffer(buffer: string): { events: ChatStreamEvent[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, '\n')
  const chunks = normalized.split('\n\n')
  const rest = chunks.pop() ?? ''
  const events: ChatStreamEvent[] = []
  for (const chunk of chunks) {
    const line = chunk
      .split('\n')
      .map((item) => item.trim())
      .find((item) => item.startsWith('data:'))
    if (!line) {
      continue
    }
    events.push(JSON.parse(line.slice(5).trim()) as ChatStreamEvent)
  }
  return { events, rest }
}
