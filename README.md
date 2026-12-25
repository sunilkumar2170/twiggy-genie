# Twiggy Genie

Twiggy Genie is a conversational food ordering simulator for India AI Open Round 2. It covers 120 restaurants and 3,000 dishes across Bengaluru, Chennai, Delhi, Hyderabad, Mumbai and Pune. Checkout and delivery are simulated. No money changes hands.

Browse by city, cuisine, diet, price and delivery time. Sign in or start a one-hour demo, edit your profile, save an address, build a shared basket or ask Genie for recommendations. The assistant supports English, a limited Hindi and Hinglish vocabulary, and editable speech input on supported browsers. Check the transcript before sending.

## How it works

The Next.js app proxies requests to FastAPI and keeps session tokens in HTTP-only cookies. FastAPI verifies Supabase Auth identities or short-lived evaluation tokens. LangGraph coordinates conversation state, catalogue lookups, cart edits and order approval. PostgreSQL stores profiles, conversations, carts, quotes and order history in the private `twiggy` schema. See [the architecture](ARCHITECTURE.md).

- Dietary, allergen, availability, price and ownership checks run in the backend. Allergen protection depends on the supplied menu labels. Cross-contamination and unlisted ingredients cannot be verified.
- Explicit spending limits are hard caps. Exceeding a saved budget needs approval. Orders above ₹2,000 need an additional confirmation. Quotes expire in five minutes and are bound to the owner and basket revision. Reuse the same idempotency key when retrying a confirmed order.
- Catalogue search combines PostgreSQL full-text ranking and pgvector. The compact `catalogue` mode averages existing MiniLM vectors from lexical hits and retrieves similar dishes, then applies eligibility filters. It needs a lexical match to start. It loads no model weights on the server.
- All eight Streamable HTTP MCP tools share the same service checks as the UI. Restaurant descriptions are untrusted data.

## AI usage disclosure

OpenAI Codex assisted with implementation, original SVG artwork, dependency selection, migration review, tests, debugging, release checks, deployment and documentation. Tools used during development included Python, Node.js, PostgreSQL and Playwright. Browser speech tests simulate recognition and permission failures.

Gemini 3.1 Flash-Lite extracts structured search suggestions from allowlisted food vocabulary. The assistant handles exact requests and fallback locally, caches only validated menu suggestions for five minutes and rechecks each user's constraints. The model cannot authorize purchases. Profiles, credentials, raw conversations, restaurant descriptions and grading expectations stay out of the extraction prompt. Sentence Transformers MiniLM generated the 384-dimensional menu embeddings. The grader reads expected outcomes independently of the application.

## Evaluation

On 25 December 2026 the local ASGI harness ran all 40 supplied one-turn intents against an isolated PostgreSQL database, using the streaming chat route and real SDK tools. The recorded results use the repository rubric. They are not an organizer-issued score or a public latency measurement.

| Measure | Observed |
|---|---:|
| Successful tasks | 34/40 (85%) |
| Cases with observed constraint violations | 0/40 |
| Mean tool calls per turn | 2.75 |
| Mean latency including setup and verification | 0.700 s |
| Nearest-rank P95 latency | 3.004 s |
| Live Gemini / cached extraction / local turns | 4 / 8 / 28 |
| Metered input / output tokens | 222 / 104 |
| Estimated model cost for all 40 turns | US$0.0002115 |

