# Auth gateway

Central authentication and role assignment for the workflow builder and chat frontends.
Keeps accounts in Postgres (`auth.users`, passwords as bcrypt hashes) and roles in the `auth_gateway` schema.

## Environment

| Variable | Description |
|----------|-------------|
| `AUTH_PROVIDER` | `real` (accounts in Postgres) or `mock` (dev; no DB for users) |
| `AUTH_DB_URL` | Postgres connection string, required with `real`. Compose points it at `app-db` |
| `AVATAR_DIR` | Folder of profile pictures (default `/data/avatars`), served at `/auth/avatars/` |
| `JWT_SECRET` | Shared secret for HS256 (must match `workflow-builder-backend`) |
| `AUTH_SERVICE_KEY` | Lets the backend ask for the rights and the names of users (below). Must match `workflow-builder-backend`. Empty turns this off |
| `JWT_EXPIRE_DAYS` | How long a sign-in lasts, in days (default `7`; set at image build via Docker `ARG`). After it the person signs in again, however often the token was renewed |
| `ACCESS_TOKEN_MINUTES` | How long one access token lasts (default `15`). The apps renew it with `/auth/me` |
| `MOCK_USERS_JSON` | JSON array of users when `AUTH_PROVIDER=mock` |
| `SIGNUP_ENABLED` | `false` closes `/auth/signup` (default `true`) |
| `FORWARDED_ALLOW_IPS` | Proxies whose `X-Forwarded-For` is believed, as addresses or ranges. Sign-in limits count per visitor only with it; an IPv6 visitor is a whole /64 network |
| `CORS_ORIGINS` | Other sites that may call the gateway from a browser, separated by commas. Empty (default): none, and the two apps need no entry, as they call through their own address. With `*` every site may, without credentials |

## Auth flow

1. Signup and login check the email and password against `auth.users`.
2. On success, the gateway queries role tables in `auth_gateway` schema.
3. A custom JWT is issued with platform role and workflow access claims.
4. Other services validate this JWT using the shared `JWT_SECRET`.

## When a sign-in ends

- After `JWT_EXPIRE_DAYS`, counted from the password. Each renewed token keeps that time (`auth_time`).
- At once, on every device, when the password is changed or reset, the second factor is turned on, off or reset, the
  platform role changes, or the person is deleted. `auth_gateway.sign_ins` holds the moment from which sign-ins count.
- Whoever makes the change themselves stays signed in: the answers of `/auth/change-password`, `/auth/2fa/verify-setup`
  and `DELETE /auth/2fa` have a new `access_token`, which must take the place of the old one.

`/auth/me` and the gateway's own routes see this at once. The backend does not ask: it trusts a token until that runs
out, so for up to `ACCESS_TOKEN_MINUTES`. `/auth/me` also renews a token that has run out, as after a night with the app
closed, and answers 401 once the sign-in has ended.

With `AUTH_PROVIDER=mock` a sign-in ends only after its time. Not seen are changes past the gateway, such as a new
password written straight into the database.

## Second factor

`/auth/2fa/setup`, `/auth/2fa/regenerate-recovery-codes` and `DELETE /auth/2fa` ask for the password (`{"password": "..."}`), so
a stolen token neither turns the second factor on nor off.

Five wrong codes end a sign-in attempt, and the password is needed again. After ten within an hour the account takes no
code until an hour has passed since the first of them. Nobody gets as far as a code without the password, so nobody else can
lock a person out. The count is in the database and holds for all processes of the gateway.

## SuperAdmins

Only a SuperAdmin appoints, changes, resets or removes a SuperAdmin, and the last one cannot be removed. If there is none
at the start, the account of `SEED_ADMIN_EMAIL` becomes one (with `SEED_ADMIN_PASSWORD` set).

## Rights of one user, for the backend

`GET /internal/users/{id}/rights` with the header `X-Service-Key: <AUTH_SERVICE_KEY>` answers
what that user may do now:

```json
{"platform_role": "Viewer", "workflow_access": [{"workflow_id": "wf-1", "access_level": "Executor"}]}
```

- An unknown user has no role and no access.

## Names and addresses of users, for the backend

`POST /internal/users/contacts` with the same header and `{"user_ids": ["<uuid>", ...]}` (at most 200) answers who
they are, so that a reviewer can reach the person who sent an approval:

```json
{"users": [{"id": "<uuid>", "username": "ann", "email": "ann@example.com"}]}
```

Unknown users are left out.

For both addresses:

- A wrong or missing key gets 403, and after ten of them in a minute that visitor gets 429.
- Without `AUTH_SERVICE_KEY` they do not exist (404).
- They are not in the API description. A proxy must not pass `/internal/*` to the internet.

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

Admin role APIs (`/admin/*`) require `AUTH_PROVIDER=real`.

## Docker

Build-time token expiry:

```dockerfile
ARG JWT_EXPIRE_DAYS=7
ENV JWT_EXPIRE_DAYS=$JWT_EXPIRE_DAYS
```
