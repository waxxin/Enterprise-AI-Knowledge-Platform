import axios from 'axios'

/**
 * 统一 API 客户端。
 * 后端统一错误结构为 { code, message, details }，在此转换成异常抛出。
 * 认证 Token 注入与 401 处理在阶段三实现。
 */
export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? '/api',
  timeout: 30000,
})

export interface ApiError {
  code: string
  message: string
  details?: unknown
}

api.interceptors.response.use(
  (resp) => resp,
  (error) => {
    const data = error.response?.data as ApiError | undefined
    if (data?.code) {
      error.message = data.message
    }
    return Promise.reject(error)
  },
)
