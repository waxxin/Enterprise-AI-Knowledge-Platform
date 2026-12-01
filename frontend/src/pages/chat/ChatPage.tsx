import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Checkbox,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Popover,
  Skeleton,
  Tag,
  Tooltip,
} from 'antd'
import {
  DeleteOutlined,
  LikeOutlined,
  DislikeOutlined,
  MessageOutlined,
  PlusOutlined,
  SendOutlined,
  StopOutlined,
  FileTextOutlined,
  RobotOutlined,
  UserOutlined,
} from '@ant-design/icons'
import dayjs from 'dayjs'
import { useKbs } from '@/lib/kb'
import {
  streamAsk,
  useConversation,
  useConversations,
  useCreateConversation,
  useDeleteConversation,
  useFeedback,
  type ChatMessage,
  type Citation,
} from '@/lib/chat'

/** 智能问答页：会话列表 + 流式对话 + 引用来源 + 反馈。 */
export default function ChatPage() {
  const { message } = App.useApp()
  const { data: conversations, isLoading: convLoading } = useConversations()
  const deleteConv = useDeleteConversation()
  const feedback = useFeedback(null)
  const createConv = useCreateConversation()
  const { data: kbs } = useKbs()

  const [activeId, setActiveId] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [demoMode, setDemoMode] = useState(false)
  const [newOpen, setNewOpen] = useState(false)
  const [selectedKbs, setSelectedKbs] = useState<number[]>([])
  const abortRef = useRef<AbortController | null>(null)
  const stoppedRef = useRef(false)
  const bottomRef = useRef<HTMLDivElement>(null)

  const { data: detail, isLoading: detailLoading } = useConversation(activeId)

  // 切换会话时载入历史
  useEffect(() => {
    if (detail) {
      setMessages(detail.messages)
      setActiveId(detail.id)
    }
  }, [detail])

  useEffect(() => {
    if (!activeId && conversations?.length) {
      setActiveId(conversations[0].id)
    }
  }, [conversations, activeId])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streaming])

  const activeKbNames = useMemo(() => {
    if (detail?.kbs) return detail.kbs.map((k) => k.name)
    return []
  }, [detail])

  const patchLast = (fn: (m: ChatMessage) => ChatMessage) => {
    setMessages((prev) => {
      if (!prev.length) return prev
      const next = [...prev]
      const last = next[next.length - 1]
      if (last.role !== 'assistant') return prev
      next[next.length - 1] = fn(last)
      return next
    })
  }

  const send = async () => {
    const text = input.trim()
    if (!text || streaming || !activeId) return
    setInput('')
    stoppedRef.current = false
    setStreaming(true)
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: 'user', content: text, citations: [], status: 'completed', rating: '' },
      { id: `a-${Date.now()}`, role: 'assistant', content: '', citations: [], status: 'streaming', rating: '' },
    ])

    const controller = new AbortController()
    abortRef.current = controller

    await streamAsk(
      activeId,
      text,
      {
        onSources: (payload) => {
          setDemoMode(payload.demo_mode)
          patchLast((m) => ({ ...m, citations: payload.citations }))
        },
        onToken: (delta) => patchLast((m) => ({ ...m, content: m.content + delta })),
        onDone: (payload) => {
          patchLast((m) => ({
            ...m,
            id: payload.message_id,
            status: 'completed',
            latency_ms: payload.latency_ms,
          }))
        },
        onError: (msg) => {
          message.error(msg)
          patchLast((m) => ({ ...m, status: 'failed' }))
        },
      },
      controller.signal,
    ).catch(() => undefined)

    if (stoppedRef.current) {
      patchLast((m) => ({ ...m, status: 'stopped' }))
    }
    setStreaming(false)
    abortRef.current = null
  }

  const stop = () => {
    stoppedRef.current = true
    abortRef.current?.abort()
  }

  const startNew = async () => {
    if (!selectedKbs.length) {
      message.warning('请至少选择一个知识库')
      return
    }
    try {
      const conv = await createConv.mutateAsync({ kb_ids: selectedKbs })
      setNewOpen(false)
      setSelectedKbs([])
      setMessages([])
      setActiveId(conv.id)
    } catch (err: any) {
      message.error(err?.message ?? '创建会话失败')
    }
  }

  return (
    <div className="flex h-[calc(100vh-104px)] gap-4">
      {/* 会话列表 */}
      <aside className="flex w-[248px] shrink-0 flex-col rounded-card border border-stroke bg-white">
        <div className="flex items-center justify-between border-b border-stroke px-3 py-2.5">
          <span className="text-[13px] font-medium text-gray-700">对话</span>
          <Button size="small" type="text" icon={<PlusOutlined />} onClick={() => setNewOpen(true)}>
            新建
          </Button>
        </div>
        <div className="flex-1 overflow-auto p-2">
          {convLoading ? (
            <Skeleton active paragraph={{ rows: 4 }} />
          ) : conversations && conversations.length > 0 ? (
            conversations.map((c) => (
              <div
                key={c.id}
                onClick={() => setActiveId(c.id)}
                className={`group mb-1 flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] ${
                  activeId === c.id ? 'bg-primary/10 text-primary' : 'text-gray-700 hover:bg-gray-50'
                }`}
              >
                <MessageOutlined className="shrink-0" />
                <div className="min-w-0 flex-1">
                  <div className="truncate">{c.title}</div>
                  <div className="text-[11px] text-gray-400">{c.message_count} 条消息</div>
                </div>
                <Popconfirm
                  title="删除该对话？"
                  onConfirm={async (e) => {
                    e?.stopPropagation()
                    await deleteConv.mutateAsync(c.id)
                    if (activeId === c.id) {
                      setActiveId(null)
                      setMessages([])
                    }
                  }}
                  onCancel={(e) => e?.stopPropagation()}
                >
                  <Button
                    size="small"
                    type="text"
                    className="opacity-0 group-hover:opacity-100"
                    icon={<DeleteOutlined />}
                    onClick={(e) => e.stopPropagation()}
                  />
                </Popconfirm>
              </div>
            ))
          ) : (
            <div className="px-2 py-8 text-center text-[12px] text-gray-400">暂无对话</div>
          )}
        </div>
      </aside>

      {/* 对话主区 */}
      <section className="flex min-w-0 flex-1 flex-col rounded-card border border-stroke bg-white">
        <header className="flex h-12 shrink-0 items-center justify-between border-b border-stroke px-4">
          <div className="flex items-center gap-2">
            <RobotOutlined className="text-primary" />
            <span className="text-[14px] font-medium text-gray-800">智能问答</span>
            {detail && detail.messages.length > 0 && (
              <span className="text-[12px] text-gray-400">
                {`最近更新 ${dayjs(detail.messages[detail.messages.length - 1].created_at).format('MM-DD HH:mm')}`}
              </span>
            )}
          </div>
          <div className="flex flex-wrap gap-1">
            {activeKbNames.map((n) => (
              <Tag key={n} className="m-0">
                {n}
              </Tag>
            ))}
          </div>
        </header>

        <div className="flex-1 overflow-auto px-5 py-4">
          {detailLoading ? (
            <Skeleton active paragraph={{ rows: 6 }} />
          ) : !activeId ? (
            <Empty className="mt-24" description="选择或新建一个对话开始提问">
              <Button type="primary" onClick={() => setNewOpen(true)}>
                新建对话
              </Button>
            </Empty>
          ) : messages.length === 0 ? (
            <div className="mx-auto mt-20 max-w-md text-center">
              <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-primary/10">
                <RobotOutlined className="text-xl text-primary" />
              </div>
              <p className="text-[15px] font-medium text-gray-800">基于企业知识库回答</p>
              <p className="mt-2 text-[13px] text-gray-500">
                回答将严格引用已上传文档，并标注来源。若知识库中没有相关内容，会明确告知。
              </p>
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-4">
              {demoMode && (
                <Alert
                  type="warning"
                  showIcon
                  message="演示模式"
                  description="当前未配置大模型，回答由检索片段拼接生成，仅用于验证链路。"
                />
              )}
              {messages.map((m) => (
                <MessageBubble
                  key={`${m.id}-${m.role}`}
                  message={m}
                  onFeedback={async (rating) => {
                    if (typeof m.id === 'number') {
                      await feedback.mutateAsync({ messageId: m.id, rating })
                      message.success('感谢反馈')
                    }
                  }}
                />
              ))}
              {streaming && (
                <div className="flex items-center gap-2 text-[12px] text-gray-400">
                  <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-primary" />
                  正在生成…
                </div>
              )}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        <div className="shrink-0 border-t border-stroke p-3">
          <div className="mx-auto flex max-w-3xl items-end gap-2">
            <Input.TextArea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={activeId ? '输入问题，Enter 发送，Shift + Enter 换行' : '请先新建对话'}
              autoSize={{ minRows: 1, maxRows: 5 }}
              disabled={!activeId || streaming}
              onPressEnter={(e) => {
                if (!e.shiftKey) {
                  e.preventDefault()
                  void send()
                }
              }}
            />
            {streaming ? (
              <Button danger icon={<StopOutlined />} onClick={stop}>
                停止
              </Button>
            ) : (
              <Button
                type="primary"
                icon={<SendOutlined />}
                disabled={!activeId || !input.trim()}
                onClick={() => void send()}
              >
                发送
              </Button>
            )}
          </div>
        </div>
      </section>

      {/* 新建对话 */}
      <Modal
        title="新建对话"
        open={newOpen}
        onCancel={() => setNewOpen(false)}
        onOk={startNew}
        confirmLoading={createConv.isPending}
        okText="开始对话"
      >
        <p className="mb-3 text-[13px] text-gray-500">
          选择本次问答可检索的知识库（仅可选择您有权限访问的知识库）
        </p>
        <Checkbox.Group
          value={selectedKbs}
          onChange={(v) => setSelectedKbs(v as number[])}
          className="flex flex-col gap-2"
        >
          {(kbs ?? []).map((kb) => (
            <Checkbox key={kb.id} value={kb.id}>
              <span className="text-[13px]">{kb.name}</span>
              <span className="ml-2 text-[12px] text-gray-400">{kb.document_count} 个文档</span>
            </Checkbox>
          ))}
        </Checkbox.Group>
        {kbs?.length === 0 && <Empty description="还没有可用的知识库" />}
      </Modal>
    </div>
  )
}

function MessageBubble({
  message,
  onFeedback,
}: {
  message: ChatMessage
  onFeedback: (rating: 'like' | 'dislike') => Promise<void>
}) {
  const isUser = message.role === 'user'
  return (
    <div className={`flex gap-3 ${isUser ? 'flex-row-reverse' : ''}`}>
      <div
        className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[12px] ${
          isUser ? 'bg-primary text-white' : 'bg-gray-100 text-gray-600'
        }`}
      >
        {isUser ? <UserOutlined /> : <RobotOutlined />}
      </div>
      <div className={`min-w-0 max-w-[85%] ${isUser ? 'text-right' : ''}`}>
        <div
          className={`inline-block whitespace-pre-wrap break-words rounded-xl px-3.5 py-2.5 text-left text-[13.5px] leading-6 ${
            isUser ? 'bg-primary text-white' : 'bg-gray-50 text-gray-800'
          }`}
        >
          {message.content || (message.status === 'streaming' ? '…' : '')}
        </div>

        {!isUser && message.citations.length > 0 && (
          <Citations citations={message.citations} />
        )}

        {!isUser && message.content && (
          <div className="mt-1.5 flex items-center gap-2 text-[11px] text-gray-400">
            {message.status === 'stopped' && <Tag color="default">已停止</Tag>}
            {message.status === 'failed' && <Tag color="error">生成失败</Tag>}
            {message.latency_ms ? <span>{(message.latency_ms / 1000).toFixed(1)}s</span> : null}
            <Tooltip title="回答有帮助">
              <Button
                type="text"
                size="small"
                className={message.rating === 'like' ? 'text-primary' : 'text-gray-400'}
                icon={<LikeOutlined />}
                onClick={() => void onFeedback('like')}
              />
            </Tooltip>
            <Tooltip title="回答不准确">
              <Button
                type="text"
                size="small"
                className={message.rating === 'dislike' ? 'text-red-500' : 'text-gray-400'}
                icon={<DislikeOutlined />}
                onClick={() => void onFeedback('dislike')}
              />
            </Tooltip>
          </div>
        )}
      </div>
    </div>
  )
}

function Citations({ citations }: { citations: Citation[] }) {
  return (
    <div className="mt-2 space-y-1.5 text-left">
      <div className="text-[11px] font-medium text-gray-400">引用来源</div>
      <div className="flex flex-wrap gap-1.5">
        {citations.map((c) => (
          <Popover
            key={`${c.index}-${c.chunk_id}`}
            title={
              <div className="text-[12px]">
                {c.title}
                <span className="ml-2 text-gray-400">{c.kb_name}</span>
              </div>
            }
            content={
              <div className="max-w-xs text-[12px] leading-5 text-gray-600">
                <p className="mb-2 whitespace-pre-wrap">{c.snippet}…</p>
                <span className="text-[11px] text-gray-400">
                  {c.filename} · 相关度 {c.score.toFixed(3)}
                </span>
              </div>
            }
          >
            <span className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-stroke bg-white px-2 py-1 text-[11px] text-gray-600 hover:border-primary hover:text-primary">
              <FileTextOutlined />
              [{c.index}] {c.title}
            </span>
          </Popover>
        ))}
      </div>
    </div>
  )
}
