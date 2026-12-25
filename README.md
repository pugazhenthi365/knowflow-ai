# KnowFlow AI

A knowledge assistant for teams. People upload documents into collections with permissions, ask questions in plain
language, and get answers that link to the exact passage and page they came from.

![A question answered with a clickable source](docs/screenshots/assistant.png)

**Status:** version 1.0.0, feature complete, not deployed yet (no public demo link). Tests run against the deterministic
mock AI provider. The Gemini integration has been used briefly with a real key; its answer quality has not been measured
yet.

## What it does

- **Workspaces and people:** accounts with email verification and password reset, several workspaces per person, email
  invitations, owner, admin and member roles.
- **Collections with permissions:** members see a collection only when they are added as viewer or editor.
- **Documents:** PDF, Word, text and Markdown. A separate worker extracts text, keeps page numbers and sections, splits
  it into passages and stores embeddings. Progress and failures are shown with a plain reason.
- **Assistant:** hybrid search (vectors and full text), answers with citations, private conversation history, follow-up
  questions, and a clear "not enough information" when the documents do not contain the answer.
- **Quality and operations:** ratings with comments, an admin dashboard, a repeatable evaluation, structured logs with
  request IDs, and Prometheus metrics.
- **Demo workspace:** one click creates a private workspace with documents of a fictional company.

| | |
| --- | --- |
| ![Landing page](docs/screenshots/landing.png) Landing page | ![Workspace home](docs/screenshots/home.png) Workspace home |
| ![Document library](docs/screenshots/documents.png) Document library | ![Cited passage](docs/screenshots/cited-passage.png) A citation opens the exact passage |
| ![Collection access](docs/screenshots/collection-access.png) Collection permissions | ![Dashboard](docs/screenshots/dashboard.png) Admin dashboard |

The screenshots were taken with the mock provider, which the app labels as "Demo mode".

## Architecture

```mermaid
flowchart LR
  W["React app<br/>Vercel"] -- "/api, HTTP-only cookie" --> A["FastAPI<br/>Render"]
  A -- "data and jobs in one transaction" --> D[("PostgreSQL + pgvector<br/>Neon")]
  K["Python worker<br/>Render"] -- "claims jobs" --> D
  A -- "question, answer" --> G["Gemini<br/>(provider interface)"]
  K -- "passage embeddings" --> G
```

How a question is answered:

```mermaid
flowchart LR
  Q["Question"] --> S["Vector + full-text search<br/>only in readable collections"]
  S --> F["Rank fusion"] --> E{"Evidence?"}
  E -- no --> N["Not enough information"]
  E -- yes --> G["Gemini with numbered sources"] --> V{"Real citations?"}
  V -- no --> N
  V -- yes --> R["Answer + title, page, excerpt"]
```

### Stack

| Layer | Technology |
| --- | --- |
| Web | React 19, TypeScript, Vite, Tailwind CSS 4, shadcn/ui, TanStack Query |
| API and worker | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2, Alembic |
| Database | PostgreSQL 16 with pgvector: data, sessions, job queue, vectors, full-text index |
| AI | Google Gemini for answers and embeddings, behind a provider interface with a mock for tests |
| Tests | Pytest, Vitest, Testing Library, Playwright, axe-core |
| Hosting | Vercel, Render, Neon, GitHub Actions |

### Key decisions

| Decision | Why |
| --- | --- |
| Permissions are part of the search query | Text a person may not read never leaves the database, so it cannot reach the AI service or an answer. |
| The model's output is treated as untrusted | Only citations of supplied passages survive. Titles, pages and excerpts come from the database, not the model. |
| Rank fusion of two searches | Vectors find meaning, full text finds names and codes. Ranks are combined because the scores are not comparable. |
| PostgreSQL as the queue | Uploading and queuing commit together, so no job is lost and there is no extra service to run. |
| Versioned processing | An outdated or repeated job can never overwrite newer results or create duplicate passages. |
| Every vector stores its model and size | Changing the model never mixes incompatible vectors. |
| The browser only talks to its own origin | The session cookie stays first-party and strict (`HttpOnly`, `Secure`, `__Host-`). |

## Run it locally

