import { Alert, Button, Card, Form, Input, App } from 'antd'
import { Link, useNavigate } from 'react-router-dom'
import { useState } from 'react'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { useSystemConfig } from '@/lib/useSystemConfig'

/** 企业注册页：仅 SaaS 模式可用（由后端 /system/config 决定展示）。 */
export default function Register() {
  const { message } = App.useApp()
  const navigate = useNavigate()
  const setSession = useAuthStore((s) => s.setSession)
  const [loading, setLoading] = useState(false)
  const { data: config, isLoading } = useSystemConfig()

  if (!isLoading && config && !config.allow_public_registration) {
    return (
      <div className="flex h-full items-center justify-center bg-page">
        <Card className="w-[400px] rounded-card">
          <Alert type="warning" showIcon message="当前实例未开放企业注册" description="私有化部署实例请通过初始化向导创建企业。" />
          <div className="mt-4 text-center">
            <Link to="/login" className="text-primary">返回登录</Link>
          </div>
        </Card>
      </div>
    )
  }

  const onFinish = async (values: { company_name: string; email: string; password: string }) => {
    setLoading(true)
    try {
      const resp = await api.post('/auth/register', values)
      setSession(resp.data.access_token, resp.data.workspace)
      message.success('企业创建成功')
      navigate('/')
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '注册失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex h-full items-center justify-center bg-page">
      <Card className="w-[420px] rounded-card">
        <div className="mb-6 flex flex-col items-center gap-2">
          <div className="h-10 w-10 rounded bg-primary" />
          <span className="text-[17px] font-semibold text-gray-900">注册企业</span>
          <span className="text-[13px] text-gray-500">创建企业后您将成为该企业的管理员</span>
        </div>
        <Form layout="vertical" onFinish={onFinish}>
          <Form.Item label="企业名称" name="company_name" rules={[{ required: true, message: '请输入企业名称' }, { min: 2, message: '至少 2 个字符' }]}>
            <Input placeholder="例如：星云科技有限公司" />
          </Form.Item>
          <Form.Item label="管理员邮箱" name="email" rules={[{ required: true, message: '请输入邮箱' }, { type: 'email', message: '邮箱格式不正确' }]}>
            <Input placeholder="admin@company.com" autoComplete="email" />
          </Form.Item>
          <Form.Item label="密码" name="password" rules={[{ required: true, message: '请输入密码' }, { min: 8, message: '至少 8 位' }]}>
            <Input.Password placeholder="至少 8 位" autoComplete="new-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={loading}>
            创建企业
          </Button>
        </Form>
        <div className="mt-4 text-center text-[13px] text-gray-500">
          已有账号？<Link to="/login" className="text-primary">登录</Link>
        </div>
      </Card>
    </div>
  )
}
