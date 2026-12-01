import { Button, Result, Skeleton, Tabs } from 'antd'
import { hasPermission, useMe } from '@/lib/useMe'
import MembersTab from '@/pages/org/MembersTab'
import DepartmentsTab from '@/pages/org/DepartmentsTab'
import RolesTab from '@/pages/org/RolesTab'
import InvitationsTab from '@/pages/org/InvitationsTab'

/**
 * 企业管理页（单页 Tabs）。
 * 页面可见性由 /auth/me 的 permissions 控制：
 * - 列表查看（成员/部门/角色）需 kb:read（所有成员默认具备）
 * - 管理操作需 org:manage
 * - 邀请需 org:invite
 * 无任何企业管理权限时显示明确的 403，而非空白页。
 */
export default function OrgPage() {
  const { data: me, isLoading } = useMe()

  if (isLoading) return <Skeleton active paragraph={{ rows: 6 }} />

  const canManage = hasPermission(me?.permissions, 'org:manage')
  const canInvite = hasPermission(me?.permissions, 'org:invite')
  const canView = hasPermission(me?.permissions, 'kb:read')

  if (!canView && !canManage && !canInvite) {
    return (
      <Result
        status="403"
        title="无访问权限"
        subTitle="你的角色没有企业管理的查看或管理权限，请联系企业管理员开通。"
        extra={<Button type="primary" href="/">返回工作台</Button>}
      />
    )
  }

  const items = [
    { key: 'members', label: '成员管理', children: <MembersTab canManage={canManage} /> },
    { key: 'departments', label: '部门管理', children: <DepartmentsTab canManage={canManage} /> },
    { key: 'roles', label: '角色与权限', children: <RolesTab canManage={canManage} /> },
    ...(canInvite
      ? [{ key: 'invitations', label: '邀请成员', children: <InvitationsTab canInvite={canInvite} /> }]
      : []),
  ]

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-gray-900">企业管理</h1>
        <p className="mt-1 text-[13px] text-gray-500">
          管理企业成员、部门、角色与邀请。系统始终保留至少一个有效管理员。
        </p>
      </div>
      <Tabs defaultActiveKey="members" items={items} />
    </div>
  )
}
