# VoiceText AI

**VoiceText AI** is an online-only, AI-powered multilingual Speech-to-Text SaaS web application built with **React + Vite** (pure CSS3) and **FastAPI** (Python 3), backed by **PostgreSQL** and the **OpenAI Audio & Chat APIs**.

---

## Project Structure

```
VoiceTextAI/
├── backend/              # FastAPI app, services, SQLAlchemy models, Alembic, security, pytest
├── frontend/             # React + Vite SPA, modular pure CSS3, Vitest suite, vercel.json
├── uploads/              # Temporary audio staging directory (auto-cleaned after processing)
├── outputs/              # Temporary export directory
├── render.yaml           # Render Blueprint (FastAPI Web Service + Render PostgreSQL)
├── README.md
└── .gitignore
```

---

## Local Development Setup

### 1. Backend (FastAPI + PostgreSQL)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Edit backend/.env with DATABASE_URL, SECRET_KEY, and OPENAI_API_KEY
alembic upgrade head
uvicorn main:app --reload --port 8000
```

Run backend tests:
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

### 2. Frontend (React + Vite)

```powershell
cd frontend
npm install
copy .env.example .env
npm run dev
```

Run frontend tests & production build:
```powershell
cd frontend
npm test
npm run build
```

---

## Production Deployment Guide (GitHub + Render + Vercel)

### Step 1: Push to GitHub

1. Initialize and push from `VoiceTextAI/`:
   ```powershell
   git add .
   git commit -m "Initial VoiceText AI production release"
   git remote add origin https://github.com/<your-username>/voicetext-ai.git
   git branch -M main
   git push -u origin main
   ```

### Step 2: Deploy Backend & PostgreSQL on Render

1. Open the Render Dashboard and select **New -> Blueprint** (uses `render.yaml`), OR create a **PostgreSQL** database + **Web Service** (`Root Directory: backend`):
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/api/health`
2. Configure Render environment variables:
   - `APP_ENV=production`
   - `DEBUG=false`
   - `SECRET_KEY=<strong-random-64-char-secret>`
   - `DATABASE_URL=<Render PostgreSQL Internal Connection String>`
   - `OPENAI_API_KEY=<your-openai-api-key>`
   - `CORS_ORIGINS=https://<your-vercel-app>.vercel.app`

### Step 3: Deploy Frontend on Vercel

1. Import the GitHub repository in Vercel with **Root Directory** set to `frontend`.
2. Vercel automatically uses `frontend/vercel.json` for SPA route rewrites and security headers.
3. Set Vercel environment variable:
   - `VITE_API_BASE_URL=https://<your-render-service>.onrender.com`
4. Deploy and verify:
   - `GET https://<your-render-service>.onrender.com/api/health` returns `200` (`online_only: true`, `openai_configured: true`).
   - Open `https://<your-vercel-app>.vercel.app`, register an account, upload an audio file, test live microphone capture, and verify history/export persistence.

---

## Security & Architecture Guarantees

- **Online-Only AI**: No local Whisper, Faster-Whisper, or offline speech recognition engines.
- **Secret Isolation**: `OPENAI_API_KEY` and `SECRET_KEY` live exclusively in backend environment variables.
- **Zero Raw Audio Retention**: Uploaded/recorded audio clips are staged under randomized UUID names and deleted immediately after processing.
- **User Authorization**: All history, dashboard, and export routes enforce JWT verification and per-user ownership checks.
