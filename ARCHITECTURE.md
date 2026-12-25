# Twiggy Genie architecture

## System boundary

```mermaid
flowchart LR
 B[Browser] --> N[Next.js cookie proxy]
 N --> A[FastAPI REST]
 A --> I[Identity verification]
 I --> S[Supabase Auth]
 A --> C[Commerce services]
 A --> R[Catalogue repository]
 C --> G[Guardrails]
 C --> P[(PostgreSQL)]
 R --> P
 R --> E[MiniLM or Gemini embeddings]
 W[Status worker] --> P
 A -->|SSE| N
 T[Private telemetry queue] --> L[LangSmith AWS]
 G --> T
 R --> T
 A --> X[LangGraph chat and discovery]
 X --> M[Principal-bound MCP SDK registry]
 M --> C
 M --> R
 U[Authenticated Streamable HTTP client] --> A
 A --> M
```

One backend process runs the HTTP routes and an asynchronous status worker. Each worker has a bounded connection pool. The UI is separately deployable. No shared response cache is required. PostgreSQL serializes user writes and provides full-text and exact vector lookup.

## Data ownership

```mermaid
erDiagram
 PROFILES ||--|| ADDRESSES : delivers
 PROFILES ||--|| PREFERENCES : selects
 PROFILES ||--o{ PREFERENCE_HISTORY : records
 PROFILES ||--|| CARTS : owns
 CARTS ||--o{ CART_ITEMS : includes
 CARTS ||--o| CART_RULES : restricts
 PROFILES ||--o{ GROUP_ROOMS : hosts
 RESTAURANTS ||--o{ GROUP_ROOMS : supplies
 DISHES ||--o{ CART_ITEMS : references
 RESTAURANTS ||--o{ DISHES : lists
 DISHES ||--o{ DISH_EMBEDDINGS : encodes
 CARTS ||--o{ ORDER_CONFIRMATIONS : snapshots
 PROFILES ||--o{ ORDER_CONFIRMATIONS : approves
 ORDER_CONFIRMATIONS ||--o| ORDERS : consumes
 PROFILES ||--o{ ORDERS : owns
 RESTAURANTS ||--o{ ORDERS : supplies
 ORDERS ||--|{ ORDER_ITEMS : contains
 DISHES ||--o{ ORDER_ITEMS : references
 ORDERS ||--|{ ORDER_STATUS_HISTORY : progresses
 PROFILES ||--o{ CONVERSATION_SESSIONS : owns
 CONVERSATION_SESSIONS ||--o{ CHAT_MESSAGES : records
```

The SQLAlchemy Core baseline is frozen in models/v1.py. New releases need new Alembic revisions. UUIDs identify internal records. External catalogue IDs remain text. Each profile has one editable delivery address. A unique provider/subject pair prevents identity collisions. Preferences have a separate append-only application history. Sessions and messages store conversation turns. Revision 0002 adds cart rules, group rooms and indexes. Room membership is a JSON object protected by a row lock. The host and restaurant have relational foreign keys. The rate_limits table contains temporary counters independent of user records.

Money is integer paise in relational price, budget and total columns. Dataset prices and public API values are whole rupees. Snapshot JSON follows the response shape in rupees. All current inputs are whole rupees. Supporting fractional rupees requires an explicit API conversion change. No fees, tax, offers or payment processing are simulated.

## Authentication and boundaries

