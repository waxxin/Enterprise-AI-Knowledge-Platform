import { Empty, Result } from 'antd'

interface PlaceholderProps {
  title: string
  phase: string
}

/** 功能占位页：明确标注所属开发阶段，不伪装完成。 */
export default function Placeholder({ title, phase }: PlaceholderProps) {
  return (
    <Result
      status="info"
      title={title}
      subTitle={`该模块将在「${phase}」阶段实现`}
    >
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="敬请期待" />
    </Result>
  )
}
