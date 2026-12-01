import type { Config } from 'tailwindcss'

/**
 * 设计 token（与 AntD ConfigProvider token 保持一致）：
 * 主色 indigo-600 #4F46E5；页面背景 #F8F9FB；内容区白；边框 #E5E7EB
 */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        primary: {
          DEFAULT: '#4F46E5',
          50: '#EEF2FF',
          100: '#E0E7FF',
          600: '#4F46E5',
          700: '#4338CA',
        },
        page: '#F8F9FB',
        stroke: '#E5E7EB',
      },
      borderRadius: {
        DEFAULT: '6px',
        card: '8px',
      },
    },
  },
  plugins: [],
} satisfies Config
