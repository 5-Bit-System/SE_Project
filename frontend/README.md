# Sổ học tập — Separated React Frontend (React 19 + TypeScript + Vite)

Frontend độc lập chạy tách biệt hoàn toàn trên server/origin riêng (`http://127.0.0.1:5173`), giao tiếp với FastAPI backend (`http://127.0.0.1:8000`) qua CORS + `credentials: 'include'` + `X-CSRF-Token`.

Thư mục `app/static/` cũ vẫn được giữ nguyên để đối chiếu song song 2 phiên bản.

## Chạy song song 2 server (Development)

### 1. Chạy Backend FastAPI (port `8000`)

Đảm bảo `.env.auth` (hoặc biến môi trường) cho phép origin của frontend:

```bash
CORS_ALLOWED_ORIGINS=http://127.0.0.1:5173,http://localhost:5173 \
  uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Chạy Frontend React + Vite (port `5173`)

```bash
cd frontend
cp .env.example .env   # mặc định VITE_API_BASE_URL=http://127.0.0.1:8000
npm install
npm run dev
```

Mở trình duyệt tại:
- **React Frontend mới:** `http://127.0.0.1:5173`
- **Giao diện Vanilla cũ (để đối chiếu):** `http://127.0.0.1:8000`

## Production Cross-Origin Deployment

- Đặt `VITE_API_BASE_URL=https://api.example.com` khi build (`npm run build`).
- Trên FastAPI backend:
  - `PUBLIC_BASE_URL=https://api.example.com`
  - `AUTH_ALLOWED_ORIGINS=https://api.example.com,https://app.example.com`
  - Nếu FE và BE khác site (cross-site), đặt thêm `AUTH_COOKIE_SAMESITE=none` (yêu cầu HTTPS).

## Scripts

- `npm run dev` — Chạy dev server trên `127.0.0.1:5173`
- `npm run typecheck` — Kiểm tra TypeScript (`tsc --noEmit`)
- `npm run test` — Chạy Vitest unit & component tests
- `npm run build` — Build production bundle ra `frontend/dist/`
