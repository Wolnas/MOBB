import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// El proxy evita problemas de CORS en desarrollo: el frontend llama a rutas
// relativas (/api/...) y Vite las reenvía al backend FastAPI en :8000.
// La API igual declara CORS para localhost:5173 (ver mob/main.py), por si se
// prefiere apuntar directo.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (ruta) => ruta.replace(/^\/api/, ''),
      },
    },
  },
})
