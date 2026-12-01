import { useState } from 'react'
import { App, Button, Card, Form, Input, Result } from 'antd'
import { Link } from 'react-router-dom'
import { api } from '@/lib/api'

/**
 * 忘记密码页：提交后仅展示统一提示。
 * 后端保证响应与邮箱是否注册无关，前端不做任何邮箱存在性判断。
 */
export default function ForgotPassword() {
  const { message } = App.useApp()
  const [loading, setLoading] = useState(false)
  const [sent, setSent] = useState(false)

  const onFinish = async (values: { email: string }) => {
    setLoading(true)
    try {
      await api.post('/auth/forgot-password', values)
      setSent(true)
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '提交失败，请稍后重试')
    } finally {
      setLoading(false)
    }
  }

  if (sent) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-page px-4">
        <Card className="w-[420px] rounded-card">
          <Result
            status="success"
            title="申请已提交"
            subTitle="如果该邮箱已注册，密码重置邮件将发送至您的邮箱。请在 30 分钟内完成重置。"
            extra={
              <Button type="primary" href="/login">
                返回登录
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
          <h1 className="text-[17px] font-semibold text-gray-900">找回密码</h1>
          <p className="mt-1 text-[13px] text-gray-500">输入注册邮箱，我们将发送密码重置邮件</p>
        </div>
        <Form layout="vertical" onFinish={onFinish}>
          <Form.Item
            label="邮箱"
            name="email"
            rules={[{ required: true, message: '请输入邮箱' }, { type: 'email', message: '邮箱格式不正确' }]}
          >
            <Input placeholder="you@company.com" autoComplete="email" maxLength={255} />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={loading}>
            发送重置邮件
          </Button>
        </Form>
        <div className="mt-4 text-center text-[13px] text-gray-500">
          想起密码了？<Link to="/login" className="text-primary">返回登录</Link>
        </div>
      </Card>
    </div>
  )
}
