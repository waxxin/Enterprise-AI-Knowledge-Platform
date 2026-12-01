import { useState } from 'react'
import {
  Alert,
  Breadcrumb,
  Button,
  Card,
  Empty,
  Popconfirm,
  Skeleton,
  Statistic,
  Table,
  Tag,
  Upload,
  App,
} from 'antd'
import { UploadOutlined, RedoOutlined, DeleteOutlined } from '@ant-design/icons'
import { Link, useParams } from 'react-router-dom'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import {
  formatSize,
  useDeleteDocument,
  useDocuments,
  useKb,
  useRetryDocument,
  useUploadDocument,
  type DocumentItem,
} from '@/lib/kb'

const STATUS_CONFIG: Record<string, { color: string; text: string }> = {
  pending: { color: 'default', text: '等待处理' },
  processing: { color: 'processing', text: '处理中' },
  completed: { color: 'success', text: '已完成' },
  failed: { color: 'error', text: '失败' },
}

const ACCEPT = '.pdf,.docx,.txt,.md,.xlsx,.pptx,.csv'

/** 知识库详情页：文档列表、上传、状态轮询、重试与删除。 */
export default function KbDetailPage() {
  const { kbId } = useParams()
  const id = Number(kbId)
  const { message } = App.useApp()
  const [statusFilter, setStatusFilter] = useState<string | undefined>()
  const { data: kb, isLoading, isError, refetch } = useKb(id)
  const { data: docs, isLoading: docsLoading } = useDocuments(id, statusFilter)
  const upload = useUploadDocument(id)
  const retry = useRetryDocument(id)
  const remove = useDeleteDocument(id)

  if (isLoading) return <Skeleton active paragraph={{ rows: 8 }} />
  if (isError || !kb) {
    return <Alert type="error" showIcon message="知识库不存在或无访问权限" action={<Button onClick={() => refetch()}>重试</Button>} />
  }

  const columns: ColumnsType<DocumentItem> = [
    {
      title: '文档',
      dataIndex: 'title',
      render: (title: string, record) => (
        <div>
          <div className="text-gray-900">{title}</div>
          <div className="text-[12px] text-gray-400">
            {record.filename} · v{record.version} · {formatSize(record.file_size)}
          </div>
        </div>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (status: string, record) =>
        record.status === 'failed' ? (
          <span title={record.error_message}>
            <Tag color="error">失败</Tag>
          </span>
        ) : (
          <Tag color={STATUS_CONFIG[status]?.color ?? 'default'}>{STATUS_CONFIG[status]?.text ?? status}</Tag>
        ),
    },
    { title: '分块数', dataIndex: 'chunk_count', width: 90 },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      width: 170,
      render: (v: string) => dayjs(v).format('MM-DD HH:mm'),
    },
    {
      title: '操作',
      width: 160,
      render: (_: unknown, record) => (
        <div className="flex gap-2">
          {(record.status === 'failed' || record.status === 'completed') && (
            <Button
              type="link"
              size="small"
              icon={<RedoOutlined />}
              loading={retry.isPending}
              onClick={async () => {
                try {
                  await retry.mutateAsync(record.id)
                  message.success('已重新提交处理')
                } catch (err: any) {
                  message.error(err.response?.data?.message ?? '重试失败')
                }
              }}
            >
              重新处理
            </Button>
          )}
          <Popconfirm
            title="删除文档"
            description="将同时清理分块与向量数据，确定删除？"
            onConfirm={async () => {
              try {
                await remove.mutateAsync(record.id)
                message.success('已删除')
              } catch (err: any) {
                message.error(err.response?.data?.message ?? '删除失败')
              }
            }}
          >
            <Button type="link" size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </div>
      ),
    },
  ]

  return (
    <div className="space-y-4">
      <Breadcrumb items={[{ title: <Link to="/kb">知识库</Link> }, { title: kb.name }]} />

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">{kb.name}</h1>
          <p className="mt-1 text-[13px] text-gray-500">{kb.description || '暂无描述'}</p>
        </div>
        <Upload
          accept={ACCEPT}
          showUploadList={false}
          customRequest={async ({ file, onSuccess, onError }) => {
            try {
              await upload.mutateAsync(file as File)
              message.success('上传成功，已开始处理')
              onSuccess?.(null)
            } catch (err: any) {
              message.error(err.response?.data?.message ?? '上传失败')
              onError?.(err)
            }
          }}
        >
          <Button type="primary" icon={<UploadOutlined />} loading={upload.isPending}>
            上传文档
          </Button>
        </Upload>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Card size="small">
          <Statistic title="文档总数" value={kb.stats.documents} />
        </Card>
        <Card size="small">
          <Statistic title="处理成功" value={kb.stats.by_status.completed ?? 0} valueStyle={{ color: '#16A34A' }} />
        </Card>
        <Card size="small">
          <Statistic title="处理失败" value={kb.stats.by_status.failed ?? 0} valueStyle={{ color: '#DC2626' }} />
        </Card>
        <Card size="small">
          <Statistic title="文本分块" value={kb.stats.chunks} />
        </Card>
      </div>

      <Card
        size="small"
        title="文档列表"
        extra={
          <div className="flex gap-2">
            {['all', 'completed', 'failed', 'processing'].map((s) => (
              <Button
                key={s}
                size="small"
                type={(!statusFilter && s === 'all') || statusFilter === s ? 'primary' : 'default'}
                onClick={() => setStatusFilter(s === 'all' ? undefined : s)}
              >
                {{ all: '全部', completed: '已完成', failed: '失败', processing: '处理中' }[s]}
              </Button>
            ))}
          </div>
        }
        styles={{ body: { padding: 0 } }}
      >
        {docsLoading ? (
          <Skeleton active className="p-5" />
        ) : docs && docs.length > 0 ? (
          <Table rowKey="id" columns={columns} dataSource={docs} pagination={{ pageSize: 10, hideOnSinglePage: true }} />
        ) : (
          <Empty className="py-12" description="暂无文档，点击右上角上传" />
        )}
      </Card>

      <p className="text-[12px] text-gray-400">
        支持格式：PDF / DOCX / TXT / Markdown / XLSX / PPTX / CSV，单个文件不超过 50MB。
      </p>
    </div>
  )
}
