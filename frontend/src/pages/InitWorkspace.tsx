import { Alert, Button, Card, Form, Input, App, Steps } from 'antd'
import { Link, useNavigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { useSystemConfig } from '@/lib/useSystemConfig'

/** 私有化部署初始化向导：创建默认企业与管理员（仅 Private 模式）。 */
export default function InitWorkspace() {
  const { message } = App.useApp()
  const navigate = useNavigate()
  const setSession = useAuthStore((s) => s.setSession)
  const [loading, setLoading] = useState(false)
  const { data: config } = useSystemConfig()

  return (
    <div className="flex h-full items-center justify-center bg-page">
      <Card className="w-[460px] rounded-card">
        <div className="mb-6 flex flex-col items-center gap-3">
          <div className="h-10 w-10 rounded bg-primary" />
          <span className="text-[17px] font-semibold text-gray-900">实例初始化</span>
          <Steps size="small" current={0} items={[{ title: '创建企业' }, { title: '开始使用' }]} className="w-64" />
        </div>
        <InitForm
          loading={loading}
          setLoading={setLoading}
          config={config}
          onDone={(token, workspace) => {
            setSession(token, workspace)
            message.success('初始化完成')
            navigate('/')
          }}
          onError={(msg) => message.error(msg)}
        />
        <div className="mt-4 text-center text-[13px] text-gray-500">
          <Link to="/login" className="text-primary">返回登录</Link>
        </div>
      </Card>
    </div>
  )
}

function InitForm({
  loading,
  setLoading,
  config,
  onDone,
  onError,
}: {
  loading: boolean
  setLoading: (v: boolean) => void
  config?: import('@/lib/useSystemConfig').SystemConfig
  onDone: (token: string, workspace: import('@/stores/auth').Workspace) => void
  onError: (msg: string) => void
}) {
  const [status, setStatus] = useState<'checking' | 'ready' | 'done' | 'na'>('checking')

  useEffect(() => {
    if (!config) return
    if (!config.requires_init_wizard) {
      setStatus('na')
      return
    }
    api
      .get('/system/init-status')
      .then((r) => setStatus(r.data.initialized ? 'done' : 'ready'))
      .catch(() => setStatus('na'))
  }, [config])

  if (status === 'checking') return null
  if (status === 'na') return <Alert type="info" showIcon message="当前实例无需初始化" />
  if (status === 'done')
    return <Alert type="success" showIcon message="实例已完成初始化" description="请直接登录系统。" />

  const onFinish = async (values: any) => {
    setLoading(true)
    try {
      const resp = await api.post('/system/init', values)
      onDone(resp.data.access_token, resp.data.workspace)
    } catch (err: any) {
      onError(err.response?.data?.message ?? '初始化失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Form layout="vertical" onFinish={onFinish}>
      <Alert
        type="info"
        showIcon
        className="mb-4"
        message="首次部署初始化"
        description="创建默认企业租户与系统管理员。完成后公开注册将保持关闭。"
      />
      <Form.Item label="企业名称" name="company_name" rules={[{ required: true, message: '请输入企业名称' }, { min: 2, message: '至少 2 个字符' }]}>
        <Input placeholder="例如：星云科技有限公司" />
      </Form.Item>
      <Form.Item label="管理员邮箱" name="admin_email" rules={[{ required: true, message: '请输入邮箱' }, { type: 'email', message: '邮箱格式不正确' }]}>
        <Input placeholder="admin@company.com" autoComplete="email" />
      </Form.Item>
      <Form.Item label="管理员密码" name="admin_password" rules={[{ required: true, message: '请输入密码' }, { min: 8, message: '至少 8 位' }]}>
        <Input.Password placeholder="至少 8 位" autoComplete="new-password" />
      </Form.Item>
      <Button type="primary" htmlType="submit" block loading={loading}>
        完成初始化
      </Button>
    </Form>
  )
}