1. The browser sends credentials to a same-origin Next route. The server calls the backend. Successful provider sessions are stored in HTTP-only, SameSite=Lax cookies with Secure on HTTPS. The proxy checks the origin on writes and retries once using a refresh token on expiry.
2. Supabase JWT verification uses a fixed project issuer and JWKS endpoint, an algorithm allowlist, authenticated audience, expiry, role and UUID subject. Optional legacy HS256 has its own configuration. Only verified identities reach services.
3. Evaluation tokens use a separate secret, issuer, audience, expiry, random subject and token ID. Each request provisions an independent application profile. Existing evaluation tokens expire after one hour. Logout removes browser credentials. Revoked Supabase refresh sessions can leave already issued access tokens valid until expiry.
4. The database schema is private. RLS is enabled without Data API policies. Default grants are revoked for common API roles. A reviewed backend-only role may access rows across customers, so every object operation must constrain ownership. The privileged migration login is inappropriate for public runtime use.
5. Rate limits use an atomic PostgreSQL upsert per hashed peer, category and minute. Authentication and evaluation share 20 requests per minute. Agent requests have a separate allowance of 20. Other routes share 240. Database failure closes identity routes and uses a bounded per-process counter elsewhere. It cannot coordinate replicas. Proxied users can share an IP bucket. Add trusted edge throttling and verify forwarded-client handling before hosting.
6. Auth credentials, cookies, JWTs, addresses, text, tool arguments, payloads and exception details are excluded from trace payloads. The exporter allowlists operation names and numeric fields, uses two background workers and bounds pending submissions. The SDK input/output capture is disabled. Failures log generic events. A crash can lose unsent telemetry. Token cost is an estimate using explicitly configured rates. No tracing call participates in transaction commit.

## Discovery

The importer checks required fields, strict types, ranges, unique IDs, restaurant references and row-by-row CSV equality. It uses batches of 250 inside one transaction. Source inspection found 430 spice values of zero. The schema preserves them. Description text is retained for provenance and omitted from search documents, embeddings, registry output and the UI.

A GIN index covers the simple-language tsvector. Other indexes cover allergen arrays, prices, foreign keys, restaurant attributes, status, order history and identities. Query execution restricts the profile city, diet and allergens together with caller filters. Natural-language shortcuts recognize some price, time, diet, allergy and spice phrases. Unknown phrases may match poorly. Search requires open restaurants. Catalogue browsing may show closed restaurants. Per-user results are never put into a shared application cache.

Structured content is hashed with SHA-256. Each model key combines provider, model, dimension and a version. Only missing or changed rows are encoded, in batches of 32. Different versions can coexist. Set an explicit new version when changing model weights. The lookup computes cosine similarity with the matching version. Its SQL CASE guards against comparing different dimensions. If no vectors are present or query generation fails or takes over four seconds, the service uses keyword search. A cold model may warm in the background. Arbitrary user search text goes to Gemini only when that embedding provider is selected. Review privacy requirements before enabling it.

Each positive lexical or semantic rank contributes 1/(60 + rank). A dish appearing in both lists receives both contributions. Rating and shorter ETA break ties. Sorting and pagination happen after exact ETA and fusion in memory. With 3,000 dishes, an exact scan keeps recall transparent. Measure larger collections and p95 latency before adding HNSW. A mixed-dimension vector column would need a model-specific expression index or partition.

ETA uses the Haversine distance in km, earth radius 6,371 km, and whole minutes rounded up at DELIVERY_KMH (default 24). One kitchen prepares items in parallel. The largest prep time applies to the whole cart, regardless of quantity. Restaurant cards show the fastest and cheapest matching items, which may differ. These estimates ignore traffic and queue depth. Use the coordinates in services/delivery.py when a delivery point is missing.

| City | Latitude | Longitude |
|---|---:|---:|
| Bengaluru | 12.9716 | 77.5946 |
| Mumbai | 19.076 | 72.8777 |
| Delhi | 28.6139 | 77.209 |
| Hyderabad | 17.385 | 78.4867 |
| Chennai | 13.0827 | 80.2707 |
| Pune | 18.5204 | 73.8567 |

## Cart and checkout

```mermaid
sequenceDiagram
 participant U as Customer
 participant C as Commerce
 participant D as PostgreSQL
 U->>C: Add dish and quantity
 C->>D: Lock owner cart, read menu, validate and merge
 C->>D: Increase revision and commit
 U->>C: Preview with optional hard budget
 C->>D: Lock cart, read profile and current catalogue
 C->>D: Save token digest, revision, snapshot and expiry
 C-->>U: Return one-time token and review
 U->>C: Confirm preview, approvals and idempotency UUID
 C->>D: Lock cart and confirmation, check existing order
 C->>D: Recompute with shared menu locks
 alt Checks pass
 C->>D: Insert order, items and status, consume confirmation, clear cart
 D-->>C: Commit
 else Any check fails
 C->>D: Roll back all changes
 end
```

