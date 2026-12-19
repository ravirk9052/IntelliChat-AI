# IntelliChat AI

Full-stack AI portfolio application built with React 18, TypeScript, Vite, Tailwind CSS, Redux Toolkit, Python FastAPI, PostgreSQL, ChromaDB, and Google Gemini.

## Current Status: Phase 5 ? PDF Retrieval-Augmented Generation

Implemented phases:
- React 18 + TypeScript + Vite + Tailwind CSS + Redux Toolkit frontend (`frontend/`)
- FastAPI backend (`backend/`) with PostgreSQL persistence, JWT authentication and multi-session chat
- Gemini streaming with context-aware memory, sliding-window history, token counting and persisted conversation summaries
- PDF upload, validation, page-aware PyMuPDF extraction, overlapping text chunks and per-chat document management
- Gemini text embeddings stored in the existing persistent ChromaDB service, with user/session scoped retrieval
- Opt-in document context in chat, untrusted evidence instructions, SSE citations and PDF page references

Memory is scoped to each chat. For document-mode prompts, the combined system instructions, summary, recent messages, user question and selected evidence are counted together. Lower-ranked document chunks are removed before older conversation messages; requests that still exceed the configured budget are rejected. When retrieval has no usable evidence, the application returns an explicit no-evidence response.

Configure `GEMINI_API_KEY`, `GEMINI_MODEL`, and `GEMINI_EMBEDDING_MODEL` in `backend/.env`. The embedding model defaults to `gemini-embedding-001`. PDF and retrieval settings include `MAX_PDF_SIZE_MB`, `PDF_CHUNK_SIZE`, `PDF_CHUNK_OVERLAP`, `RAG_TOP_K`, and `RAG_MIN_RELEVANCE`.

---

## Prerequisites

- **Docker** & **Docker Compose**
- **Python 3.11+**
- **Node.js 20+** & **npm**

---

## Setup Instructions

### 1. Start PostgreSQL and ChromaDB (Docker Compose)

From the project root:

```powershell
Copy-Item .env.example .env
docker compose up -d
```

Services exposed locally:
- **PostgreSQL**: `localhost:5432`
- **ChromaDB**: `localhost:8001` (mapped from container port `8000` to avoid conflicting with FastAPI)

### 2. Backend Setup (FastAPI)

```powershell
cd backend
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Verify the backend health endpoints:
- `http://localhost:8000/health`
- `http://localhost:8000/api/v1/health`
- `http://localhost:8000/docs` (Swagger UI)

Run backend tests:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```

### 3. Frontend Setup (React + Vite + Tailwind + Redux Toolkit)

In a second terminal:

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173` in your browser to register or log in and use multi-session streaming chat. Configure `GEMINI_API_KEY` in `backend/.env`; keys are used only by the backend.

Verify TypeScript and production build:

```powershell
cd frontend
npm run build
```
