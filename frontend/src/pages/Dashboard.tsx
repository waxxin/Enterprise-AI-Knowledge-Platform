import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Row,
  Skeleton,
  Statistic,
  Table,
  Tag,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import {
  AppstoreOutlined,
  CloudUploadOutlined,
  MessageOutlined,
  RobotOutlined,
} from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useSystemConfig } from '@/lib/useSystemConfig'
import { useHealth } from '@/lib/useHealth'
import { useDashboardSummary, type RecentDocument } from '@/lib/dashboard'

const DOC_STATUS: Record<string, { color: string; text: string }> = {
  completed: { color: 'green', text: '已完成' },
  processing: { color: 'processing', text: '处理中' },
  failed: { color: 'red', text: '失败' },
}

const QUICK_LINKS = [
  { title: '知识库管理', desc: '创建与管理知识资产', path: '/kb', icon: <AppstoreOutlined /> },
  { title: '文档上传', desc: '进入知识库详情页上传', path: '/kb', icon: <CloudUploadOutlined /> },
  { title: '智能问答', desc: '基于知识库的引用式问答', path: '/chat', icon: <MessageOutlined /> },
  { title: 'Agent 管理', desc: '配置智能体与应用', path: '/agents', icon: <RobotOutlined /> },
]

function ServiceItem({ name, state, note }: { name: string; state: 'up' | 'down' | 'unknown' | 'idle'; note?: string }) {
  const label =
    state === 'up' ? '正常' : state === 'idle' ? '未启用' : state === 'down' ? '异常' : '未知'
  const color =
    state === 'up' ? 'green' : state === 'idle' ? 'default' : state === 'down' ? 'red' : 'default'
  return (
    <div className="flex items-center justify-between py-2">
      <div>
        <p className="text-[13px] text-gray-700">{name}</p>
        {note ? <p className="text-[12px] text-gray-400">{note}</p> : null}
      </div>
      <Tag color={color}>{label}</Tag>
    </div>
  )
}

const RECENT_COLUMNS: ColumnsType<RecentDocument> = [
  {
    title: '文档名称',
    dataIndex: 'title',
    render: (v: string, r) => <Link to={`/kb/${r.kb_id}`}>{v}</Link>,
  },
  { title: '所属知识库', dataIndex: 'kb_name', width: 180 },
  {
    title: '处理状态',
    dataIndex: 'status',
    width: 100,
    render: (v: string) => {
      const s = DOC_STATUS[v] ?? { color: 'default', text: v }
      return <Tag color={s.color}>{s.text}</Tag>
    },
  },
  {
    title: '更新时间',
    dataIndex: 'updated_at',
    width: 170,
    render: (v: string | null) => (v ? new Date(v).toLocaleString('zh-CN') : '-'),
  },
]

/**
 * 工作台首页：核心业务统计、快捷入口、最近文档、系统运行状态。
 * 全部数据来自真实接口，按当前用户租户过滤；无数据与接口异常均有独立状态展示。
 */
export default function Dashboard() {
  const { data: config } = useSystemConfig()
  const health = useHealth()
  const summary = useDashboardSummary()

  const redisState = health.data?.components?.redis ?? 'unknown'
  const dispatch = health.data?.task_dispatch
  // inline 任务模式下 Redis 未启用属预期，不视为故障
  const redisIdle = dispatch === 'inline' && redisState !== 'up'

  const stats = [
    { title: '知识库数量', value: summary.data?.kb_count },
    { title: '文档总数', value: summary.data?.document_count },
    { title: 'Chunk 总数', value: summary.data?.chunk_count },
    { title: '问答次数（累计）', value: summary.data?.question_count },
  ]

  const recentColumns = RECENT_COLUMNS

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-gray-900">工作台</h1>
        <p className="mt-1 text-[13px] text-gray-500">
          企业知识管理平台 · 系统概览
          {config ? (
            <>
              {' · '}
              {config.deployment_mode === 'saas' ? 'SaaS 多租户' : '私有化部署'}
            </>
          ) : null}
        </p>
      </div>

      <Row gutter={[16, 16]}>
        {stats.map((s) => (
          <Col xs={12} md={6} key={s.title}>
            <Card size="small">
              {summary.isLoading ? (
                <Skeleton active paragraph={{ rows: 1 }} title={false} />
              ) : (
                <Statistic title={s.title} value={summary.isError ? '-' : (s.value ?? 0)} />
              )}
            </Card>
          </Col>
        ))}
      </Row>

      <Row gutter={[16, 16]}>
        {QUICK_LINKS.map((l) => (
          <Col xs={12} md={6} key={l.title}>
            <Link to={l.path}>
              <Card size="small" hoverable className="h-full">
                <div className="flex items-center gap-3">
                  <span className="text-xl text-blue-500">{l.icon}</span>
                  <div>
                    <p className="text-[14px] font-medium text-gray-800">{l.title}</p>
                    <p className="text-[12px] text-gray-500">{l.desc}</p>
                  </div>
                </div>
              </Card>
            </Link>
          </Col>
        ))}
      </Row>

      <Card
        size="small"
        title="最近文档"
        extra={
          <Link to="/kb" className="text-[13px]">
            查看全部
          </Link>
        }
      >
        {summary.isLoading ? (
          <Skeleton active paragraph={{ rows: 4 }} />
        ) : summary.isError ? (
          <Alert
            type="warning"
            showIcon
            message="最近文档加载失败"
            description={
              <Button size="small" onClick={() => summary.refetch()}>
                重试
              </Button>
            }
          />
        ) : summary.data && summary.data.recent_documents.length > 0 ? (
          <Table
            rowKey="id"
            size="small"
            columns={recentColumns}
            dataSource={summary.data.recent_documents}
            pagination={false}
          />
        ) : (
          <Empty className="py-8" description="暂无文档" />
        )}
      </Card>

      <Card size="small" title="系统运行状态">
        <div className="grid grid-cols-1 gap-x-8 md:grid-cols-2">
          <ServiceItem
            name="FastAPI 后端"
            state={health.data ? (health.data.status === 'ok' ? 'up' : 'down') : health.isError ? 'unknown' : 'unknown'}
          />
          <ServiceItem
            name="SQLite 数据库"
            state={
              health.data
                ? health.data.components.database === 'up'
                  ? 'up'
                  : 'down'
                : 'unknown'
            }
          />
          <ServiceItem
            name="Qdrant 向量数据库"
            note={health.data?.components?.qdrant === 'not_configured' ? '当前为 memory 后端' : undefined}
            state={
              health.data
                ? health.data.components.qdrant === 'not_configured'
                  ? 'idle'
                  : health.data.components.qdrant === 'up'
                    ? 'up'
                    : 'down'
                : 'unknown'
            }
          />
          <ServiceItem
            name="Redis"
            note={
              redisIdle && dispatch === 'inline'
                ? `未部署（当前为 ${dispatch} 任务模式）`
                : undefined
            }
            state={redisIdle ? 'idle' : redisState === 'up' ? 'up' : redisState === 'down' ? 'down' : 'unknown'}
          />
        </div>
      </Card>
    </div>
  )
}
