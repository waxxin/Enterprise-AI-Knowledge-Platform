import { useMemo, useState } from 'react'
import { Alert, Button, Card, Result, Segmented, Skeleton, Statistic, Table, Tag } from 'antd'
import {
  BarChartOutlined,
  LikeOutlined,
  MessageOutlined,
  ThunderboltOutlined,
  TeamOutlined,
} from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import { useKbHeat, useOverview, useQaTrend, useTokenTrend, type KbHeat } from '@/lib/analytics'

/** 运营分析：问答量/活跃用户/满意度/Token、趋势、知识库热度。 */
export default function AnalyticsPage() {
  const [days, setDays] = useState(30)
  const { data: overview, isLoading, isError, error, refetch } = useOverview(days)
  const { data: trend } = useQaTrend(days)
  const { data: heat } = useKbHeat(days)
  const { data: tokens } = useTokenTrend(days)

  const columns: ColumnsType<KbHeat> = [
    { title: '知识库', dataIndex: 'name', render: (v: string, r) => (
      <div>
        <div className="text-gray-900">{v}</div>
        <div className="text-[12px] text-gray-400">{r.category || '未分类'}</div>
      </div>
    ) },
    { title: '文档', dataIndex: 'documents', width: 90 },
    { title: '分块', dataIndex: 'chunks', width: 90 },
    {
      title: '被引用次数',
      dataIndex: 'citations',
      width: 120,
      sorter: (a, b) => a.citations - b.citations,
      render: (v: number) => (v > 0 ? <Tag color="blue">{v}</Tag> : <span className="text-gray-400">0</span>),
    },
  ]

  if (isLoading) return <Skeleton active paragraph={{ rows: 8 }} />
  if (isError) {
    const status = (error as any)?.response?.status
    if (status === 403) {
      return (
        <Result
          status="403"
          title="无访问权限"
          subTitle="运营分析需要「查看运营分析」权限，请联系企业管理员。"
        />
      )
    }
    return (
      <Alert
        type="error"
        showIcon
        message="加载失败"
        action={<Button onClick={() => refetch()}>重试</Button>}
      />
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">运营分析</h1>
          <p className="mt-1 text-[13px] text-gray-500">
            统计口径：企业内问答与 Agent 运行（按服务器 UTC 时间），Token 为估算值
          </p>
        </div>
        <Segmented
          value={days}
          onChange={(v) => setDays(Number(v))}
          options={[
            { label: '近 7 天', value: 7 },
            { label: '近 30 天', value: 30 },
            { label: '近 90 天', value: 90 },
          ]}
        />
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card size="small">
          <Statistic
            title="问答量"
            value={overview?.questions ?? 0}
            prefix={<MessageOutlined className="text-primary" />}
            suffix={<span className="text-[12px] text-gray-400">次</span>}
          />
        </Card>
        <Card size="small">
          <Statistic
            title="活跃用户"
            value={overview?.active_users ?? 0}
            prefix={<TeamOutlined className="text-primary" />}
            suffix={<span className="text-[12px] text-gray-400">人</span>}
          />
        </Card>
        <Card size="small">
          <Statistic
            title="满意度"
            value={overview?.satisfaction.rate ?? 0}
            suffix="%"
            prefix={<LikeOutlined className="text-primary" />}
          />
          <div className="mt-1 text-[11px] text-gray-400">
            赞 {overview?.satisfaction.like ?? 0} · 踩 {overview?.satisfaction.dislike ?? 0}
          </div>
        </Card>
        <Card size="small">
          <Statistic
            title="Token 消耗"
            value={overview?.tokens.total ?? 0}
            prefix={<ThunderboltOutlined className="text-primary" />}
          />
          <div className="mt-1 text-[11px] text-gray-400">
            输入 {overview?.tokens.prompt ?? 0} · 输出 {overview?.tokens.completion ?? 0}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card
          size="small"
          title={
            <span className="text-[13px]">
              <BarChartOutlined className="mr-1 text-primary" />
              问答趋势
            </span>
          }
          extra={
            <span className="text-[12px] text-gray-400">
              Agent 运行 {overview?.agent.runs ?? 0} · 工具调用 {overview?.agent.tool_calls ?? 0}
            </span>
          }
        >
          <MiniBars
            data={(trend ?? []).map((p) => ({ label: p.date.slice(5), value: p.questions }))}
            emptyText="暂无问答"
          />
        </Card>
        <Card size="small" title={<span className="text-[13px]">Token 消耗趋势</span>}>
          <MiniBars
            data={(tokens ?? []).map((p) => ({
              label: p.date.slice(5),
              value: p.prompt + p.completion,
            }))}
            emptyText="暂无 Token 记录"
            color="#7c9cff"
          />
        </Card>
      </div>

      <Card size="small" title="知识库热度" styles={{ body: { padding: 0 } }}>
        <Table
          rowKey="kb_id"
          size="small"
          columns={columns}
          dataSource={heat ?? []}
          pagination={{ pageSize: 10, hideOnSinglePage: true }}
          locale={{ emptyText: '暂无知识库' }}
        />
      </Card>

      <div className="text-[12px] text-gray-400">
        平均响应耗时 {overview?.avg_latency_ms ?? 0}ms · 会话数 {overview?.conversations ?? 0}
      </div>
    </div>
  )
}

function MiniBars({
  data,
  emptyText,
  color = '#2f54eb',
}: {
  data: { label: string; value: number }[]
  emptyText: string
  color?: string
}) {
  const max = useMemo(() => Math.max(...data.map((d) => d.value), 1), [data])
  if (!data.length || data.every((d) => d.value === 0)) {
    return <div className="py-10 text-center text-[12px] text-gray-400">{emptyText}</div>
  }
  return (
    <div className="flex h-[140px] items-end gap-1">
      {data.map((item) => (
        <div key={item.label} className="flex flex-1 flex-col items-center gap-1">
          <div className="flex h-[100px] w-full items-end">
            <div
              className="w-full rounded-t"
              style={{
                height: `${Math.max((item.value / max) * 100, item.value > 0 ? 4 : 0)}%`,
                background: color,
                opacity: 0.85,
              }}
              title={`${item.label}: ${item.value}`}
            />
          </div>
          <span className="scale-90 text-[10px] text-gray-400">{item.label}</span>
        </div>
      ))}
    </div>
  )
}
