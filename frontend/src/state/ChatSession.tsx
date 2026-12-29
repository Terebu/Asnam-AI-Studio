import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { api, followTaskStream } from '../api/client'
import type { ChatStreamEvent } from '../api/sse'
import type { ChatMessage, ChatMetrics, ChatStreamRequest, StudioTask } from '../api/types'

const CONVERSATION_KEY = 'asnam.chat.conversation'

export interface ChatToolEvent {
  type?: string
  tool?: string
  activity?: string
  permission?: string
  message?: string
  ok?: boolean
  result?: unknown
  arguments?: Record<string, unknown>
}

interface ChatSessionValue {
  conversationId: number | null
  messages: ChatMessage[]
  task: StudioTask | null
  metrics: ChatMetrics
  status: string
  statusMessage: string
  streaming: boolean
  error: string | null
  toolEvents: ChatToolEvent[]
  pendingPermission: ChatToolEvent | null
  setError: (value: string | null) => void
  setMessages: (messages: ChatMessage[]) => void
  openConversation: (id: number) => Promise<void>
  startNewChat: () => void
  sendMessage: (payload: ChatStreamRequest) => Promise<void>
  regenerate: (payload: ChatStreamRequest) => Promise<void>
  cancel: () => Promise<void>
  pause: () => Promise<void>
  resume: () => Promise<void>
  decidePermission: (decision: 'approve' | 'reject') => Promise<void>
}

const ChatSessionContext = createContext<ChatSessionValue | null>(null)

function applyAssistantText(messages: ChatMessage[], text: string): ChatMessage[] {
  const next = [...messages]
  for (let index = next.length - 1; index >= 0; index -= 1) {
    if (next[index]?.role === 'assistant') {
      next[index] = { ...next[index], content: text }
      return next
    }
  }
  next.push({ id: Date.now(), role: 'assistant', content: text })
  return next
}

