# Auth gateway

Central authentication and role assignment for the workflow builder and chat frontends.
Uses Supabase Auth for identity management and a dedicated `auth_gateway` schema for role tables.

## Environment

| Variable | Description |
|----------|-------------|
| `AUTH_PROVIDER` | `real` (Supabase) or `mock` (dev; no DB for users) |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_KEY` | Supabase anon key |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service role key (server-side only) |
| `SUPABASE_DB_URL` | Direct Postgres connection string for Supabase DB |
| `JWT_SECRET` | Shared secret for HS256 (must match `workflow-builder-backend`) |
| `AUTH_SERVICE_KEY` | Lets the backend ask for the rights of one user (below). Must match `workflow-builder-backend`. Empty turns this off |
| `JWT_EXPIRE_DAYS` | Access token lifetime in days (default `7`; set at image build via Docker `ARG`) |
| `MOCK_USERS_JSON` | JSON array of users when `AUTH_PROVIDER=mock` |
| `SIGNUP_ENABLED` | `false` closes `/auth/signup` (default `true`) |
| `FORWARDED_ALLOW_IPS` | Proxies whose `X-Forwarded-For` is believed, as addresses or ranges. Sign-in limits count per visitor only with it; an IPv6 visitor is a whole /64 network |
| `CORS_ORIGINS` | Comma-separated origins. Empty, or a list with `*`, allows every site, without credentials |

## Auth flow

1. Signup/login requests are forwarded to Supabase Auth.
2. On success, the gateway queries role tables in `auth_gateway` schema.
3. A custom JWT is issued with platform role and workflow access claims.
4. Other services validate this JWT using the shared `JWT_SECRET`.

## Rights of one user, for the backend

`GET /internal/users/{id}/rights` with the header `X-Service-Key: <AUTH_SERVICE_KEY>` answers
what that user may do now:

```json
{"platform_role": "Viewer", "workflow_access": [{"workflow_id": "wf-1", "access_level": "Executor"}]}
```

- An unknown user has no role and no access.
- A wrong or missing key gets 403, and after ten of them in a minute that address gets 429.
- Without `AUTH_SERVICE_KEY` the address does not exist (404).
- It is not in the API description. A proxy must not pass `/internal/*` to the internet.

## Mock provider

Set `AUTH_PROVIDER=mock` and define users in `MOCK_USERS_JSON`. Example:

```json
[
  {
    "username": "dev",
    "password": "your-secure-password",
    "email": "dev@local",
    "platform_role": "SuperAdmin",
    "workflow_access": []
  }
]
```

Admin role APIs (`/admin/*`) require Supabase (`AUTH_PROVIDER=real`).

## Docker

Build-time token expiry:

```dockerfile
ARG JWT_EXPIRE_DAYS=7
ENV JWT_EXPIRE_DAYS=$JWT_EXPIRE_DAYS
```
