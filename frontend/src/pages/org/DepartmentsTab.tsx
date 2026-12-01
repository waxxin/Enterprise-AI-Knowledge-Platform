import { useState } from 'react'
import {
  Alert,
  App,
  Button,
  Card,
  Empty,
  Form,
  Input,
  Modal,
  Skeleton,
  Tree,
} from 'antd'
import type { DataNode } from 'antd/es/tree'
import { useCreateDepartment, useDeleteDepartment, useDepartments, useUpdateDepartment, type DepartmentNode } from '@/lib/org'

/** 部门管理 Tab：树形展示、新建、重命名、删除。 */
export default function DepartmentsTab({ canManage }: { canManage: boolean }) {
  const { message, modal } = App.useApp()
  const { data: departments, isLoading, isError, refetch } = useDepartments()
  const createDept = useCreateDepartment()
  const updateDept = useUpdateDepartment()
  const deleteDept = useDeleteDepartment()

  const [creating, setCreating] = useState<{ parentId: number | null } | null>(null)
  const [renaming, setRenaming] = useState<DepartmentNode | null>(null)
  const [form] = Form.useForm<{ name: string }>()

  const toTreeData = (nodes: DepartmentNode[]): DataNode[] =>
    nodes.map((n) => ({
      key: n.id,
      title: (
        <span className="group inline-flex items-center gap-2">
          <span>{n.name}</span>
          {canManage && (
            <span className="hidden gap-1 group-hover:inline-flex">
              <Button
                size="small"
                type="link"
                className="!px-1 !text-[12px]"
                onClick={(e) => {
                  e.stopPropagation()
                  setCreating({ parentId: n.id })
                }}
              >
                添加子部门
              </Button>
              <Button
                size="small"
                type="link"
                className="!px-1 !text-[12px]"
                onClick={(e) => {
                  e.stopPropagation()
                  setRenaming(n)
                  form.setFieldsValue({ name: n.name })
                }}
              >
                重命名
              </Button>
              <Button
                size="small"
                type="link"
                danger
                className="!px-1 !text-[12px]"
                onClick={(e) => {
                  e.stopPropagation()
                  confirmDelete(n)
                }}
              >
                删除
              </Button>
            </span>
          )}
        </span>
      ),
      children: toTreeData(n.children),
    }))

  const confirmDelete = (node: DepartmentNode) => {
    modal.confirm({
      title: `删除部门「${node.name}」？`,
      content: '存在子部门或部门下仍有成员时无法删除。',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await deleteDept.mutateAsync(node.id)
          message.success('部门已删除')
        } catch (err: any) {
          message.error(err.response?.data?.message ?? '删除失败')
        }
      },
    })
  }

  const submit = async () => {
    const values = await form.validateFields()
    try {
      if (creating) {
        await createDept.mutateAsync({ name: values.name, parent_id: creating.parentId })
        message.success('部门已创建')
      } else if (renaming) {
        await updateDept.mutateAsync({ id: renaming.id, name: values.name })
        message.success('部门已重命名')
      }
      close()
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '操作失败')
    }
  }

  const close = () => {
    setCreating(null)
    setRenaming(null)
    form.resetFields()
  }

  if (isLoading) return <Skeleton active paragraph={{ rows: 6 }} />
  if (isError) {
    return (
      <Alert
        type="error"
        showIcon
        message="部门加载失败"
        action={<Button onClick={() => refetch()}>重试</Button>}
      />
    )
  }

  return (
    <>
      <Card size="small" styles={{ body: { padding: '12px 16px' } }}>
        <div className="flex items-center justify-between">
          <span className="text-[13px] text-gray-500">部门树（悬停节点进行管理）</span>
          {canManage && (
            <Button type="primary" size="small" onClick={() => setCreating({ parentId: null })}>
              新建部门
            </Button>
          )}
        </div>
      </Card>
      <Card size="small" styles={{ body: { minHeight: 200 } }}>
        {departments && departments.length === 0 ? (
          <Empty description="还没有部门" className="py-12">
            {canManage && (
              <Button type="primary" onClick={() => setCreating({ parentId: null })}>
                创建第一个部门
              </Button>
            )}
          </Empty>
        ) : (
          <Tree treeData={toTreeData(departments ?? [])} defaultExpandAll blockNode selectable={false} />
        )}
      </Card>

      <Modal
        title={creating ? (creating.parentId ? '新建子部门' : '新建部门') : '重命名部门'}
        open={!!creating || !!renaming}
        onCancel={close}
        onOk={submit}
        confirmLoading={createDept.isPending || updateDept.isPending}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item
            label="部门名称"
            name="name"
            rules={[{ required: true, message: '请输入部门名称' }, { max: 64, message: '最长 64 字' }]}
          >
            <Input placeholder="例如：技术部" maxLength={64} autoFocus />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}