The application locks one cart row first on every edit, including preference changes. The user cannot supply prices. A dish appears once per cart and quantities are 1–50. A second restaurant requires clearing the cart. Incompatible existing lines remain removable after profile changes. Preview and placement both recheck every line. Jain requires vegetarian and Jain-friendly. Eggetarian permits vegetarian and egg. Nonveg permits all categories subject to allergies. Labels cannot guarantee food safety or exclude cross-contact.

Preview generates 32 random bytes and stores only a hash of the confirmation secret. Profile edits and cart mutations increase the revision. An explicit preview budget is a hard ceiling. Exceeding the default budget calls for a separate approval, and above ₹2,000 another flag is mandatory. The preview binds the exact total and user. Repeating the same key and confirmation returns the recorded order. Different keys cannot consume the same confirmation. HTTP clients must represent actual customer consent. Chat accepts a human reply tied to the latest message ID. Budget and high-value approvals each require a fresh decision. The backend stores pending tool parameters in a Fernet envelope scoped to the user and thread, derived from the evaluation signing secret under a separate purpose. Secret rotation invalidates pending chat approvals. External MCP clients are responsible for presenting the quote and obtaining genuine consent.

## Order lifecycle

```mermaid
stateDiagram-v2
 [*] --> PLACED
 PLACED --> ACCEPTED: 15 s
 ACCEPTED --> PREPARING: 30 s
 PREPARING --> OUT_FOR_DELIVERY: 60 s
 OUT_FOR_DELIVERY --> DELIVERED: 90 s
 PLACED --> CANCELLED
 ACCEPTED --> CANCELLED
```

Thresholds are measured from creation. Every two seconds the worker locks active orders with SKIP LOCKED, derives missed transitions and records the scheduled instants. A unique order/status constraint prevents duplicate history. Cancellation locks the same order and checks elapsed time before permitting a change. The SSE route verifies ownership before streaming, releases the request transaction and opens a short read every two seconds. It sends changed snapshots and heartbeat comments. A connection has a finite polling window and browser EventSource can reconnect. For higher volume, use indexed due times, bounded batches and event fan-out.

## MCP and agent

FastAPI authenticates each /mcp request and commits identity provisioning before opening a stateless SDK transport. A new registry closes over the verified internal user UUID. The SDK enforces loopback Host and Origin checks locally. Production supplies an exact host and two permitted HTTPS origins. All eight tools use the same catalogue and commerce functions as REST. Clients must collect actual confirmation and approval before submitting placement. The tools omit the delivery address.

POST /api/agent releases the authentication connection before calling Gemini. The graph validates structured output, reapplies deterministic text constraints and invokes search_restaurants. Database filters enforce profile city, diet and allergens independently of the model. Only allowlisted menu terms and ranking vocabulary go to Gemini. The authenticated chat endpoint runs a separate stateful graph using the same tools. Commands and consent are checked outside the model.

## Local resilience

The Next.js /api/session proxy short-circuits guests and forwards authenticated checks to /api/profile. It rotates cookies on refresh, clears invalid sessions and distinguishes provider failures from missing credentials. FastAPI keeps /api/profile protected. The Windows launcher binds services to loopback and uses a selector event loop via scripts.serve. Connection health uses pool pre-ping. Worker retries back off from two to sixty seconds with sampled diagnostics and recovery events. Each retry opens a new transaction and computes elapsed stages from persisted timestamps.

## Authentication flow

