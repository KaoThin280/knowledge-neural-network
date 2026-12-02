# Pragmatic Security Model

> **Guiding Principle:** Enforce strong security on all core boundaries (ownership, private data isolation, common vulnerability prevention) **without unnecessary operational overhead** that slows down development and local personal usage.

## 1. Non-Negotiable Security Boundaries

1. **Backend-Enforced Authorization:** Every mutation path (`HTTP`, `AI`, `MCP`) verifies actor identity (`actor`), repository ownership (`owner_id`), and `private`/`public` visibility in the service layer. Hiding buttons in the frontend is purely UX.
2. **Private Data Isolation:** `private` repositories never appear in Community feeds, public search, or another user's AI/MCP context. Switching a repository from `public` to `private` takes effect immediately on the next request.
3. **Controlled AI & MCP Access:**
   - Other users' public repositories expose read-only tools only.
   - In Server Mode, write operations from AI/MCP go through **change proposals + owner confirmation** (BR-17).
   - Node content and imported files are treated strictly as untrusted user data; text inside a node cannot escalate privileges or trigger writes.
4. **Defense Against Common Vulnerabilities:**
   - Always use parameterized SQL queries (never interpolate user input into SQL strings).
   - Enforce a strict **Zero-`innerHTML`** rendering policy and sanitize Markdown in the frontend to prevent XSS.
   - Hash passwords with Argon2id and hash OTP codes in the `identity` module.
   - Never commit real passwords or API keys to Git; never log secrets, tokens, or OTPs.
5. **Database Network Isolation:** The PostgreSQL container never exposes public Internet ports; it is reachable only over the internal Docker/VPS network.

## 2. Pragmatic Scope for Local Development

- Avoid unnecessary complexity such as internal mTLS, service meshes, heavy WAF appliances, external KMS, or per-column database encryption for standard notes.
- Local Personal Mode (`KNN_MODE=local`) binds strictly to `127.0.0.1` loopback so users can run a zero-friction personal knowledge graph on real PostgreSQL without exposing any service to the network.
- Keep audit logging focused on security-sensitive events (`auth`, `visibility`, `AI/MCP commit`, `admin`) rather than noisy full-request logging.
