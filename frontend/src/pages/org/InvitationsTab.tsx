import { useMemo, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Card,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'antd'
import { CopyOutlined, PlusOutlined } from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import {
  buildInviteLink,
  useCreateInvitation,
  useDepartments,
  useInvitations,
  useRoles,
} from '@/lib/org'

interface InviteFormValues {
  email: string
  role_id?: number
  department_id?: number
}

/** 邀请成员 Tab：创建邀请、复制链接、邀请记录。 */
export default function InvitationsTab({ canInvite }: { canInvite: boolean }) {
  const { message } = App.useApp()
  const [open, setOpen] = useState(false)
  const [linkInfo, setLinkInfo] = useState<{ email: string; link: string } | null>(null)
  const [form] = Form.useForm<InviteFormValues>()

  const { data: invitations, isLoading, isError, refetch } = useInvitations(canInvite)
  const { data: roles } = useRoles()
  const { data: departments } = useDepartments()
  const createInvitation = useCreateInvitation()

  const roleOptions = useMemo(() => (roles ?? []).filter((r) => !r.is_system || r.code !== 'admin').map((r) => ({ value: r.id, label: r.name })), [roles])
  const roleMap = useMemo(() => new Map((roles ?? []).map((r) => [r.id, r.name])), [roles])
  const deptOptions = useMemo(
    () => (departments ?? []).map((d) => ({ value: d.id, label: d.name })),
    [departments],
  )

  const submit = async (values: InviteFormValues) => {
    try {
      const inv = await createInvitation.mutateAsync({
        email: values.email,
        role_id: values.role_id ?? null,
        department_id: values.department_id ?? null,
      })
      setOpen(false)
      form.resetFields()
      setLinkInfo({ email: inv.email, link: buildInviteLink(inv.invite_token) })
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '创建邀请失败')
    }
  }

  const copyLink = async (link: string) => {
    try {
      await navigator.clipboard.writeText(link)
      message.success('邀请链接已复制')
    } catch {
      // 剪贴板不可用时降级为手动选择
      message.warning('复制失败，请手动复制链接')
    }
  }

  const columns: ColumnsType<NonNullable<typeof invitations>[number]> = [
    { title: '邮箱', dataIndex: 'email' },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (v: string) =>
        ({ pending: <Tag color="orange">待接受</Tag>, accepted: <Tag color="green">已接受</Tag>, revoked: <Tag color="default">已撤销</Tag> } as Record<string, JSX.Element>)[v] ?? v,
    },
    {
      title: '角色',
      dataIndex: 'role_id',
      width: 140,
      render: (v: number | null) => (v ? (roleMap.get(v) ?? '-') : <span className="text-gray-400">默认普通员工</span>),
    },
    {
      title: '过期时间',
      dataIndex: 'expires_at',
      width: 160,
      render: (v: string) => dayjs(v).format('YYYY-MM-DD HH:mm'),
    },
  ]

  if (isLoading) return <Skeleton active paragraph={{ rows: 6 }} />
  if (isError) {
    return (
      <Alert
        type="error"
        showIcon
        message="邀请记录加载失败"
        action={<Button onClick={() => refetch()}>重试</Button>}
      />
    )
  }

  return (
    <>
      <Card size="small" styles={{ body: { padding: '12px 16px' } }}>
        <div className="flex items-center justify-between">
          <span className="text-[13px] text-gray-500">
            邀请链接 72 小时内有效。当前未接入邮件通道，链接需管理员线下交付给被邀请人。
          </span>
          {canInvite && (
            <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => setOpen(true)}>
              邀请成员
            </Button>
          )}
        </div>
      </Card>
      <Card size="small" styles={{ body: { padding: 0 } }}>
        {invitations && invitations.length === 0 ? (
          <Empty description="还没有邀请记录" className="py-12" />
        ) : (
          <Table
            rowKey="id"
            columns={columns}
            dataSource={invitations}
            pagination={{ pageSize: 15, hideOnSinglePage: true }}
          />
        )}
      </Card>

      <Modal
        title="邀请成员"
        open={open}
        onCancel={() => setOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createInvitation.isPending}
        destroyOnClose
      >
        <Form form={form} layout="vertical" onFinish={submit}>
          <Form.Item
            label="邮箱"
            name="email"
            rules={[{ required: true, message: '请输入邮箱' }, { type: 'email', message: '邮箱格式不正确' }]}
          >
            <Input placeholder="name@company.com" maxLength={255} />
          </Form.Item>
          <Form.Item label="角色（默认普通员工）" name="role_id">
            <Select placeholder="选择角色" options={roleOptions} allowClear />
          </Form.Item>
          <Form.Item label="部门" name="department_id">
            <Select placeholder="选择部门" options={deptOptions} allowClear />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="邀请已创建"
        open={!!linkInfo}
        onCancel={() => setLinkInfo(null)}
        footer={
          <Button type="primary" onClick={() => setLinkInfo(null)}>
            完成
          </Button>
        }
      >
        <p className="text-[13px] text-gray-600">
          已为 <span className="font-medium">{linkInfo?.email}</span> 创建邀请，请将以下链接发送给对方：
        </p>
        <div className="mt-2 flex items-center gap-2">
          <Input readOnly value={linkInfo?.link} className="text-[12px]" />
          <Button icon={<CopyOutlined />} onClick={() => linkInfo && copyLink(linkInfo.link)}>
            复制
          </Button>
        </div>
        <p className="mt-2 text-[12px] text-gray-400">链接 72 小时内有效，且只能使用一次。</p>
      </Modal>
    </>
  )
}
