import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 产物由 FastAPI 挂在根路径（一个服务、一个端口），所以 base 是 '/'。
// 开发期 /api 反代到 8000，代码里不用区分环境。
export default defineConfig({
  plugins: [react()],
  base: '/',
  build: { outDir: 'dist', assetsDir: 'assets', sourcemap: false },
  server: {
    port: 5173,
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
  },
})