**Windows, in one step:** install [uv](https://docs.astral.sh/uv/), Node.js 22 and Docker Desktop, then double-click
`start-knowflow.cmd`. It installs the packages, starts a database in Docker if the one in `apps/api/.env` does not
answer, applies the migrations, starts everything and opens the browser. Without a working Gemini key the app starts in
demo mode. On macOS and Linux, run `uv sync --all-packages && npm install && uv run python scripts/start_local.py`.

**Step by step:**

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), Node.js 22, and PostgreSQL 16 with pgvector. The simplest
database is Docker (`docker run -d --name knowflow-db -p 5432:5432 -e POSTGRES_PASSWORD=postgres pgvector/pgvector:pg16`)
or a free [Neon](https://neon.tech) project, whose connection string goes into both `.env` files.

```bash
uv sync --all-packages
npm install
cp apps/api/.env.example apps/api/.env          # PowerShell: Copy-Item works the same way
cp apps/worker/.env.example apps/worker/.env
docker exec knowflow-db createdb -U postgres knowflow   # skip with Neon
cd apps/api
uv run alembic upgrade head
```

The commands work in Git Bash and PowerShell 7. In Windows PowerShell 5, run the parts around `&&` one after another.

Then choose the AI provider in **both** `.env` files:

- `AI_PROVIDER=mock` works offline. The app shows "Demo mode" and copies sentences from your documents.
- `AI_PROVIDER=gemini` with `GEMINI_API_KEY=...` from [Google AI Studio](https://aistudio.google.com/). Google may use
  content sent on the free tier to improve its products, so do not upload private documents with a free key.

Start three terminals:

```bash
cd apps/api && uv run uvicorn knowflow_api.main:create_app --factory --port 8000
cd apps/worker && uv run python -m knowflow_worker
npm run dev:web        # http://localhost:5173
```

Create an account and choose **Open the demo workspace**. Local emails are written to `.outbox/` as JSON files. Open the
newest one to follow its link. API documentation: http://localhost:8000/api/docs.

**Production:** `render.yaml` describes the API and the worker for Render, and `vercel.json` the web app for Vercel. Put the
address of the API into `vercel.json`, and set the database, Gemini key and email settings on Render. The API refuses to
start with an unsafe production configuration.

## Tests and quality

| Check | Result (mock provider, 25 December 2026) |
| --- | --- |
| API tests | 394 passed |
| Worker tests | 12 passed |
| Web and shared unit tests | 78 passed |
| End-to-end tests, desktop and mobile, with accessibility checks | 50 passed |
| Types and lint | mypy strict, TypeScript and ruff: no errors |
| Evaluation, 28 questions | Recall@6 1.00, MRR 0.98, unanswerable questions refused 5 of 5 |

The evaluation uses a small fictional dataset and the mock provider. It checks the pipeline, not the quality of a real
language model. The command below writes a report with every example.

```bash
createdb knowflow_test && createdb knowflow_e2e      # the tests erase these two databases
uv run ruff check . && uv run mypy
cd apps/api && uv run pytest && cd ../worker && uv run pytest && cd ../..
npm run typecheck && npm test
cd apps/web && npx playwright install chromium && npm run test:e2e

# Evaluation with the configured provider. Add --judge for an extra, model-based grade.
cd apps/api && uv run python -m knowflow_api.evaluation --out evaluation-report
```

## Repository

```
apps/api       FastAPI app: routes, services, rag, ai, documents, storage, jobs, evaluation, migrations
apps/worker    Background worker that runs the jobs
apps/web       React app and Playwright tests
packages/shared  TypeScript types of the API
scripts        Start commands for production and for one computer
docs           Screenshots for this page
```

<details>
<summary>API overview</summary>

All paths start with `/api`. Paths marked with `W` start with `/api/workspaces/{workspace_id}`.

| Area | Endpoints |
| --- | --- |
| Accounts | `/auth/register`, `/login`, `/logout`, `/logout-all`, `/session`, `/csrf`, `/verify-email`, `/password-reset/*`, `/profile`, `/password` |
| Workspaces | `/workspaces`, W `/members`, W `/invitations`, `/invitations` |
| Collections | W `/collections`, `/collections/{id}`, `/collections/{id}/members` |
| Documents | `POST` W `/collections/{id}/documents`, W `/documents`, `/documents/{id}`, `/reprocess`, `/content`, `/passages` |
| Search | `POST` W `/search` with `mode` `hybrid` or `semantic` |
| Assistant | W `/conversations`, `/conversations/{id}`, `/messages`, `/messages/{id}/feedback` |
| Admin | W `/admin/overview`, `/admin/evaluations`, `/feedback` |
| System | `/health`, `/health/ready`, `/metrics`, `/ai/status`, `/demo/workspace` |

Errors always look like this, and every response carries the same ID in `X-Request-ID`:

```json
{ "error": { "code": "DOCUMENT_NOT_FOUND", "message": "Document not found.", "request_id": "3f2c…" } }
```

</details>

## Known limitations

- Scanned PDFs without a text layer cannot be read. There is no OCR.
- Full-text search uses English word forms. Other languages rely on the vector search.
- The similarity threshold for Gemini (0.55) is a starting value and needs tuning with a real key.
- PyMuPDF, used to read PDFs, is licensed under AGPL-3.0. Check this before using the code in a closed product.
