import { Layout, Menu } from 'antd'
import {
  ApartmentOutlined,
  AppstoreOutlined,
  FileTextOutlined,
  MessageOutlined,
  RobotOutlined,
  BarChartOutlined,
  SettingOutlined,
  DatabaseOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useSystemConfig } from '@/lib/useSystemConfig'
import { useUiStore } from '@/stores/ui'
import { useAuthStore } from '@/stores/auth'
import { Button, Dropdown, App } from 'antd'

/**
 * 全局布局：左侧导航 + 顶部栏 + 主内容区。
 * 左侧导航根据部署模式与角色动态显示。
 * TODO(后续阶段)：工作空间切换下拉、消息通知、企业 Logo 上传。
 */
export default function BasicLayout() {
  const navigate = useNavigate()
  const location = useLocation()
  const { siderCollapsed, toggleSider } = useUiStore()
  const { data: config } = useSystemConfig()
  const { workspace, workspaces, setSession, logout } = useAuthStore()
  const { message } = App.useApp()

  // 简单认证守卫：无 token 跳转登录
  if (!useAuthStore.getState().token) {
    navigate('/login', { replace: true })
    return null
  }

  const switchWorkspace = async (tenantId: number) => {
    try {
      const { api } = await import('@/lib/api')
      const resp = await api.post('/auth/workspaces/switch', { tenant_id: tenantId })
      setSession(resp.data.access_token, resp.data.workspace)
      message.success(`已切换到 ${resp.data.workspace.tenant_name}`)
      navigate('/')
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '切换失败')
    }
  }

  const items = [
    { key: '/', icon: <AppstoreOutlined />, label: '工作台' },
    { key: '/kb', icon: <FileTextOutlined />, label: '知识库' },
    { key: '/sources', icon: <DatabaseOutlined />, label: '知识源' },
    { key: '/chat', icon: <MessageOutlined />, label: '智能问答' },
    { key: '/agents', icon: <RobotOutlined />, label: 'Agent' },
    { key: '/org', icon: <ApartmentOutlined />, label: '企业管理' },
    { key: '/analytics', icon: <BarChartOutlined />, label: '运营分析' },
    { key: '/audit', icon: <SafetyCertificateOutlined />, label: '审计日志' },
    ...(config?.platform_admin_enabled
      ? [{ key: '/admin', icon: <SettingOutlined />, label: config.admin_entry_label }]
      : []),
  ]

  return (
    <Layout className="h-full">
      <Layout.Sider
        theme="light"
        collapsible
        collapsed={siderCollapsed}
        onCollapse={toggleSider}
        className="border-r border-stroke"
      >
        <div className="flex h-14 items-center gap-2 px-4">
          <div className="h-7 w-7 shrink-0 rounded bg-primary" />
          {!siderCollapsed && (
            <span className="truncate text-[15px] font-semibold text-gray-900">
              {config?.app_name ?? 'AI 知识平台'}
            </span>
          )}
        </div>
        <Menu
          mode="inline"
          selectedKeys={[
            items
              .filter((i) => i.key !== '/' && location.pathname.startsWith(i.key))
              .map((i) => i.key)[0] ?? (location.pathname === '/' ? '/' : ''),
          ]}
          items={items}
          onClick={({ key }) => navigate(key)}
          className="border-r-0"
        />
      </Layout.Sider>
      <Layout>
        <Layout.Header className="flex h-14 items-center justify-end gap-4 border-b border-stroke bg-white px-6">
          {workspaces.length > 1 && (
            <Dropdown
              menu={{
                items: workspaces.map((w) => ({
                  key: w.tenant_id,
                  label: w.tenant_name,
                })),
                onClick: ({ key }) => switchWorkspace(Number(key)),
                selectedKeys: workspace ? [String(workspace.tenant_id)] : [],
              }}
            >
              <Button size="small">{workspace?.tenant_name ?? '选择工作空间'}</Button>
            </Dropdown>
          )}
          <span className="text-[13px] text-gray-500">{workspace?.display_name}</span>
          <Button type="text" size="small" onClick={() => { logout(); navigate('/login') }}>
            退出
          </Button>
        </Layout.Header>
        <Layout.Content className="overflow-auto p-6">
          <Outlet />
        </Layout.Content>
      </Layout>
    </Layout>
  )
}