export function ChatSessionProvider({ children }: { children: ReactNode }) {
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [task, setTask] = useState<StudioTask | null>(null)
  const [metrics, setMetrics] = useState<ChatMetrics>({})
  const [status, setStatus] = useState('idle')
  const [statusMessage, setStatusMessage] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [toolEvents, setToolEvents] = useState<ChatToolEvent[]>([])
  const [pendingPermission, setPendingPermission] = useState<ChatToolEvent | null>(null)
  const followAbort = useRef<AbortController | null>(null)
  const collected = useRef('')
  const viewedConversation = useRef<number | null>(null)
  const viewSequence = useRef(0)

  const rememberConversation = (id: number | null) => {
    viewedConversation.current = id
    setConversationId(id)
    if (id) {
      window.sessionStorage.setItem(CONVERSATION_KEY, String(id))
    } else {
      window.sessionStorage.removeItem(CONVERSATION_KEY)
    }
  }

  const viewingJobConversation = (eventConversationId?: number) => {
    if (!eventConversationId) {
      return true
    }
    return viewedConversation.current === eventConversationId
  }

  const handleEvent = useCallback((event: ChatStreamEvent) => {
    const sameConversation = viewingJobConversation(event.conversation_id)
    if (!sameConversation) return
    if (event.type === 'image_artifact' && event.conversation_id) {
      const id = event.conversation_id
      void api.conversation(id).then(c=>{if(viewedConversation.current===id)setMessages(c.messages)}).catch(()=>undefined)
    }
    if (event.metrics) {
      setMetrics(event.metrics)
    }
    if (event.status) {
      setStatus(event.status)
    }
    if (event.message) {
      setStatusMessage(event.message)
    }
    if (event.type === 'tool_activity' || event.type === 'tool_result' || event.type === 'permission_request') {
      setToolEvents((current) => [...current, event])
    }
    if (event.type === 'permission_request') {
      setPendingPermission(event)
    }
    if (event.type === 'tool_result' || event.status === 'using_tools' || event.status === 'generating') {
      setPendingPermission(null)
    }
    if (event.payload && Array.isArray(event.payload.tool_events)) {
      setToolEvents(event.payload.tool_events as ChatToolEvent[])
    }
    if (event.task_id || event.status) {
      setTask((current) =>
        current
          ? {
              ...current,
              status: event.status ?? current.status,
              message: event.message ?? current.message,
              partial_text: event.text ?? event.partial_text ?? current.partial_text,
              metrics: event.metrics ?? current.metrics,
            }
          : current,
      )
    }
    if (event.type === 'snapshot_text' && event.text) {
      collected.current = event.text
      if (sameConversation) {
        setMessages((current) => applyAssistantText(current, event.text ?? ''))
      }
    }
    if (event.token) {
      collected.current += event.token
      const text = collected.current
      if (sameConversation) {
        setMessages((current) => applyAssistantText(current, text))
        setStreaming(true)
      }
    }
    if (event.text && (event.type === 'done' || event.done || event.status === 'completed')) {
      collected.current = event.text
      if (sameConversation) {
        setMessages((current) => applyAssistantText(current, event.text ?? ''))
      }
    }
    if ((event.error || event.status === 'failed' || event.type === 'failed') && sameConversation) {
      setError(event.error || event.message || 'Generation failed.')
    }
    if (
      event.status === 'completed' ||
      event.status === 'cancelled' ||
      event.status === 'failed' ||
      event.status === 'paused' ||
      event.type === 'done' ||
      event.type === 'cancelled' ||
      event.type === 'failed' ||
      event.type === 'paused'
    ) {
      setStreaming(false)
      setPendingPermission(null)
    }
  }, [])

  const follow = useCallback(
    async (taskId: number) => {
      followAbort.current?.abort()
      const controller = new AbortController()
      followAbort.current = controller
      setStreaming(true)
      try {
        await followTaskStream(taskId, handleEvent, controller.signal)
      } catch (err) {
        if (!(err instanceof DOMException && err.name === 'AbortError')) {
          setError(err instanceof Error ? err.message : 'The generation stream was interrupted.')
          try {
            const latest = await api.task(taskId)
            setTask(latest)
            setStatus(latest.status)
            setStatusMessage(latest.message)
            setMetrics(latest.metrics || {})
            if (latest.partial_text) {
              collected.current = latest.partial_text
              if (viewedConversation.current === latest.conversation_id) {
                setMessages((current) => applyAssistantText(current, latest.partial_text))
              }
            }
            if (latest.active && viewedConversation.current === latest.conversation_id) {
              window.setTimeout(() => {
                if(followAbort.current===controller) void follow(taskId)
              }, 800)
              return
            }
          } catch {
            window.setTimeout(() => {
              if(followAbort.current===controller) void follow(taskId)
            }, 1200)
            return
          }
        }
      } finally {
        if (followAbort.current === controller) {
          const latest = await api.task(taskId).catch(() => null)
          if (latest) {
            setTask(latest)
            setStatus(latest.status)
            setStatusMessage(latest.message)
            setMetrics(latest.metrics || {})
            const viewingJob = !latest.conversation_id || viewedConversation.current === latest.conversation_id
            setStreaming(Boolean(viewingJob && latest.active && latest.status !== 'paused'))
            const payloadEvents = latest.payload?.tool_events
            if (Array.isArray(payloadEvents)) {
              setToolEvents(payloadEvents as ChatToolEvent[])
            }
            if (latest.status === 'waiting_approval') {
              const pending = Array.isArray(payloadEvents)
                ? ([...(payloadEvents as ChatToolEvent[])].reverse().find((item) => item.type === 'permission_request') ?? null)
                : null
              setPendingPermission(pending)
              setStreaming(true)
            }
            if (latest.conversation_id && viewedConversation.current === latest.conversation_id) {
              const conversation = await api.conversation(latest.conversation_id).catch(() => null)
              if (conversation) {
                setMessages(conversation.messages)
              }
            }
          } else {
            setStreaming(false)
          }
        }
      }
    },
    [handleEvent],
  )

  const openConversation = useCallback(
    async (id: number) => {
      const seq = ++viewSequence.current
      followAbort.current?.abort(); followAbort.current=null
      setTask(null);setStreaming(false);setStatus('idle');setStatusMessage('');setToolEvents([]);setPendingPermission(null)
      const payload = await api.conversation(id)
      if(seq !== viewSequence.current)return
      rememberConversation(payload.id)
      setMessages(payload.messages)
      setError(null)
      const active = await api.activeChatJob(id)
      if(seq !== viewSequence.current)return
      if (active.active && active.task) {
        setTask(active.task)
        setStatus(active.task.status)
        setStatusMessage(active.task.message)
        setMetrics(active.task.metrics || {})
        collected.current = active.task.partial_text || ''
        if (active.task.partial_text) {
          setMessages(applyAssistantText(payload.messages, active.task.partial_text))
        }
        void follow(active.task.id)
      } else {
        setStreaming(false)
        if (!followAbort.current) {
          setTask(null)
          setStatus('idle')
          setStatusMessage('')
          setToolEvents([])
          setPendingPermission(null)
        }
      }
    },
    [follow],
  )

  const startNewChat = useCallback(() => {
    ++viewSequence.current;followAbort.current?.abort();followAbort.current=null
    rememberConversation(null)
    setMessages([])
    setError(null)
    setTask(null)
    setStreaming(false)
    setStatus('idle')
    setStatusMessage('')
    setMetrics({})
    setToolEvents([])
    setPendingPermission(null)
  }, [])

  const sendMessage = useCallback(
    async (payload: ChatStreamRequest) => {
      setError(null)
      collected.current = ''
      setStreaming(true)
      setStatus('queued')
      setStatusMessage('Queued for local generation.')
      setMetrics({})
      setToolEvents([])
      setPendingPermission(null)
      const userMessage: ChatMessage = { id: Date.now(), role: 'user', content: payload.message }
      const assistantMessage: ChatMessage = { id: Date.now() + 1, role: 'assistant', content: '' }
      setMessages((current) => [...current, userMessage, assistantMessage])
      const seq = viewSequence.current
      let job
      try {job = await api.startChatJob(payload)} catch(err) {setStreaming(false);setStatus('failed');setMessages(current=>current.filter(m=>m.id!==userMessage.id && m.id!==assistantMessage.id));throw err}
      if(seq!==viewSequence.current)return
      rememberConversation(job.conversation_id)
      setTask(job.task)
      const conversation = await api.conversation(job.conversation_id)
      setMessages(conversation.messages)
      await follow(job.task_id)
    },
    [follow],
  )

  const regenerate = useCallback(
    async (payload: ChatStreamRequest) => {
      if (!payload.conversation_id) {
        return
      }
      setError(null)
      collected.current = ''
      setStreaming(true)
      setStatus('queued')
      setStatusMessage('Queued for local generation.')
      let job
      try {job = await api.startChatJob({ ...payload, regenerate: true, message: payload.message || 'Regenerate' })} catch(err) {setStreaming(false);setStatus('failed');setError(String(err));return}
      rememberConversation(job.conversation_id)
      setTask(job.task)
      const conversation = await api.conversation(job.conversation_id)
      setMessages(conversation.messages)
      await follow(job.task_id)
    },
    [follow],
  )

  const cancel = useCallback(async () => {
    if (!task) {
      return
    }
    const next = await api.cancelTask(task.agent_task_id ? task.id : task.id)
    setTask(next)
    setStatus(next.status)
    setStatusMessage(next.message)
  }, [task])

  const pause = useCallback(async () => {
    if (!task) {
      return
    }
    const next = await api.pauseTask(task.id)
    setTask(next)
    setStatus(next.status)
    setStatusMessage(next.message)
  }, [task])

  const decidePermission = useCallback(
    async (decision: 'approve' | 'reject') => {
      if (!task) {
        return
      }
      await api.decideChatPermission(task.id, decision)
      setPendingPermission(null)
    },
    [task],
  )

  const resume = useCallback(async () => {
    if (!task) {
      return
    }
    try {
      const next = await api.resumeTask(task.id)
      setTask(next)
      setStatus(next.status)
      setStatusMessage(next.message)
      collected.current = next.partial_text || collected.current
      void follow(next.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Resume failed.')
    }
  }, [follow, task])

  const value = useMemo<ChatSessionValue>(
    () => ({
      conversationId,
      messages,
      task,
      metrics,
      status,
      statusMessage,
      streaming,
      error,
      toolEvents,
      pendingPermission,
      setError,
      setMessages,
      openConversation,
      startNewChat,
      sendMessage,
      regenerate,
      cancel,
      pause,
      resume,
      decidePermission,
    }),
    [
      conversationId,
      messages,
      task,
      metrics,
      status,
      statusMessage,
      streaming,
      error,
      toolEvents,
      pendingPermission,
      openConversation,
      startNewChat,
      sendMessage,
      regenerate,
      cancel,
      pause,
      resume,
      decidePermission,
    ],
  )

  return <ChatSessionContext.Provider value={value}>{children}</ChatSessionContext.Provider>
}

export function useChatSession(): ChatSessionValue {
  const value = useContext(ChatSessionContext)
  if (!value) {
    throw new Error('useChatSession must be used within ChatSessionProvider')
  }
  return value
}

export function restoreConversationId(): number | null {
  const raw = window.sessionStorage.getItem(CONVERSATION_KEY)
  if (!raw) {
    return null
  }
  const parsed = Number(raw)
  return Number.isFinite(parsed) ? parsed : null
}
