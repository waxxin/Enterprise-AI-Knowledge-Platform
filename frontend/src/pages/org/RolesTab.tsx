import { useMemo, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Empty,
  Form,
  Input,
  Modal,
  Skeleton,
  Table,
  Tag,
} from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import {
  useCreateRole,
  useDeleteRole,
  usePermissions,
  useRoles,
  useUpdateRole,
  type PermissionItem,
  type RoleItem,
} from '@/lib/org'

interface RoleFormValues {
  name: string
  description: string
  permission_ids: number[]
}

/** 角色与权限 Tab：创建角色、编辑权限点、删除；系统角色不可改名/删除。 */
export default function RolesTab({ canManage }: { canManage: boolean }) {
  const { message, modal } = App.useApp()
  const { data: roles, isLoading, isError, refetch } = useRoles()
  // 权限目录需要 org:manage 权限（无权限时不请求）
  const canLoadPermissions = canManage
  const { data: permissions } = usePermissions(canLoadPermissions)
  const createRole = useCreateRole()
  const updateRole = useUpdateRole()
  const deleteRole = useDeleteRole()

  const [editing, setEditing] = useState<RoleItem | null>(null)
  const [creating, setCreating] = useState(false)
  const [form] = Form.useForm<RoleFormValues>()

  const grouped = useMemo(() => {
    const map = new Map<string, PermissionItem[]>()
    for (const p of permissions ?? []) {
      const list = map.get(p.group) ?? []
      list.push(p)
      map.set(p.group, list)
    }
    return [...map.entries()]
  }, [permissions])

  const openEdit = (role: RoleItem) => {
    setEditing(role)
    form.setFieldsValue({
      name: role.name,
      description: role.description,
      permission_ids: role.permission_ids,
    })
  }

  const close = () => {
    setEditing(null)
    setCreating(false)
    form.resetFields()
  }

  const submit = async (values: RoleFormValues) => {
    try {
      if (creating) {
        await createRole.mutateAsync({
          name: values.name,
          description: values.description,
          permission_ids: values.permission_ids ?? [],
        })
        message.success('角色已创建')
      } else if (editing) {
        const payload: Parameters<typeof updateRole.mutateAsync>[0] = {
          id: editing.id,
          description: values.description,
        }
        // 系统角色不允许重命名；权限始终可提交（后端保护最后一个管理员）
        if (!editing.is_system) payload.name = values.name
        payload.permission_ids = values.permission_ids ?? []
        await updateRole.mutateAsync(payload)
        message.success('角色已更新')
      }
      close()
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '操作失败')
    }
  }

  const confirmDelete = (role: RoleItem) => {
    modal.confirm({
      title: `删除角色「${role.name}」？`,
      content: '角色已分配给成员时无法删除。',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await deleteRole.mutateAsync(role.id)
          message.success('角色已删除')
        } catch (err: any) {
          message.error(err.response?.data?.message ?? '删除失败')
        }
      },
    })
  }

  const columns: ColumnsType<RoleItem> = [
    {
      title: '角色',
      dataIndex: 'name',
      render: (name: string, record) => (
        <div className="leading-tight">
          <div className="flex items-center gap-2 font-medium text-gray-900">
            {name}
            {record.is_system && <Tag color="blue">系统</Tag>}
          </div>
          {record.description && <div className="text-[12px] text-gray-500">{record.description}</div>}
        </div>
      ),
    },
    {
      title: '权限数',
      dataIndex: 'permission_ids',
      width: 100,
      render: (ids: number[]) => ids.length,
    },
    { title: '成员数', dataIndex: 'member_count', width: 100 },
    {
      title: '权限点',
      dataIndex: 'permission_ids',
      width: 320,
      render: (ids: number[]) => {
        const names = (permissions ?? [])
          .filter((p) => ids.includes(p.id))
          .map((p) => p.name)
        return names.length ? (
          <div className="flex flex-wrap gap-1">
            {names.slice(0, 6).map((n) => (
              <Tag key={n}>{n}</Tag>
            ))}
            {names.length > 6 && <Tag>+{names.length - 6}</Tag>}
          </div>
        ) : (
          <span className="text-gray-400">-</span>
        )
      },
    },
  ]

  if (canManage) {
    columns.push({
      title: '操作',
      key: 'actions',
      width: 150,
      render: (_, record) => (
        <div className="flex items-center gap-3">
          <Button size="small" type="link" className="!px-0" onClick={() => openEdit(record)}>
            编辑
          </Button>
          <Button
            size="small"
            type="link"
            danger
            className="!px-0"
            disabled={record.is_system || record.member_count > 0}
            title={record.is_system ? '系统角色不可删除' : undefined}
            onClick={() => confirmDelete(record)}
          >
            删除
          </Button>
        </div>
      ),
    })
  }

  if (isLoading) return <Skeleton active paragraph={{ rows: 6 }} />
  if (isError) {
    return (
      <Alert
        type="error"
        showIcon
        message="角色加载失败"
        action={<Button onClick={() => refetch()}>重试</Button>}
      />
    )
  }

  return (
    <>
      <Card size="small" styles={{ body: { padding: '12px 16px' } }}>
        <div className="flex items-center justify-between">
          <span className="text-[13px] text-gray-500">
            系统角色不可删除或重命名；企业必须保留至少一个拥有「企业管理」权限的成员。
          </span>
          {canManage && (
            <Button
              type="primary"
              size="small"
              icon={<PlusOutlined />}
              onClick={() => {
                setCreating(true)
                form.setFieldsValue({ name: '', description: '', permission_ids: [] })
              }}
            >
              新建角色
            </Button>
          )}
        </div>
      </Card>
      <Card size="small" styles={{ body: { padding: 0 } }}>
        {roles && roles.length === 0 ? (
          <Empty description="还没有自定义角色" className="py-12" />
        ) : (
          <Table rowKey="id" columns={columns} dataSource={roles} pagination={false} />
        )}
      </Card>

      <Modal
        title={creating ? '新建角色' : `编辑角色 - ${editing?.name ?? ''}`}
        open={creating || !!editing}
        onCancel={close}
        onOk={() => form.submit()}
        confirmLoading={createRole.isPending || updateRole.isPending}
        destroyOnClose
        width={560}
      >
        <Form form={form} layout="vertical" onFinish={submit}>
          <Form.Item
            label="角色名称"
            name="name"
            rules={[{ required: true, message: '请输入角色名称' }, { max: 64, message: '最长 64 字' }]}
          >
            <Input maxLength={64} disabled={!!editing?.is_system} placeholder="例如：运营专员" />
          </Form.Item>
          <Form.Item label="描述" name="description">
            <Input.TextArea rows={2} maxLength={255} placeholder="简要说明该角色的职责范围" />
          </Form.Item>
          <Form.Item label="权限" name="permission_ids">
            <PermissionGroups grouped={grouped} />
          </Form.Item>
          {!canLoadPermissions && (
            <p className="text-[12px] text-gray-400">当前账号无企业管理权限，无法加载权限目录。</p>
          )}
        </Form>
      </Modal>
    </>
  )
}

function PermissionGroups({
  grouped,
  value = [],
  onChange,
}: {
  grouped: [string, PermissionItem[]][]
  value?: number[]
  onChange?: (v: number[]) => void
}) {
  return (
    <div className="space-y-3 rounded border border-stroke p-3">
      {grouped.length === 0 && <span className="text-[13px] text-gray-400">暂无权限目录</span>}
      {grouped.map(([group, items]) => (
        <div key={group}>
          <div className="mb-1.5 text-[12px] font-medium text-gray-500">{group}</div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1">
            {items.map((p) => (
              <Checkbox
                key={p.id}
                checked={value.includes(p.id)}
                onChange={(e) => {
                  const next = e.target.checked ? [...value, p.id] : value.filter((x) => x !== p.id)
                  onChange?.(next)
                }}
              >
                <span className="text-[13px]">{p.name}</span>
              </Checkbox>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}
