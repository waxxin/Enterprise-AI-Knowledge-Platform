import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Empty,
  Input,
  Select,
  Skeleton,
  Space,
  Tag,
  Tooltip,
} from 'antd'
import {
  ApiOutlined,
  DatabaseOutlined,
  FileSearchOutlined,
  HistoryOutlined,
  LoadingOutlined,
  RobotOutlined,
  SendOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
} from '@ant-design/icons'
import { useQueryClient } from '@tanstack/react-query'
import dayjs from 'dayjs'
import { useKbs } from '@/lib/kb'
import {
  streamAgentRun,
  useAgentRuns,
  useAgentTools,
  type AgentRunDetail,
  type AgentStep,
} from '@/lib/agent'
import { api } from '@/lib/api'

const TOOL_ICON: Record<string, JSX.Element> = {
  kb_search: <FileSearchOutlined />,
  db_query: <DatabaseOutlined />,
  api_call: <ApiOutlined />,
}

/** Agent 页：三工具（知识库检索 / 数据库查询 / API 调用），每次调用可见轨迹。 */
export default function AgentPage() {
  const { message } = App.useApp()
  const qc = useQueryClient()
  const { data: tools } = useAgentTools()
  const { data: runs, isLoading: runsLoading } = useAgentRuns()
  const { data: kbs } = useKbs()

  const [question, setQuestion] = useState('')
  const [kbIds, setKbIds] = useState<number[]>([])
  const [running, setRunning] = useState(false)
  const [steps, setSteps] = useState<AgentStep[]>([])
  const [answer, setAnswer] = useState('')
  const [detail, setDetail] = useState<AgentRunDetail | null>(null)
  const [demo, setDemo] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [steps, answer])

  const openRun = async (id: number) => {
    try {
      const resp = await api.get<AgentRunDetail>(`/agent/runs/${id}`)
      setDetail(resp.data)
      setSteps(resp.data.steps)
      setAnswer(resp.data.answer)
      setQuestion(resp.data.question)
      setDemo(resp.data.model === 'demo')
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '加载失败')
    }
  }

  const run = async () => {
    const text = question.trim()
    if (!text || running) return
    setRunning(true)
    setSteps([])
    setAnswer('')
    setDetail(null)

    const controller = new AbortController()
    abortRef.current = controller

    await streamAgentRun(
      text,
      kbIds,
      {
        onStepStart: (payload) => {
          setSteps((prev) => [
            ...prev,
            { name: payload.name, arguments: payload.arguments, status: 'running' },
          ])
        },
        onStepEnd: (payload) => {
          setSteps((prev) => {
            const next = [...prev]
            for (let i = next.length - 1; i >= 0; i -= 1) {
              if (next[i].name === payload.name && next[i].status === 'running') {
                next[i] = {
                  ...next[i],
                  status: payload.status === 'success' ? 'success' : 'failed',
                  duration_ms: payload.duration_ms,
                  result: payload.result,
                  error: payload.error,
                }
                break
              }
            }
            return next
          })
        },
        onToken: (delta) => setAnswer((prev) => prev + delta),
        onDone: (payload) => {
          setRunning(false)
          void qc.invalidateQueries({ queryKey: ['agent', 'runs'] })
          void openRun(payload.run_id)
        },
        onError: (msg) => {
          message.error(msg)
          setRunning(false)
        },
      },
      controller.signal,
    ).catch(() => undefined)
    setRunning(false)
    abortRef.current = null
  }

  return (
    <div className="flex h-[calc(100vh-104px)] gap-4">
      {/* 历史 */}
      <aside className="flex w-[250px] shrink-0 flex-col rounded-card border border-stroke bg-white">
        <div className="flex items-center gap-2 border-b border-stroke px-3 py-2.5 text-[13px] font-medium text-gray-700">
          <HistoryOutlined />
          运行历史
        </div>
        <div className="flex-1 overflow-auto p-2">
          {runsLoading ? (
            <Skeleton active paragraph={{ rows: 4 }} />
          ) : runs && runs.length > 0 ? (
            runs.map((item) => (
              <div
                key={item.id}
                onClick={() => void openRun(item.id)}
                className="mb-1 cursor-pointer rounded-lg px-2.5 py-2 hover:bg-gray-50"
              >
                <div className="truncate text-[13px] text-gray-800">{item.question}</div>
                <div className="mt-1 flex items-center gap-2 text-[11px] text-gray-400">
                  <span>{dayjs(item.created_at).format('MM-DD HH:mm')}</span>
                  <span>· {item.tool_calls} 次工具</span>
                  {item.status !== 'completed' && <Tag color="warning">{item.status}</Tag>}
                </div>
              </div>
            ))
          ) : (
            <div className="px-2 py-8 text-center text-[12px] text-gray-400">暂无运行记录</div>
          )}
        </div>
      </aside>

      {/* 主区 */}
      <section className="flex min-w-0 flex-1 flex-col rounded-card border border-stroke bg-white">
        <header className="flex h-12 shrink-0 items-center justify-between border-b border-stroke px-4">
          <div className="flex items-center gap-2">
            <RobotOutlined className="text-primary" />
            <span className="text-[14px] font-medium text-gray-800">Agent 智能体</span>
            {demo && <Tag color="orange">演示模式</Tag>}
          </div>
          <Space size={4}>
            {(tools?.datasources ?? []).map((ds) => (
              <Tooltip key={ds.id} title={ds.description || ds.name}>
                <Tag icon={ds.type === 'database' ? <DatabaseOutlined /> : <ApiOutlined />}>
                  {ds.name}
                </Tag>
              </Tooltip>
            ))}
            {!tools?.datasources?.length && (
              <span className="text-[12px] text-gray-400">未开放数据源工具</span>
            )}
          </Space>
        </header>

        <div className="flex-1 overflow-auto px-5 py-4">
          <div className="mx-auto max-w-3xl space-y-4">
            {demo && (
              <Alert
                type="warning"
                showIcon
                message="演示模式说明"
                description="当前未配置大模型：Agent 使用确定性规划，仅调用知识库检索工具；数据库/API 工具需接入真实模型后由其自主决策。工具执行本身为真实调用。"
              />
            )}

            {detail && (
              <div className="rounded-lg bg-gray-50 p-3 text-[12px] text-gray-500">
                运行 #{detail.id} · {detail.model} · {detail.tool_calls} 次工具 ·{' '}
                {detail.prompt_tokens + detail.completion_tokens} tokens ·{' '}
                {(detail.latency_ms / 1000).toFixed(1)}s
              </div>
            )}

            {steps.length > 0 && (
              <div className="space-y-2">
                <div className="text-[12px] font-medium text-gray-500">工具轨迹</div>
                {steps.map((step, index) => (
                  <StepCard key={`${step.name}-${index}`} step={step} />
                ))}
              </div>
            )}

            {answer ? (
              <div className="rounded-xl bg-white">
                <div className="mb-1 text-[12px] font-medium text-gray-500">回答</div>
                <div className="whitespace-pre-wrap rounded-xl bg-gray-50 px-3.5 py-3 text-[13.5px] leading-6 text-gray-800">
                  {answer}
                </div>
              </div>
            ) : (
              !running && steps.length === 0 && (
                <Empty
                  className="mt-16"
                  description="输入问题，Agent 会按需调用工具（每次调用均可追溯）"
                >
                  <div className="text-[12px] text-gray-400">
                    可试：一线城市住宿费标准是多少？ / 查询员工表前 5 行
                  </div>
                </Empty>
              )
            )}
            {running && (
              <div className="flex items-center gap-2 text-[12px] text-gray-400">
                <LoadingOutlined />
                正在执行…
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        <div className="shrink-0 border-t border-stroke p-3">
          <div className="mx-auto max-w-3xl space-y-2">
            <Select
              mode="multiple"
              allowClear
              className="w-full"
              placeholder="知识库范围（默认全部可访问知识库）"
              value={kbIds}
              onChange={(v) => setKbIds(v as number[])}
              options={(kbs ?? []).map((kb) => ({ label: kb.name, value: kb.id }))}
              maxTagCount={3}
            />
            <div className="flex items-end gap-2">
              <Input.TextArea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                autoSize={{ minRows: 1, maxRows: 5 }}
                placeholder="描述任务，例如：查一下差旅住宿标准，并列出员工表前 5 行"
                disabled={running}
                onPressEnter={(e) => {
                  if (!e.shiftKey) {
                    e.preventDefault()
                    void run()
                  }
                }}
              />
              <Button
                type="primary"
                icon={<SendOutlined />}
                loading={running}
                disabled={!question.trim()}
                onClick={() => void run()}
              >
                运行
              </Button>
            </div>
          </div>
        </div>
      </section>
    </div>
  )
}

function StepCard({ step }: { step: AgentStep }) {
  const argText = Object.entries(step.arguments ?? {})
    .map(([key, value]) => `${key}=${typeof value === 'string' ? value : JSON.stringify(value)}`)
    .join('  ')

  return (
    <div className="rounded-lg border border-stroke px-3 py-2">
      <div className="flex items-center gap-2">
        <span className="text-gray-500">{TOOL_ICON[step.name] ?? <RobotOutlined />}</span>
        <span className="text-[13px] font-medium text-gray-800">{step.name}</span>
        {step.status === 'running' && <Tag icon={<LoadingOutlined />}>执行中</Tag>}
        {step.status === 'success' && (
          <Tag icon={<CheckCircleOutlined />} color="success">
            成功
          </Tag>
        )}
        {step.status === 'failed' && (
          <Tag icon={<CloseCircleOutlined />} color="error">
            失败
          </Tag>
        )}
        {step.duration_ms !== undefined && (
          <span className="text-[11px] text-gray-400">{step.duration_ms}ms</span>
        )}
      </div>
      {argText && (
        <div className="mt-1 break-all font-mono text-[11.5px] text-gray-500">{argText}</div>
      )}
      {step.result && (
        <div className="mt-1 text-[11.5px] text-gray-500">
          {step.name === 'kb_search' && (
            <>命中 {step.result.count ?? 0} 条：{(step.result.titles ?? []).join('、') || '无'}</>
          )}
          {step.name === 'db_query' && (
            <>
              {step.result.datasource} 返回 {step.result.row_count ?? 0} 行
              {step.result.masked_columns?.length
                ? ` · 已脱敏 ${step.result.masked_columns.join(', ')}`
                : ''}
            </>
          )}
          {step.name === 'api_call' && (
            <>
              {step.result.datasource} HTTP {step.result.status_code}
            </>
          )}
        </div>
      )}
      {step.error && <div className="mt-1 text-[11.5px] text-red-500">{step.error}</div>}
    </div>
  )
}
