# VoiceText AI

**VoiceText AI** is an online-only, AI-powered multilingual Speech-to-Text SaaS web application built with **React + Vite** (pure CSS3) and **FastAPI** (Python 3), backed by **PostgreSQL** and the **Google Gemini API (`google-genai`)**.

---

## Project Structure

```
VoiceTextAI/
├── backend/              # FastAPI app, Gemini services, SQLAlchemy models, Alembic, security, pytest
├── frontend/             # React + Vite SPA, modular pure CSS3, Vitest suite, vercel.json
├── uploads/              # Temporary audio staging directory (auto-cleaned after processing)
├── outputs/              # Temporary export directory
├── render.yaml           # Render Blueprint (FastAPI Web Service + Render PostgreSQL)
├── README.md
└── .gitignore
```

---

## Local Development Setup

### 1. Backend (FastAPI + PostgreSQL + Google Gemini)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Edit backend/.env with DATABASE_URL, SECRET_KEY, GEMINI_API_KEY, GEMINI_TRANSCRIBE_MODEL, and GEMINI_MODEL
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

```powershell
git add .
git commit -m "VoiceText AI Gemini release"
git remote add origin https://github.com/<your-username>/voicetext-ai.git
git branch -M main
git push -u origin main
```

### Step 2: Deploy Backend & PostgreSQL on Render

1. Open the Render Dashboard and select **New -> Blueprint** (uses `render.yaml`), OR create a **PostgreSQL** database + **Web Service** (`Root Directory: backend`):
   - **Python Version**: `3.12.11` (enforced via `.python-version` and `PYTHON_VERSION=3.12.11`)
   - **Build Command**:
     `pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-voice.txt && python verify_voice_deps.py --prefetch-model`
   - **Start Command**: `alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/api/health` (and deep component diagnostics at `/api/health/readiness`)
   - **Instance Sizing**: Standard Plan (minimum **2 GB RAM**) recommended when SpeechBrain ECAPA-TDNN + CPU PyTorch inference is enabled.
2. Configure Render environment variables:
   - `PYTHON_VERSION=3.12.11`
   - `APP_ENV=production`
   - `DEBUG=false`
   - `SECRET_KEY=<strong-random-64-char-secret>`
   - `VOICE_EMBEDDING_KEY=<strong-random-64-char-secret-for-voiceprints>` *(Required in production; never silently falls back to SECRET_KEY)*
   - `DATABASE_URL=<Render PostgreSQL Internal Connection String>`
   - `GEMINI_API_KEY=<your-google-gemini-api-key>`
   - `GEMINI_API_VERSION=v1beta`
   - `GEMINI_TRANSCRIBE_MODEL=gemini-3.5-transcribe`
   - `GEMINI_MODEL=gemini-3.8-flash`
   - `GEMINI_TIMEOUT_SECONDS=120`
   - `MAX_DIARIZATION_DURATION_SECONDS=900` *(15-minute limit for multi-speaker diarization and word timestamps with `gemini-3.5-transcribe`)*
   - `SPEECHBRAIN_MODEL_SOURCE=speechbrain/spkrec-ecapa-voxceleb`
   - `SPEECHBRAIN_SAVEDIR=pretrained_models/spkrec-ecapa-voxceleb`
   - `VOICE_MATCH_THRESHOLD=0.68`
   - `VOICE_UNCERTAIN_THRESHOLD=0.56`
   - `CORS_ORIGINS=https://voice-text-ai-smym.onrender.com`

### Step 3: Deploy Frontend on Render Static Site (or Vercel)

1. Import the GitHub repository on Render as a **Static Site** (`Root Directory: frontend`, `Build Command: npm install && npm run build`, `Publish Directory: dist`) or use `render.yaml`.
2. Add a Render **Redirects/Rewrites** rule so client-side React routes work directly on refresh:
   - Source: `/*`, Destination: `/index.html`, Action: `Rewrite`.
3. Set Frontend environment variable:
   - `VITE_API_BASE_URL=https://voice-text-ai-dh6i.onrender.com` (also preconfigured in `frontend/.env.production`).
4. Verify after deploy:
   - `GET https://voice-text-ai-dh6i.onrender.com/api/health` and `/api/health/readiness` return `200` (`voice_model_cache_ready: true`, `voice_identification_ready: true`).
   - Open `https://voice-text-ai-smym.onrender.com/consultations` directly (returns `200`, not `404`), sign in, enroll 10–15s doctor speech, and run consultation workflows.

---

## Security & Architecture Guarantees

- **Online-Only AI**: Powered strictly by Google Gemini via `google-genai`; no local Whisper, Faster-Whisper, or offline speech recognition engines.
- **Secret Isolation**: `GEMINI_API_KEY` and `SECRET_KEY` live exclusively in backend environment variables.
- **Zero Raw Audio Retention**: Uploaded/recorded audio clips are staged under randomized UUID names and deleted immediately after processing (including temporary Gemini Files API cleanups).
- **User Authorization**: All history, dashboard, and export routes enforce JWT verification and per-user ownership checks.
