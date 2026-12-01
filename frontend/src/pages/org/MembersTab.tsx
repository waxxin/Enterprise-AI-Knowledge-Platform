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
  Popconfirm,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'antd'
import { SearchOutlined } from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import { useDepartments, useMembers, useRoles, useUpdateMember, type DepartmentNode, type MemberItem } from '@/lib/org'
import { useMe } from '@/lib/useMe'

interface EditFormValues {
  display_name: string
  role_ids: number[]
  department_ids: number[]
}

function flattenDepartments(nodes: DepartmentNode[], prefix = ''): { value: number; label: string }[] {
  return nodes.flatMap((n) => {
    const label = prefix ? `${prefix} / ${n.name}` : n.name
    return [{ value: n.id, label }, ...flattenDepartments(n.children, label)]
  })
}

/** 成员管理 Tab：搜索、编辑（改名/角色/部门）、启用停用。 */
export default function MembersTab({ canManage }: { canManage: boolean }) {
  const { message } = App.useApp()
  const { data: me } = useMe()
  const [keyword, setKeyword] = useState('')
  const [editing, setEditing] = useState<MemberItem | null>(null)
  const [form] = Form.useForm<EditFormValues>()

  const { data: members, isLoading, isError, refetch } = useMembers(keyword)
  const { data: roles } = useRoles()
  const { data: departments } = useDepartments()
  const updateMember = useUpdateMember()

  const roleOptions = useMemo(() => (roles ?? []).map((r) => ({ value: r.id, label: r.name })), [roles])
  const deptOptions = useMemo(() => flattenDepartments(departments ?? []), [departments])

  const openEdit = (m: MemberItem) => {
    setEditing(m)
    form.setFieldsValue({
      display_name: m.display_name,
      role_ids: m.roles.map((r) => r.id),
      department_ids: m.departments.map((d) => d.id),
    })
  }

  const submitEdit = async (values: EditFormValues) => {
    if (!editing) return
    try {
      await updateMember.mutateAsync({
        membership_id: editing.membership_id,
        display_name: values.display_name,
        role_ids: values.role_ids,
        department_ids: values.department_ids,
      })
      message.success('成员信息已更新')
      setEditing(null)
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '更新失败')
    }
  }

  const toggleStatus = async (m: MemberItem) => {
    const next = m.status === 'active' ? 'disabled' : 'active'
    try {
      await updateMember.mutateAsync({ membership_id: m.membership_id, status: next })
      message.success(next === 'disabled' ? '已停用' : '已启用')
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '操作失败')
    }
  }

  const columns: ColumnsType<MemberItem> = [
    {
      title: '成员',
      dataIndex: 'email',
      render: (email: string, record) => (
        <div className="leading-tight">
          <div className="font-medium text-gray-900">{record.display_name || '-'}</div>
          <div className="text-[12px] text-gray-500">{email}</div>
        </div>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (v: string) =>
        v === 'active' ? <Tag color="green">启用</Tag> : <Tag color="default">停用</Tag>,
    },
    {
      title: '角色',
      dataIndex: 'roles',
      width: 220,
      render: (roles: MemberItem['roles']) =>
        roles.length ? (
          <div className="flex flex-wrap gap-1">
            {roles.map((r) => (
              <Tag key={r.id}>{r.name}</Tag>
            ))}
          </div>
        ) : (
          <span className="text-gray-400">-</span>
        ),
    },
    {
      title: '部门',
      dataIndex: 'departments',
      width: 200,
      render: (depts: MemberItem['departments']) =>
        depts.length ? depts.map((d) => d.name).join('、') : <span className="text-gray-400">-</span>,
    },
    {
      title: '加入时间',
      dataIndex: 'joined_at',
      width: 140,
      render: (v: string) => dayjs(v).format('YYYY-MM-DD'),
    },
  ]

  if (canManage) {
    columns.push({
      title: '操作',
      key: 'actions',
      width: 170,
      render: (_, record) => {
        const isSelf = me?.membership_id === record.membership_id
        return (
          <div className="flex items-center gap-3">
            <Button size="small" type="link" className="!px-0" onClick={() => openEdit(record)}>
              编辑
            </Button>
            {isSelf ? (
              // 自己不可停用（后端服务层同样强制校验）
              <Button size="small" type="link" className="!px-0" disabled>
                停用
              </Button>
            ) : (
              <Popconfirm
                title={record.status === 'active' ? '确认停用该成员？' : '确认启用该成员？'}
                description={
                  record.status === 'active'
                    ? '停用后该成员将无法访问企业资源。'
                    : '启用后成员可正常访问企业资源。'
                }
                okText={record.status === 'active' ? '停用' : '启用'}
                cancelText="取消"
                okButtonProps={record.status === 'active' ? { danger: true } : undefined}
                onConfirm={() => toggleStatus(record)}
              >
                <Button
                  size="small"
                  type="link"
                  danger={record.status === 'active'}
                  className="!px-0"
                  disabled={updateMember.isPending}
                >
                  {record.status === 'active' ? '停用' : '启用'}
                </Button>
              </Popconfirm>
            )}
          </div>
        )
      },
    })
  }

  if (isLoading) return <Skeleton active paragraph={{ rows: 6 }} />
  if (isError) {
    return (
      <Alert
        type="error"
        showIcon
        message="成员列表加载失败"
        action={<Button onClick={() => refetch()}>重试</Button>}
      />
    )
  }

  return (
    <>
      <Card size="small">
        <Input
          allowClear
          prefix={<SearchOutlined className="text-gray-400" />}
          placeholder="搜索邮箱或姓名"
          className="max-w-xs"
          onChange={(e) => setKeyword(e.target.value)}
        />
      </Card>
      <Card size="small" styles={{ body: { padding: 0 } }}>
        {members && members.length === 0 ? (
          <Empty description="没有匹配的成员" className="py-12" />
        ) : (
          <Table
            rowKey="membership_id"
            columns={columns}
            dataSource={members}
            pagination={{ pageSize: 15, hideOnSinglePage: true }}
          />
        )}
      </Card>

      <Modal
        title={`编辑成员 - ${editing?.email ?? ''}`}
        open={!!editing}
        onCancel={() => setEditing(null)}
        onOk={() => form.submit()}
        confirmLoading={updateMember.isPending}
        destroyOnClose
      >
        <Form form={form} layout="vertical" onFinish={submitEdit}>
          <Form.Item label="显示名" name="display_name" rules={[{ max: 64, message: '最长 64 字' }]}>
            <Input placeholder="成员在企业内显示的名称" maxLength={64} />
          </Form.Item>
          <Form.Item label="角色" name="role_ids">
            <Select mode="multiple" placeholder="选择角色" options={roleOptions} allowClear />
          </Form.Item>
          <Form.Item label="部门" name="department_ids">
            <Select mode="multiple" placeholder="选择部门" options={deptOptions} allowClear />
          </Form.Item>
          <p className="text-[12px] text-gray-400">
            企业必须保留至少一个有效管理员，移除最后一个管理员的管理权限会被拒绝。
          </p>
        </Form>
      </Modal>
    </>
  )
}