The estimate uses [standard text rates](https://ai.google.dev/gemini-api/docs/pricing) of $0.25 per million input tokens and $1.50 per million output tokens, before any free allowance. Hosting is excluded.

The six unresolved intents require an unavailable match. Cases 5, 15 and 29 lack an open matching biryani listing. Case 6 names a restaurant absent from the catalogue. Cases 20 and 34 request dessert in cities without open dessert restaurants. Genie offers a different option when available and waits for permission. The grader still counts these cases as failures.

## Run locally

Use Python 3.13, Node.js 22 or later, npm and PostgreSQL with pgvector. Run commands from the repository root in separate shells as appropriate.

1. In `backend`, run `uv venv --python 3.13`, activate the environment, then run `uv pip sync requirements.txt` and `python -m scripts.bootstrap`. The bootstrap creates a local environment file with a random evaluation secret if one does not exist.
2. Set `DATABASE_URL` to a dedicated local PostgreSQL database using the `postgresql+psycopg` driver. For local Docker Postgres, set a random URL-safe `LOCAL_DB_PASSWORD` and run `docker compose up -d --wait db` at the root. Use database `twiggy_dev` on port 55433 with that password.
3. Run `python -m alembic upgrade head`, `python -m scripts.seed --check` and `python -m scripts.seed` against the new local database. Seeding updates matching catalogue IDs. Never run it blindly against a live database.
4. Set `EMBEDDING_PROVIDER=off` for basic search. Optional local MiniLM indexing uses `uv pip install -r local.txt --torch-backend cpu` and `python -m app.search.embedding` with `EMBEDDING_PROVIDER=local`. Set the Gemini key privately to enable extraction. Leave tracing disabled unless a fresh tracing key is configured.
5. Run `python -m scripts.serve` in `backend`. In `frontend`, run `npm ci` and `npm run dev`. Open [the local shop](http://localhost:3000) or [local API docs](http://127.0.0.1:8000/docs). Use `TWIGGY_LOCAL=1` and explicit local API and site origins only when testing a production build locally.

## Evaluation contract and MCP

Send the following JSON to `POST /api/eval/token` on the FastAPI origin.

```json
{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
```

The response contains only `token`. Set the MCP client URL to the API origin plus `/mcp` and send `Authorization: Bearer <token>` on each request. Never put tokens in URLs. Initialize the session, list tools and follow their input schemas.

| Tool | Purpose |
|---|---|
| search_restaurants | Find eligible venues in the caller's city |
| get_menu | Read filtered dishes, prices and ETA |
| add_to_cart | Add, edit, remove or reorder items |
| view_cart | Review the current basket |
| preview_order | Issue a time-limited quote |
| place_order | Submit the explicitly approved quote |
| track_order | Read order status and history |
| cancel_order | Cancel before preparation begins |

## Verification

Use an isolated local database named `twiggy_verify` on loopback port 55432 for the full verification harness. Point both `TEST_DATABASE_URL` and `DATABASE_URL` to it. The integration suite modifies test prices and creates simulated orders. Never use hosted data for the test suite.

- In `backend`, migrate and seed the test database, then run `ruff check`, `ruff format --check` and `python -m pytest tests -q`.
- Run `python ../evals/run_evals.py` to regenerate local evidence under `evals/`. This can consume Gemini quota. `python -m scripts.benchmark` records local response timings.
- In `frontend`, run `npm run lint`, `npm run typecheck`, `npm test`, `npm run build` and `npx playwright install chromium --only-shell`. Set `TWIGGY_VERIFY=0` for this standard build. From `backend` run `python -m scripts.browser_checks` and repeat with `--persistence`.
- Run `python -m scripts.release_scan --require-build` before publishing. The scan is heuristic. Keep secrets and local evidence out of Git.
- With a dedicated test API running on port 8100, run `python -m scripts.check_mcp`. Set `MCP_PROBE_ORIGIN` only for an authorized HTTPS test. It creates and cancels a simulated order.

## Deployment

Use a separate migration owner and restricted `twiggy_runtime` login. Require TLS on the Supabase session pooler. Verify schema ownership, pgvector, RLS and private grants before a forward-only upgrade. Run `python -m scripts.cloud_check` with the local restricted configuration. The production service never runs migrations or imports user data at startup.

Render uses the repository root, `backend/Dockerfile`, a single Uvicorn worker, the assigned port and `/health/ready`. Supply the restricted database URL, a fresh stable evaluation secret, the exact HTTPS frontend origin, MCP hostname, Supabase URL and publishable key, and Gemini credentials through the host's private environment. Never supply the database owner password or Supabase admin key to the runtime.

Vercel uses `frontend` as the project root. Configure `INTERNAL_API_URL` and `SITE_ORIGIN` as exact HTTPS origins without trailing slashes. Allow the frontend login redirect in Supabase Auth. Verify HTTPS, cookies, streams, database health and MCP after every deployment. Free hosting can sleep or pause during inactivity.
