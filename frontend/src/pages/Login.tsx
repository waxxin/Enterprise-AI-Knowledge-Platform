import { Card, Form, Input, Button, App, Divider } from 'antd'
import { Link, useNavigate } from 'react-router-dom'
import { useState } from 'react'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { useSystemConfig } from '@/lib/useSystemConfig'

interface LoginResponse {
  access_token: string
  workspace: import('@/stores/auth').Workspace
  workspaces: import('@/stores/auth').Workspace[]
}

/** 登录页：调用真实后端 /auth/login。 */
export default function Login() {
  const { message } = App.useApp()
  const navigate = useNavigate()
  const setSession = useAuthStore((s) => s.setSession)
  const [loading, setLoading] = useState(false)
  const { data: config } = useSystemConfig()

  const onFinish = async (values: { email: string; password: string }) => {
    setLoading(true)
    try {
      const resp = await api.post<LoginResponse>('/auth/login', values)
      setSession(resp.data.access_token, resp.data.workspace, resp.data.workspaces)
      message.success('登录成功')
      navigate('/')
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '登录失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex h-full items-center justify-center bg-page">
      <Card className="w-[400px] rounded-card">
        <div className="mb-6 flex flex-col items-center gap-2">
          <div className="h-10 w-10 rounded bg-primary" />
          <span className="text-[17px] font-semibold text-gray-900">企业 AI 知识管理平台</span>
        </div>
        <Form layout="vertical" onFinish={onFinish}>
          <Form.Item
            label="邮箱"
            name="email"
            rules={[{ required: true, message: '请输入邮箱' }, { type: 'email', message: '邮箱格式不正确' }]}
          >
            <Input placeholder="you@company.com" autoComplete="email" />
          </Form.Item>
          <Form.Item label="密码" name="password" rules={[{ required: true, message: '请输入密码' }]}>
            <Input.Password placeholder="请输入密码" autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={loading}>
            登录
          </Button>
          <div className="mt-2 text-right">
            <Link to="/forgot-password" className="text-[13px] text-gray-500 hover:text-primary">
              忘记密码？
            </Link>
          </div>
        </Form>
        {config?.allow_public_registration && (
          <>
            <Divider className="my-4" />
            <div className="text-center text-[13px] text-gray-500">
              还没有企业账号？<Link to="/register" className="text-primary">注册企业</Link>
            </div>
          </>
        )}
        {config?.requires_init_wizard && (
          <div className="mt-4 text-center text-[13px] text-gray-500">
            <Link to="/init" className="text-primary">私有化实例初始化</Link>
          </div>
        )}
      </Card>
    </div>
  )
}

