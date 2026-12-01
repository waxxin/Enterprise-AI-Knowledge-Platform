import { Navigate, RouteObject, createBrowserRouter } from 'react-router-dom'
import BasicLayout from '@/app/layout/BasicLayout'
import Dashboard from '@/pages/Dashboard'
import Login from '@/pages/Login'
import Register from '@/pages/Register'
import InitWorkspace from '@/pages/InitWorkspace'
import AcceptInvite from '@/pages/AcceptInvite'
import ForgotPassword from '@/pages/ForgotPassword'
import ResetPassword from '@/pages/ResetPassword'
import Placeholder from '@/pages/Placeholder'
import NotFound from '@/pages/NotFound'
import KbListPage from '@/pages/kb/KbListPage'
import KbDetailPage from '@/pages/kb/KbDetailPage'
import ChatPage from '@/pages/chat/ChatPage'
import SourcesPage from '@/pages/sources/SourcesPage'
import AgentPage from '@/pages/agent/AgentPage'
import OrgPage from '@/pages/org/OrgPage'
import AnalyticsPage from '@/pages/analytics/AnalyticsPage'
import AuditPage from '@/pages/admin/AuditPage'

/**
 * 路由表。公开账号流程页（邀请/找回密码）独立于主布局；
 * /org 为企业管理主页面（Tabs 结构，权限在页面内控制）。
 */
export const routes: RouteObject[] = [
  { path: '/login', element: <Login /> },
  { path: '/register', element: <Register /> },
  { path: '/init', element: <InitWorkspace /> },
  { path: '/accept-invite', element: <AcceptInvite /> },
  { path: '/forgot-password', element: <ForgotPassword /> },
  { path: '/reset-password', element: <ResetPassword /> },
  {
    path: '/',
    element: <BasicLayout />,
    children: [
      { index: true, element: <Dashboard /> },
      { path: 'kb', element: <KbListPage /> },
      { path: 'kb/:kbId', element: <KbDetailPage /> },
      { path: 'sources', element: <SourcesPage /> },
      { path: 'chat', element: <ChatPage /> },
      { path: 'agents', element: <AgentPage /> },
      { path: 'org', element: <OrgPage /> },
      { path: 'analytics', element: <AnalyticsPage /> },
      { path: 'audit', element: <AuditPage /> },
      { path: 'admin', element: <Placeholder title="平台管理" phase="阶段八：部署与验收" /> },
      { path: '*', element: <NotFound /> },
    ],
  },
  { path: '*', element: <Navigate to="/" replace /> },
]

export const router = createBrowserRouter(routes)
