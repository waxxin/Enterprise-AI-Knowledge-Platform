import { useMemo, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Result,
  Segmented,
  Select,
  Skeleton,
  Space,
  Switch,
  Table,
  Tag,
  Tooltip,
} from 'antd'
import {
  ApiOutlined,
  DatabaseOutlined,
  DeleteOutlined,
  EditOutlined,
  ExperimentOutlined,
  PlusOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import {
  useCallApi,
  useCreateDataSource,
  useDataSources,
  useDeleteDataSource,
  useQueryDatabase,
  useTestDataSource,
  useUpdateDataSource,
  type DataSourceItem,
  type QueryResult,
} from '@/lib/datasources'

const TYPE_LABEL: Record<string, string> = { database: '数据库', api: 'API' }
const DIALECT_OPTIONS = [
  { label: 'PostgreSQL', value: 'postgresql' },
  { label: 'MySQL', value: 'mysql' },
  { label: 'SQLite（本地演示）', value: 'sqlite' },
]

/** 知识源管理页：数据库（只读查询）与 API（SSRF 防护）接入、测试、试用。 */
export default function SourcesPage() {
  const { message } = App.useApp()
  const { data, isLoading, isError, error, refetch } = useDataSources()
  const createDs = useCreateDataSource()
  const updateDs = useUpdateDataSource()
  const deleteDs = useDeleteDataSource()
  const testDs = useTestDataSource()

  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<DataSourceItem | null>(null)
  const [form] = Form.useForm()
  const dsType = Form.useWatch('type', form) as 'database' | 'api' | undefined
  const dialect = Form.useWatch(['config', 'dialect'], form)
  const authType = Form.useWatch(['secrets', 'auth_type'], form)

  const [trial, setTrial] = useState<DataSourceItem | null>(null)

  const openCreate = () => {
    setEditing(null)
    form.resetFields()
    form.setFieldsValue({ type: 'database', config: { dialect: 'sqlite' }, secrets: { auth_type: 'none' } })
    setOpen(true)
  }

  const openEdit = (ds: DataSourceItem) => {
    setEditing(ds)
    form.resetFields()
    form.setFieldsValue({
      name: ds.name,
      type: ds.type,
      description: ds.description,
      config: { ...ds.config },
      secrets: { auth_type: ds.credential_set.auth_type },
    })
    setOpen(true)
  }

  const submit = async () => {
    const values = await form.validateFields()
    const payload: Record<string, unknown> = {
      name: values.name,
      type: editing?.type ?? values.type,
      description: values.description ?? '',
      config: values.config ?? {},
      secrets: Object.fromEntries(
        Object.entries(values.secrets ?? {}).filter(([, v]) => v !== undefined && v !== ''),
      ),
    }
    try {
      if (editing) {
        await updateDs.mutateAsync({ id: editing.id, payload })
        message.success('已保存')
      } else {
        await createDs.mutateAsync(payload)
        message.success('已创建')
      }
      setOpen(false)
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '保存失败')
    }
  }

  const columns: ColumnsType<DataSourceItem> = [
    {
      title: '名称',
      dataIndex: 'name',
      render: (name: string, record) => (
        <div>
          <div className="text-gray-900">{name}</div>
          <div className="text-[12px] text-gray-400">{record.description || '无描述'}</div>
        </div>
      ),
    },
    {
      title: '类型',
      dataIndex: 'type',
      width: 110,
      render: (t: string) =>
        t === 'database' ? (
          <Tag icon={<DatabaseOutlined />} color="blue">
            数据库
          </Tag>
        ) : (
          <Tag icon={<ApiOutlined />} color="purple">
            API
          </Tag>
        ),
    },
    { title: '状态', dataIndex: 'status', width: 90, render: (s: string) => (s === 'active' ? '启用' : '停用') },
    {
      title: '最近测试',
      width: 190,
      render: (_, record) => {
        if (!record.last_test_at) return <span className="text-gray-400">未测试</span>
        return record.last_test_ok ? (
          <Tag color="success">成功 · {record.last_test_at}</Tag>
        ) : (
          <Tooltip title={record.last_test_error}>
            <Tag color="error">失败 · {record.last_test_at}</Tag>
          </Tooltip>
        )
      },
    },
    {
      title: 'Agent 工具',
      dataIndex: 'agent_enabled',
      width: 110,
      render: (enabled: boolean, record) => (
        <Tooltip title={enabled ? '已开放给 Agent 调用' : '默认关闭，开启后 Agent 可调用'}>
          <Switch
            size="small"
            checked={enabled}
            loading={updateDs.isPending && updateDs.variables?.id === record.id}
            onChange={async (checked) => {
              try {
                await updateDs.mutateAsync({
                  id: record.id,
                  payload: { agent_enabled: checked },
                })
                message.success(checked ? '已开放给 Agent' : '已关闭')
              } catch (err: any) {
                message.error(err.response?.data?.message ?? '操作失败')
              }
            }}
          />
        </Tooltip>
      ),
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      width: 160,
      render: (v: string) => dayjs(v).format('YYYY-MM-DD HH:mm'),
    },
    {
      title: '操作',
      width: 250,
      render: (_, record) => (
        <Space size={0}>
          <Button
            type="link"
            size="small"
            icon={<ExperimentOutlined />}
            loading={testDs.isPending && testDs.variables === record.id}
            onClick={async () => {
              try {
                await testDs.mutateAsync(record.id)
                message.success('连接成功')
              } catch (err: any) {
                message.error(err.response?.data?.message ?? '连接失败')
              }
            }}
          >
            测试
          </Button>
          <Button type="link" size="small" icon={<ThunderboltOutlined />} onClick={() => setTrial(record)}>
            试用
          </Button>
          <Button type="link" size="small" icon={<EditOutlined />} onClick={() => openEdit(record)}>
            编辑
          </Button>
          <Popconfirm
            title="删除知识源"
            description="将同时删除执行记录，确定删除？"
            onConfirm={async () => {
              await deleteDs.mutateAsync(record.id)
              message.success('已删除')
            }}
          >
            <Button type="link" size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  if (isLoading) return <Skeleton active paragraph={{ rows: 6 }} />
  if (isError) {
    const status = (error as any)?.response?.status
    if (status === 403) {
      return <Result status="403" title="无访问权限" subTitle="知识源管理需要「数据源」相关权限，请联系企业管理员。" />
    }
    return <Alert type="error" showIcon message="加载失败" action={<Button onClick={() => refetch()}>重试</Button>} />
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">知识源</h1>
          <p className="mt-1 text-[13px] text-gray-500">
            接入数据库（只读查询）与 API 接口，执行过程受超时、行数上限、字段脱敏与 SSRF 防护约束
          </p>
        </div>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          新建知识源
        </Button>
      </div>

      <Alert
        type="info"
        showIcon
        message="安全说明"
        description="数据库仅允许 SELECT 单语句查询（只读事务 + 语句超时 + 100 行上限 + 敏感字段自动脱敏）；API 出站请求禁止私有网段并逐跳校验重定向；凭证加密存储，界面仅显示掩码。"
      />

      <Card size="small" styles={{ body: { padding: 0 } }}>
        {data && data.length === 0 ? (
          <Empty className="py-12" description="还没有知识源">
            <Button type="primary" onClick={openCreate}>
              创建第一个知识源
            </Button>
          </Empty>
        ) : (
          <Table rowKey="id" columns={columns} dataSource={data} pagination={{ pageSize: 10, hideOnSinglePage: true }} />
        )}
      </Card>

      <Modal
        title={editing ? '编辑知识源' : '新建知识源'}
        open={open}
        width={640}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={createDs.isPending || updateDs.isPending}
        destroyOnClose
      >
        <Form form={form} layout="vertical" className="mt-4">
          <div className="grid grid-cols-2 gap-4">
            <Form.Item label="名称" name="name" rules={[{ required: true, message: '请输入名称' }]}>
              <Input placeholder="例如：HR 员工数据库" maxLength={128} />
            </Form.Item>
            <Form.Item label="类型" name="type" rules={[{ required: true }]}>
              <Segmented
                disabled={!!editing}
                options={[
                  { label: '数据库', value: 'database', icon: <DatabaseOutlined /> },
                  { label: 'API', value: 'api', icon: <ApiOutlined /> },
                ]}
              />
            </Form.Item>
          </div>
          <Form.Item label="描述" name="description">
            <Input placeholder="用途说明" maxLength={512} />
          </Form.Item>

          {dsType === 'database' || (editing && editing.type === 'database') ? (
            <>
              <Form.Item label="数据库类型" name={['config', 'dialect']} rules={[{ required: true }]}>
                <Select options={DIALECT_OPTIONS} />
              </Form.Item>
              {dialect === 'sqlite' || (editing?.config?.dialect === 'sqlite' && !dialect) ? (
                <Form.Item
                  label="SQLite 文件名"
                  name={['config', 'path']}
                  rules={[{ required: true, message: '请输入 datasources 目录下的文件名' }]}
                  extra="仅允许服务端 datasources 目录内的文件，禁止路径穿越"
                >
                  <Input placeholder="emp_demo.db" />
                </Form.Item>
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-4">
                    <Form.Item label="主机" name={['config', 'host']} rules={[{ required: true }]}>
                      <Input placeholder="db.internal" />
                    </Form.Item>
                    <Form.Item label="端口" name={['config', 'port']}>
                      <InputNumber min={1} max={65535} className="w-full" placeholder="5432" />
                    </Form.Item>
                  </div>
                  <div className="grid grid-cols-2 gap-4">
                    <Form.Item label="数据库名" name={['config', 'database']} rules={[{ required: true }]}>
                      <Input />
                    </Form.Item>
                    <Form.Item label="用户名" name={['config', 'username']} rules={[{ required: true }]}>
                      <Input autoComplete="off" />
                    </Form.Item>
                  </div>
                  <Form.Item
                    label="密码"
                    name={['secrets', 'password']}
                    extra={editing ? '留空表示不修改' : '加密存储，接口仅返回是否已配置'}
                  >
                    <Input.Password autoComplete="new-password" />
                  </Form.Item>
                </>
              )}
              <Form.Item
                label="额外脱敏字段"
                name={['config', 'mask_columns']}
                extra="默认已覆盖邮箱/手机号/证件/银行卡/薪资/地址等，可补充列名（逗号分隔）"
                getValueFromEvent={(e) =>
                  typeof e?.target?.value === 'string'
                    ? e.target.value.split(',').map((s: string) => s.trim()).filter(Boolean)
                    : e
                }
                getValueProps={(v) => ({ value: Array.isArray(v) ? v.join(',') : v ?? '' })}
              >
                <Input placeholder="例如：employee_no, health_note" />
              </Form.Item>
            </>
          ) : (
            <>
              <Form.Item
                label="Base URL"
                name={['config', 'base_url']}
                rules={[{ required: true, message: '请输入 https:// 开头的地址' }]}
                extra="禁止私有网段/本机地址，出站请求会做 SSRF 校验"
              >
                <Input placeholder="https://api.example.com" />
              </Form.Item>
              <div className="grid grid-cols-3 gap-4">
                <Form.Item label="方法" name={['config', 'method']} initialValue="GET">
                  <Select options={[{ value: 'GET' }, { value: 'POST' }]} />
                </Form.Item>
                <Form.Item label="超时（秒）" name={['config', 'timeout']}>
                  <InputNumber min={1} max={60} className="w-full" placeholder="10" />
                </Form.Item>
                <Form.Item label="失败重试" name={['config', 'retries']} extra="0-3 次">
                  <InputNumber min={0} max={3} className="w-full" placeholder="0" />
                </Form.Item>
              </div>
              <Form.Item label="鉴权方式" name={['secrets', 'auth_type']} initialValue="none">
                <Select
                  options={[
                    { label: '无', value: 'none' },
                    { label: 'Bearer Token', value: 'bearer' },
                    { label: '自定义 Header', value: 'header' },
                  ]}
                />
              </Form.Item>
              {authType === 'bearer' && (
                <Form.Item
                  label="Token"
                  name={['secrets', 'token']}
                  extra={editing ? '留空表示不修改（当前已配置）' : '加密存储'}
                >
                  <Input.Password autoComplete="new-password" />
                </Form.Item>
              )}
              {authType === 'header' && (
                <div className="grid grid-cols-2 gap-4">
                  <Form.Item label="Header 名称" name={['secrets', 'header_name']} rules={[{ required: true }]}>
                    <Input placeholder="X-API-Key" />
                  </Form.Item>
                  <Form.Item label="Header 值" name={['secrets', 'header_value']}>
                    <Input.Password autoComplete="new-password" />
                  </Form.Item>
                </div>
              )}
            </>
          )}
        </Form>
      </Modal>

      <TrialDrawer ds={trial} onClose={() => setTrial(null)} />
    </div>
  )
}

function TrialDrawer({ ds, onClose }: { ds: DataSourceItem | null; onClose: () => void }) {
  const { message } = App.useApp()
  const queryDb = useQueryDatabase()
  const callApi = useCallApi()
  const [sql, setSql] = useState('SELECT 1')
  const [path, setPath] = useState('')
  const [result, setResult] = useState<QueryResult | null>(null)
  const [apiResult, setApiResult] = useState<string>('')

  const columns = useMemo(
    () =>
      (result?.columns ?? []).map((col) => ({
        title: col,
        dataIndex: col,
        key: col,
        ellipsis: true,
        render: (v: any) => (v === null || v === undefined ? <span className="text-gray-300">NULL</span> : String(v)),
      })),
    [result],
  )

  if (!ds) return null

  const run = async () => {
    try {
      if (ds.type === 'database') {
        const data = await queryDb.mutateAsync({ id: ds.id, sql })
        setResult(data)
        setApiResult('')
        message.success(`返回 ${data.row_count} 行，耗时 ${data.duration_ms}ms`)
      } else {
        const data = await callApi.mutateAsync({ id: ds.id, path })
        setApiResult(JSON.stringify(data.data, null, 2))
        setResult(null)
        message.success(`HTTP ${data.status_code}，耗时 ${data.duration_ms}ms`)
      }
    } catch (err: any) {
      message.error(err.response?.data?.message ?? '执行失败')
    }
  }

  return (
    <Drawer
      title={`试用 · ${ds.name}`}
      width={720}
      open={!!ds}
      onClose={onClose}
      extra={
        <Button type="primary" icon={<ThunderboltOutlined />} loading={queryDb.isPending || callApi.isPending} onClick={run}>
          执行
        </Button>
      }
    >
      <Descriptions size="small" column={2} className="mb-4">
        <Descriptions.Item label="类型">{TYPE_LABEL[ds.type]}</Descriptions.Item>
        <Descriptions.Item label="最近测试">
          {ds.last_test_at ? (ds.last_test_ok ? '成功' : '失败') : '未测试'}
        </Descriptions.Item>
      </Descriptions>

      {ds.type === 'database' ? (
        <>
          <Input.TextArea
            value={sql}
            onChange={(e) => setSql(e.target.value)}
            rows={5}
            className="font-mono"
            placeholder="SELECT * FROM your_table LIMIT 10"
          />
          <p className="mt-2 text-[12px] text-gray-400">
            仅允许 SELECT / WITH 单语句；自动追加 100 行上限；敏感字段按列名自动脱敏。
          </p>
          {result && (
            <div className="mt-4">
              <div className="mb-2 flex items-center gap-2 text-[12px] text-gray-500">
                <span>共 {result.row_count} 行</span>
                <span>· {result.duration_ms}ms</span>
                {result.truncated && <Tag color="warning">已截断</Tag>}
                {result.masked_columns.length > 0 && (
                  <Tag color="blue">已脱敏：{result.masked_columns.join(', ')}</Tag>
                )}
              </div>
              <Table
                size="small"
                rowKey={(_, idx) => String(idx)}
                columns={columns as any}
                dataSource={result.rows}
                scroll={{ x: 'max-content' }}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
              />
            </div>
          )}
        </>
      ) : (
        <>
          <Input
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="/v1/weather?city=beijing"
            addonBefore={ds.config.method ?? 'GET'}
          />
          <p className="mt-2 text-[12px] text-gray-400">
            路径以 / 开头，禁止绝对 URL；出站地址逐跳校验，禁止私有网段。
          </p>
          {apiResult && (
            <pre className="mt-4 max-h-[420px] overflow-auto rounded-lg bg-gray-50 p-3 text-[12px] leading-5">
              {apiResult}
            </pre>
          )}
        </>
      )}
    </Drawer>
  )
}
