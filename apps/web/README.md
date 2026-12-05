# NexusRAG Web Application

Next.js (App Router) frontend and edge-hardened API layer for NexusRAG.

## Key Capabilities

- **Authentication & Sessions**: Email/password (Argon2id), GitHub OAuth with timing-safe CSRF state verification, password reset via Resend, and 256-bit SHA-256-hashed Redis sessions (`httpOnly`, `SameSite=Lax`).
- **Security Layer**: Origin/`Sec-Fetch-Site` CSRF enforcement, Redis fixed-window per-IP and per-account rate limiting, `Idempotency-Key` replay on repository submission, strict CSP/HSTS/anti-framing headers, and bounded JSON body parsing.
- **Repository Ingestion & Workspace**: Public GitHub URL validation (SSRF allowlist), live BullMQ queue monitoring (`/sync`), and workspace management (`/workspace`).
- **Grounded Code Chat (`/chat`)**: Server-side `/api/ask` proxy enforcing session ownership, returning answers with `[S1]` file/line/symbol citations.
- **Code Graph Explorer (`/graph`, `/code-graph`)**: Interactive D3 force-directed and structural symbol maps backed by Neo4j (`CALLS`, `IMPORTS`, `CONTAINS`), with SVG export and node inspector.
- **Evaluations & Trace Inspector (`/evaluations`)**: Query volume, P95 latency, token/cost telemetry, labelled benchmark runs (`Recall@K`, `Precision@K`, `MRR`), model-judged faithfulness/relevance, and step-by-step retrieval trace drawer.

## Scripts

```bash
pnpm --filter web dev          # Start Next.js dev server on :3000
pnpm --filter web build        # Production build
pnpm --filter web lint         # ESLint (--max-warnings 0)
pnpm --filter web check-types  # Next typegen + tsc --noEmit
pnpm --filter web test         # Unit tests (evaluations + security primitives)
```