```mermaid
sequenceDiagram
 participant B as Browser
 participant N as Next cookie proxy
 participant A as FastAPI
 participant S as Supabase Auth
 participant P as PostgreSQL
 B->>N: Sign in
 N->>A: Server-side credential exchange
 A->>S: Verify password and confirmed email
 S-->>N: Session through API
 N-->>B: HTTP-only cookies
 B->>N: Authenticated action
 N->>A: Bearer
 A->>A: Verify signature, issuer, audience and expiry
 A->>P: Resolve provider and subject
 A-->>N: Owner-scoped response
 alt Access token expired
 N->>A: Rotate refresh token
 N->>A: Retry after successful refresh
 end
```

The direct evaluation route creates a new subject and a one-hour JWT on every call. This token is separate from Supabase sessions.

## MCP execution

```mermaid
flowchart TD
 HTTP[Streamable HTTP /mcp] --> Auth[Verify bearer and commit provisioning]
 Auth --> SDK[Stateless SDK registry per user]
 Graph[Authenticated graph turn] --> SDK
 SDK --> Check[Typed request validation]
 Check --> Handler[Catalogue or transaction service]
 Handler --> Shape[Typed result without address]
 Handler --> Error[Sanitized structured error]
 Check --> Error
```

## LangGraph workflow

```mermaid
flowchart TD
 Start[Owner and session] --> C[Load profile and latest turns]
 C -->|Ambiguous| Clarify[One question]
 C -->|Discovery| Parse[Gemini fields and local constraints]
 Parse --> Search[Search restaurants and get menu]
 Search --> Filter[Rank safe dishes or report no match]
 C -->|Explicit action| Action[Cart edits, tracking or cancellation]
 C -->|Checkout| Preview[Validated preview]
 C -->|Bound reply| Decision{Any approvals left?}
 Decision -->|Yes| Ask[Ask for next decision]
 Decision -->|No| Place[Place with stable idempotency key]
 Clarify --> Save[Persist and emit final message]
 Filter --> Save
 Action --> Save
 Preview --> Save
 Ask --> Save
 Place --> Save
```

The graph has context, recommend, commerce and persist nodes. The diagram expands their internal decisions. Each confirmation ends a turn. The next authenticated request carries session_id and reply_to. The graph reads the latest 80 messages in that session. In-process locks serialize turns per account on a single worker. Database locks and uniqueness protect orders across workers. Multiple workers would need a shared conversation sequencer for strict reply ordering. Browser speech only fills a draft.

## Guardrail enforcement

```mermaid
flowchart LR
 P[Profile and conversation] --> R[Union of allergens and strict diet]
 R --> D[City, open state and dish labels]
 D --> E[Price times quantity and ETA]
 E --> V[Locked preview]
 V --> A[Owner, revision, expiry and approval checks]
 A --> T[Compare current snapshot and commit once]
 D -->|Conflict| X[Reject]
 E -->|Hard limit| X
 A -->|Mismatch| X
```

The strongest cart limits persist until the basket is cleared or checked out. A new session cannot relax an active cart. Explicitly declared chat allergens persist within the conversation. Save long-term restrictions in the profile. The restaurant description never enters a model prompt. A group host can stage only a valid single-restaurant basket. Finalized groups are immutable, and the checkout path also checks members' current profiles.

## Semantic search

```mermaid
flowchart LR
 Q[Text and structured filters] --> F[Apply profile, availability and price]
 F --> ETA[Filter by delivery estimate]
 ETA --> FT[Full text rank]
 ETA --> V[Versioned pgvector cosine]
 FT --> Fusion[Reciprocal rank fusion]
 V --> Fusion
 Fusion --> B[Name and cuisine boosts, preference ties]
 B --> Result[Sorted page or grouped restaurants]
```

For positive scores each lexical and semantic rank contributes 1 divided by 60 plus the one-based rank, with the sum in the denominator. Name substring and exact cuisine bonuses add 0.04 and 0.02. Saved cuisine and spice matches add 0.003 and 0.001. The SQL query can compute scores before ETA filtering, but fusion only sees eligible rows. Chat uses structured filters, optional keyword retrieval and time-of-day suggestions. The usual-dish flow derives favourites from non-cancelled orders after the last reset marker, then rechecks live menu IDs. Reset excludes earlier history from personalization and preserves order records.
