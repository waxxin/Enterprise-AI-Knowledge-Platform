import { useState } from 'react'
import { Alert, App, Button, Card, Form, Input, Result } from 'antd'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '@/lib/api'

/**
 * 重置密码页：从链接提取 token（POST body 传输，不出现在无关请求或控制台日志）。
 * Token 无效/过期/已使用时后端返回统一 422 错误信息。
 */
export default function ResetPassword() {
  const { message } = App.useApp()
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(
    token ? null : '链接缺少重置凭证，请从邮件中的链接进入本页',
  )
  const [done, setDone] = useState(false)

  const onFinish = async (values: { new_password: string }) => {
    setLoading(true)
    setError(null)
    try {
      await api.post('/auth/reset-password', { token, new_password: values.new_password })
      setDone(true)
    } catch (err: any) {
      const msg = err.response?.data?.message ?? '重置失败，请稍后重试'
      setError(msg)
      message.error(msg)
    } finally {
      setLoading(false)
    }
  }

  if (done) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-page px-4">
        <Card className="w-[420px] rounded-card">
          <Result
            status="success"
            title="密码已重置"
            subTitle="请使用新密码重新登录。"
            extra={
              <Button type="primary" href="/login">
                前往登录
              </Button>
            }
          />
        </Card>
      </div>
    )
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-page px-4">
      <Card className="w-[420px] rounded-card">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3 h-10 w-10 rounded bg-primary" />
          <h1 className="text-[17px] font-semibold text-gray-900">重置密码</h1>
          <p className="mt-1 text-[13px] text-gray-500">请设置新的登录密码</p>
        </div>
        {error && (
          <Alert
            className="mb-4"
            type="error"
            showIcon
            message={error}
            description={
              error.includes('无效') || error.includes('过期') ? (
                <Link to="/forgot-password" className="text-primary">
                  重新申请密码重置
                </Link>
              ) : undefined
            }
          />
        )}
        <Form layout="vertical" onFinish={onFinish}>
          <Form.Item
            label="新密码"
            name="new_password"
            rules={[
              { required: true, message: '请输入新密码' },
              { min: 8, max: 64, message: '密码长度 8-64 位' },
            ]}
          >
            <Input.Password placeholder="至少 8 位" autoComplete="new-password" />
          </Form.Item>
          <Form.Item
            label="确认新密码"
            name="confirm"
            dependencies={['new_password']}
            rules={[
              { required: true, message: '请再次输入新密码' },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue('new_password') === value) return Promise.resolve()
                  return Promise.reject(new Error('两次输入的密码不一致'))
                },
              }),
            ]}
          >
            <Input.Password placeholder="再次输入新密码" autoComplete="new-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={loading} disabled={!token}>
            重置密码
          </Button>
        </Form>
        <div className="mt-4 text-center text-[13px] text-gray-500">
          <Link to="/login" className="text-primary">返回登录</Link>
        </div>
      </Card>
    </div>
  )
}
