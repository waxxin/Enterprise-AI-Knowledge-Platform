import { useState } from 'react'
import { Alert, Button, Card, Input, Result, Select, Space, Table, Tag, Tooltip } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import { useAuditLogs, type AuditLogItem } from '@/lib/analytics'

const ACTION_OPTIONS = [
  { label: '数据源查询', value: 'datasource.query' },
  { label: '数据源调用', value: 'datasource.call' },
  { label: '数据源测试', value: 'datasource.test' },
  { label: 'Agent 运行', value: 'agent.run' },
  { label: '知识库删除', value: 'kb.delete' },
  { label: '文档删除', value: 'doc.delete' },
]

/** 审计日志：仅 system:manage 可见；只读，不含凭证。 */
export default function AuditPage() {
  const [action, setAction] = useState<string | undefined>()
  const [status, setStatus] = useState<string | undefined>()
  const [page, setPage] = useState(1)
  const pageSize = 20

  const { data, isLoading, isError, error, refetch } = useAuditLogs({
    action,
    status,
    page,
    page_size: pageSize,
  })

  const columns: ColumnsType<AuditLogItem> = [
    {
      title: '时间',
      dataIndex: 'created_at',
      width: 165,
      render: (v: string) => dayjs(v).format('YYYY-MM-DD HH:mm:ss'),
    },
    {
      title: '操作人',
      dataIndex: 'user_name',
      width: 140,
      render: (v: string, r) => v || (r.user_id ? `#${r.user_id}` : '系统'),
    },
    {
      title: '动作',
      dataIndex: 'action',
      width: 150,
      render: (v: string) => <Tag>{v}</Tag>,
    },
    {
      title: '资源',
      width: 160,
      render: (_, r) => (r.resource_type ? `${r.resource_type}#${r.resource_id}` : '-'),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (v: string) => (v === 'success' ? <Tag color="success">成功</Tag> : <Tag color="error">失败</Tag>),
    },
    { title: 'IP', dataIndex: 'ip', width: 130, render: (v: string) => v || '-' },
    {
      title: '明细',
      dataIndex: 'detail',
      ellipsis: true,
      render: (v: string) => (
        <Tooltip title={<span className="break-all">{v || '-'}</span>}>
          <span className="text-[12px] text-gray-500">{v || '-'}</span>
        </Tooltip>
      ),
    },
  ]

  if (isError) {
    const code = (error as any)?.response?.status
    if (code === 403) {
      return (
        <Result
          status="403"
          title="无访问权限"
          subTitle="审计日志需要「系统管理」权限，请联系企业管理员。"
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
      <div>
        <h1 className="text-xl font-semibold text-gray-900">审计日志</h1>
        <p className="mt-1 text-[13px] text-gray-500">
          记录知识源查询/调用、Agent 运行、知识库与文档删除等敏感操作；只读，不包含凭证
        </p>
      </div>

      <Card size="small">
        <Space wrap className="mb-3">
          <Select
            allowClear
            placeholder="全部动作"
            style={{ width: 180 }}
            value={action}
            onChange={(v) => {
              setAction(v)
              setPage(1)
            }}
            options={ACTION_OPTIONS}
          />
          <Select
            allowClear
            placeholder="全部状态"
            style={{ width: 140 }}
            value={status}
            onChange={(v) => {
              setStatus(v)
              setPage(1)
            }}
            options={[
              { label: '成功', value: 'success' },
              { label: '失败', value: 'failed' },
            ]}
          />
          <Input.Search
            placeholder="按动作精确筛选，如 agent.run"
            style={{ width: 240 }}
            onSearch={(v) => {
              setAction(v || undefined)
              setPage(1)
            }}
          />
        </Space>

        <Table
          rowKey="id"
          size="small"
          loading={isLoading}
          columns={columns}
          dataSource={data?.items ?? []}
          pagination={{
            current: page,
            pageSize,
            total: data?.total ?? 0,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{ emptyText: '暂无审计记录' }}
        />
      </Card>
    </div>
  )
}
