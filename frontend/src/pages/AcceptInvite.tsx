import { useEffect, useMemo, useState } from 'react'
import { Alert, App, Button, Card, Form, Input, Result, Skeleton, Tag } from 'antd'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'

interface PreviewResponse {
  email: string
  tenant_name: string | null
  role_name: string | null
  department_name: string | null
  status: 'pending' | 'accepted' | 'revoked'
  expired: boolean
  expires_at: string
  existing_user: boolean
}

interface AcceptResponse {
  access_token: string
  workspace: { tenant_id: number; tenant_name: string; membership_id: number; display_name: string }
}

/** 邀请接受页：展示邀请信息并完成接受，成功后直接进入企业工作区。 */
export default function AcceptInvite() {
  const { message } = App.useApp()
  const navigate = useNavigate()
  const setSession = useAuthStore((s) => s.setSession)
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [submitting, setSubmitting] = useState(false)
  const [accepted, setAccepted] = useState(false)
  const [form] = Form.useForm<{ password: string; display_name?: string }>()

  const [preview, setPreview] = useState<PreviewResponse | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [previewLoading, setPreviewLoading] = useState(!!token)

  useEffect(() => {
    if (!token) {
      setPreviewError('邀请链接缺少凭证参数')
      setPreviewLoading(false)
      return
    }
    // 预览接口按 token 查询邀请信息（token 即凭证，不额外落日志）
    api
      .get<PreviewResponse>('/auth/invitations/preview', { params: { token } })
      .then((resp) => setPreview(resp.data))
      .catch((err) => {
        setPreviewError(err.response?.data?.message ?? '邀请链接无效或已过期')
      })
      .finally(() => setPreviewLoading(false))
  }, [token])

  const blockedState = useMemo(() => {
    if (!preview) return null
    if (preview.status === 'accepted') return '该邀请已被使用。'
    if (preview.status === 'revoked') return '该邀请已被撤销。'
    if (preview.expired) return '该邀请已过期，请联系管理员重新发送邀请。'
    return null
  }, [preview])

  const accept = async (values: { password?: string; display_name?: string }) => {
    setSubmitting(true)
    try {
      const resp = await api.post<AcceptResponse>('/auth/invitations/accept', {
        token,
        password: values.password || undefined,
        display_name: values.display_name || undefined,
      })
      setSession(resp.data.access_token, resp.data.workspace)
      setAccepted(true)
      message.success(`欢迎加入 ${resp.data.workspace.tenant_name}`)
      setTimeout(() => navigate('/'), 1200)
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '接受邀请失败')
    } finally {
      setSubmitting(false)
    }
  }

  if (!token || previewLoading) {
    return (
      <CenterCard>
        <Skeleton active paragraph={{ rows: 3 }} />
      </CenterCard>
    )
  }

  if (previewError) {
    return (
      <CenterCard>
        <Result
          status="error"
          title="无法接受邀请"
          subTitle={previewError}
          extra={<Button type="primary" href="/login">前往登录</Button>}
        />
      </CenterCard>
    )
  }

  if (blockedState) {
    return (
      <CenterCard>
        <Result
          status="warning"
          title="邀请不可用"
          subTitle={blockedState}
          extra={<Button type="primary" href="/login">前往登录</Button>}
        />
      </CenterCard>
    )
  }

  if (accepted) {
    return (
      <CenterCard>
        <Result
          status="success"
          title="已加入企业"
          subTitle="正在进入企业工作区…"
        />
      </CenterCard>
    )
  }

  return (
    <CenterCard>
      <div className="mb-6 text-center">
        <div className="mx-auto mb-3 h-10 w-10 rounded bg-primary" />
        <h1 className="text-[17px] font-semibold text-gray-900">接受企业邀请</h1>
        <p className="mt-1 text-[13px] text-gray-500">
          你被邀请加入 <span className="font-medium text-gray-900">{preview!.tenant_name ?? '企业'}</span>
        </p>
      </div>

      <div className="mb-5 space-y-2 rounded-lg border border-stroke bg-white px-4 py-3 text-[13px]">
        <Row label="邀请邮箱" value={preview!.email} />
        {preview!.role_name && <Row label="授予角色" value={preview!.role_name} />}
        {preview!.department_name && <Row label="所在部门" value={preview!.department_name} />}
        <Row
          label="有效期至"
          value={new Date(preview!.expires_at).toLocaleString('zh-CN', { hour12: false })}
        />
        <div className="flex items-center justify-between">
          <span className="text-gray-500">账号状态</span>
          {preview!.existing_user ? (
            <Tag color="blue">已有账号，直接接受</Tag>
          ) : (
            <Tag color="orange">新账号，需设置密码</Tag>
          )}
        </div>
      </div>

      <Form layout="vertical" form={form} onFinish={accept}>
        {preview!.existing_user ? (
          <Alert
            className="mb-4"
            type="info"
            showIcon
            message={`该邮箱已有平台账号，接受邀请后将使用原密码登录并加入 ${preview!.tenant_name ?? '企业'}。`}
          />
        ) : (
          <>
            <Form.Item
              label="设置登录密码"
              name="password"
              rules={[
                { required: true, message: '请设置登录密码' },
                { min: 8, max: 64, message: '密码长度 8-64 位' },
              ]}
            >
              <Input.Password placeholder="至少 8 位" autoComplete="new-password" />
            </Form.Item>
            <Form.Item
              label="确认密码"
              name="confirm"
              dependencies={['password']}
              rules={[
                { required: true, message: '请再次输入密码' },
                ({ getFieldValue }) => ({
                  validator(_, value) {
                    if (!value || getFieldValue('password') === value) return Promise.resolve()
                    return Promise.reject(new Error('两次输入的密码不一致'))
                  },
                }),
              ]}
            >
              <Input.Password placeholder="再次输入密码" autoComplete="new-password" />
            </Form.Item>
          </>
        )}
        {!preview!.existing_user && (
          <Form.Item label="显示名（可选）" name="display_name">
            <Input placeholder="企业内显示的名称" maxLength={64} />
          </Form.Item>
        )}
        <Button type="primary" htmlType="submit" block loading={submitting}>
          接受邀请并进入企业
        </Button>
      </Form>

      <div className="mt-4 text-center text-[13px] text-gray-500">
        已有账号？<Link to="/login" className="text-primary">直接登录</Link>
      </div>
    </CenterCard>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-gray-500">{label}</span>
      <span className="font-medium text-gray-900">{value}</span>
    </div>
  )
}

function CenterCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-page px-4 py-10">
      <Card className="w-[440px] rounded-card">{children}</Card>
    </div>
  )
}
