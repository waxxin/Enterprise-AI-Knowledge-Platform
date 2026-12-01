import { useState } from 'react'
import {
  Button,
  Card,
  Empty,
  Form,
  Input,
  Modal,
  Table,
  App,
  Skeleton,
  Alert,
} from 'antd'
import { PlusOutlined, SearchOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import type { ColumnsType } from 'antd/es/table'
import { useCreateKb, useKbs, type KbItem } from '@/lib/kb'
import dayjs from 'dayjs'

/** 知识库列表页（接入真实 API）。 */
export default function KbListPage() {
  const navigate = useNavigate()
  const { message } = App.useApp()
  const [keyword, setKeyword] = useState('')
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const { data, isLoading, isError, refetch } = useKbs(keyword)
  const createKb = useCreateKb()

  const columns: ColumnsType<KbItem> = [
    {
      title: '名称',
      dataIndex: 'name',
      render: (name: string, record) => (
        <a onClick={() => navigate(`/kb/${record.id}`)} className="text-primary">
          {name}
        </a>
      ),
    },
    { title: '分类', dataIndex: 'category', width: 120, render: (v: string) => v || '-' },
    { title: '文档数', dataIndex: 'document_count', width: 100 },
    {
      title: '我的角色',
      dataIndex: 'my_role',
      width: 110,
      render: (v: string) =>
        ({ owner: '所有者', editor: '编辑者', viewer: '查看者', admin: '管理员' } as Record<string, string>)[v] ?? v,
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      width: 180,
      render: (v: string) => dayjs(v).format('YYYY-MM-DD HH:mm'),
    },
  ]

  if (isLoading) return <Skeleton active paragraph={{ rows: 6 }} />
  if (isError) {
    return <Alert type="error" showIcon message="知识库加载失败" action={<Button onClick={() => refetch()}>重试</Button>} />
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">知识库</h1>
          <p className="mt-1 text-[13px] text-gray-500">管理企业知识资产，支持文档上传与向量化检索</p>
        </div>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>
          新建知识库
        </Button>
      </div>

      <Card size="small">
        <Input
          allowClear
          prefix={<SearchOutlined className="text-gray-400" />}
          placeholder="搜索知识库名称"
          className="max-w-xs"
          onChange={(e) => setKeyword(e.target.value)}
        />
      </Card>

      <Card size="small" styles={{ body: { padding: 0 } }}>
        {data && data.length === 0 ? (
          <Empty description="还没有知识库" className="py-12">
            <Button type="primary" onClick={() => setOpen(true)}>
              创建第一个知识库
            </Button>
          </Empty>
        ) : (
          <Table rowKey="id" columns={columns} dataSource={data} pagination={{ pageSize: 10, hideOnSinglePage: true }} />
        )}
      </Card>

      <Modal
        title="新建知识库"
        open={open}
        onCancel={() => setOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createKb.isPending}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={async (values) => {
            try {
              const kb = await createKb.mutateAsync(values)
              message.success('创建成功')
              setOpen(false)
              form.resetFields()
              navigate(`/kb/${kb.id}`)
            } catch (err: any) {
              message.error(err.response?.data?.message ?? '创建失败')
            }
          }}
        >
          <Form.Item label="名称" name="name" rules={[{ required: true, message: '请输入知识库名称' }]}>
            <Input placeholder="例如：人力资源制度库" maxLength={128} />
          </Form.Item>
          <Form.Item label="分类" name="category">
            <Input placeholder="例如：制度 / 技术 / 销售" maxLength={64} />
          </Form.Item>
          <Form.Item label="描述" name="description">
            <Input.TextArea rows={3} placeholder="简要说明知识库用途" maxLength={512} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
