# ModelWatch

ModelWatch is a web application for tracking AI model lifecycle dates against
an Excel deployment inventory, reviewing model alternatives, monitoring API
parameter changes, and preparing retirement notifications.

## Why ModelWatch

Model and API changes can affect deployed applications on different schedules.
ModelWatch brings inventory, lifecycle dates, parameter changes, and
project-level notification details into one workspace so teams can identify
upcoming work and plan migrations.

## Features

- Upload an `.xlsx` deployment inventory and match model names, providers, and
  optional versions against lifecycle records.
- View deployment and lifecycle summaries, upcoming retirement dates, and
  successor model information.
- Compare model metadata including context limits, pricing, modalities, and
  supported parameters using public model catalogs.
- Review detected Azure OpenAPI Chat Completions parameter changes and their
  affected inventory models and projects on the API Changes page, with a
  summary on the Dashboard.
- Explore parameter guidance and lint Chat Completions request parameters.
- Preview project notification digests, send messages using Microsoft Graph
  when configured, and view notification history.
- Run automatic retirement reminders through a Windows Task Scheduler task.

## Architecture and data sources

| Layer | Implementation |
| --- | --- |
| Frontend | React 19, Vite, JavaScript, and Lucide icons |
| Backend | Django 6.1, Django REST Framework, and `django-cors-headers` |
| Database | SQLite by default; schema changes are maintained in Django migrations |
| Lifecycle feed | Deprecations.info public JSON feed |
| API parameter schema | Public Azure OpenAPI specification snapshots |
| Model catalogs | OpenRouter, models.dev, and the LiteLLM model price/context registry |
| Email | Microsoft Graph client-credentials flow, when configured |

ModelWatch does not require credentials to read the public catalogs. Network
access is required for current lifecycle/catalog data; some parameter guidance
and comparison behavior can use local fallbacks when external sources are
unavailable.

## Project layout

```text
backend/
  config/                         Django settings and URL configuration
  monitor/
    management/commands/          Scheduled reminder command
    migrations/                   Database schema history
    models.py                     Inventory, change, and reminder models
    services.py                   Feed, Excel, parameter, and notification logic
    openrouter.py                 Model catalog lookup and comparison
    model_matcher.py              Provider-aware model matching
    normalization.py              Provider, model, and version normalization
    views.py                      REST API views
    tests.py                      Backend tests
  requirements.txt
  register_retirement_reminder_task.ps1
frontend/
  src/components/                 React page and dialog components
  src/services/api.js             Frontend API client
  src/App.jsx
  package.json
  package-lock.json
```

## How lifecycle matching works

The backend fetches `https://deprecations.info/v1/feed.json` and reads the
feed's provider, model ID, deprecation date, shutdown date, and replacement
model fields. The legacy analysis endpoint limits results to Azure; inventory
enrichment can use records across providers. A match with a retirement date in
the past is marked unsupported; a future retirement or deprecation date is
marked retiring; records without a match remain active.

If the feed cannot be fetched during inventory enrichment, the current
matcher falls back to no feed records, so imported deployments may appear
active until lifecycle data is available. Verify feed access before relying on
an upload for operational decisions.

The inventory stores model name, provider/service, and optional version. The
matcher considers provider and model identity, supports common provider
aliases, and checks version-qualified model identifiers in colon, hyphen, or
`@` forms. Excel date versions are normalized between `YYYY-MM-DD` and
`YYYYMMDD` where applicable. A base model match is used when a more specific
version is not available in the feed; provider-aware matching avoids
cross-provider matches when that provider already has entries for the model.

The inventory upload uses the `Azure Services` worksheet when present and
otherwise the workbook's active worksheet. Model is required; project,
version, provider/service, API version, region, representative name, and email
are optional in the importer. Missing project names are assigned to
`Unassigned`. Uploads append deployments to the inventory. A deployment ID
already present in the inventory is skipped without modifying that record;
duplicate IDs within the workbook are also added only once. Deployments not
included in a new workbook are retained.

There are two Excel endpoints:

- The Inventory page uses `POST /api/v1/inventory/upload/` and the flexible
  importer described above.
- The legacy analysis endpoint `POST /api/v1/models/upload-excel/` reads the
  `Azure Services` worksheet and expects `model id`, `version-name`, and
  `project-name` columns.

Both require `.xlsx` files. The browser upload flows enforce a 10 MB limit.

## Model comparison and normalization

When a user compares a model with a suggested successor, the backend resolves
each identity against the requested provider's models.dev catalog, then
models.dev's broader catalog, the LiteLLM registry, and OpenRouter. Exact
matches are preferred; fuzzy matching is used as a fallback. If external
catalogs cannot supply metadata, the comparison can return inventory-only
model identities with unavailable metadata clearly represented.

Normalization is provider-aware. It handles known provider aliases, model
case, recognized variant suffixes, and valid terminal date suffixes without
rewriting model separators indiscriminately. Model comparison requests and
parameter support information are cached temporarily in Django's local-memory
cache (the default Django cache backend).

## API parameter changes, guidance, and linting

Parameter change detection compares the configured public Azure OpenAPI
Chat Completions specification snapshots. It records added, removed, and
modified request properties, classifies changes, and associates them with
models in inventory. The parameter guide combines the latest schema with
OpenRouter's supported-parameter catalog and curated use-case advice. If
remote schema data is unavailable, the implementation has fallback schema
data.

The parameter linter checks a submitted JSON object for parameters absent from
the active schema, removed/deprecated parameters, selected type and range
constraints, and the `temperature` plus `top_p` combination. It is a
best-effort schema checker, not a complete validator for every provider or
model.

## Notifications

The Notifications page previews digests by project and can send them manually
or in batches. Real delivery uses the Microsoft Graph OAuth2 client
credentials flow and the configured sender mailbox. Without all Graph
settings, the email service reports a configuration error; it does not
silently send a real email.

The `send_retirement_reminders` management command checks deployments whose
retirement date is today through 60 days ahead. A unique deployment/date
record prevents a successfully sent reminder from being sent twice for the
same retirement date. The Windows registration script creates hourly
scheduled triggers, runs under the current interactive Windows user, and
requires that user to be signed in. See
[backend/README.md](backend/README.md) for the existing task setup details.

## Configuration

Copy the templates, then set real values only in local ignored `.env` files:

```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env.local
```

Do not overwrite existing `.env` files. `backend/.env.example` lists the
variables read by Django and the Microsoft Graph sender. Graph accepts
`TENANT_ID`/`CLIENT_ID`/`CLIENT_SECRET` or the corresponding `AZURE_*` aliases;
the sender address accepts `GRAPH_SENDER_EMAIL` and existing aliases.

| Variable | Purpose | Default / requirement |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | Django signing key | Optional for local `DEBUG=True` (a random key is generated for that process); required when `DJANGO_DEBUG=False` |
| `DJANGO_DEBUG` | Django debug mode | `True` for local development; set `False` outside development |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated Django host allowlist | `localhost,127.0.0.1` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated browser origins | `http://localhost:5173` |
| `VITE_API_BASE_URL` | Frontend API root, including `/api/v1` | `http://127.0.0.1:8000/api/v1` |
| `TENANT_ID` / `AZURE_TENANT_ID` | Microsoft Entra tenant ID | Needed for Graph delivery |
| `CLIENT_ID` / `AZURE_CLIENT_ID` | Microsoft Entra application client ID | Needed for Graph delivery |
| `CLIENT_SECRET` / `AZURE_CLIENT_SECRET` | Microsoft Entra application secret | Needed for Graph delivery |
| `GRAPH_SENDER_EMAIL` | Mailbox used as the Graph sender | Needed for Graph delivery |

To generate a Django secret, run this from `backend` after installing the
Python requirements:

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Put the generated value in the local `backend/.env`; never commit it. The
development-only generated key changes on process restart, so configure a
stable key for any persistent deployment.

## Local development

The following commands use PowerShell on Windows.

### Backend

```powershell
cd backend
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

If `backend/.env` already exists, do not copy over it. Add the required
settings to that file instead. Django generates a temporary development key
when `DJANGO_SECRET_KEY` is blank and debug mode is enabled.

### Frontend

In another terminal:

```powershell
cd frontend
npm ci
Copy-Item .env.example .env.local
npm run dev
```

Open the Vite URL printed in the terminal (normally
`http://localhost:5173`). Change `VITE_API_BASE_URL` if the backend is hosted
at a different URL. Set the corresponding frontend origin in
`CORS_ALLOWED_ORIGINS` if you change the development origin.

## API reference

All application endpoints are under `/api/v1/`. `admin/` is available under
the Django root URL.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health/` | Backend health response |
| POST | `/models/upload-excel/` | Legacy feed-matching Excel analysis |
| POST | `/models/compare/` | Compare two model identities |
| GET | `/dashboard/summary/` | Dashboard KPIs, retirements, and parameter changes |
| POST | `/inventory/upload/` | Replace inventory from an `.xlsx` workbook |
| GET | `/inventory/` | List stored deployments |
| GET | `/lifecycle/?status=All` | Group inventory by model/version/provider and lifecycle |
| POST | `/param-changes/refresh/` | Fetch/diff OpenAPI snapshots and refresh detected changes |
| GET | `/param-changes/?severity=All` | List detected parameter changes |
| GET | `/guidance/parameters/` | Parameter descriptions and recommendations |
| POST | `/param-lint/` | Lint a request payload |
| GET | `/deployments/{id}/parameters/` | Guidance for one inventory deployment |
| POST | `/notifications/preview/` | Preview a project notification |
| POST | `/notifications/send/` | Send a notification and record its result |
| POST | `/notifications/send-due/` | Send eligible project notifications |
| GET | `/notifications/log/` | Notification history and next digest |
| POST | `/auth/login/` | Validate local email/password credentials |
| POST | `/auth/register/` | Create a local user account |

For request fields and response shapes, see the serializers and views in
`backend/monitor/views.py`.

## Checks and tests

Backend, from the `backend` directory with its virtual environment activated:

```powershell
python manage.py check
python manage.py test
```

Frontend, from the `frontend` directory:

```powershell
npm run lint
npm run build
```

## Security notes and limitations

- Keep `.env` files, database files, virtual environments, build output,
  credentials, and certificates out of Git. The root `.gitignore` excludes
  these; review `git status --ignored` before publishing.
- Configure a strong, unique `DJANGO_SECRET_KEY` and disable debug mode before
  any deployment. Do not use the local SQLite database for shared production
  workloads without assessing its operational requirements.
- The current login/register flow is not production access control: the UI
  stores a returned token in browser local storage, but API requests do not
  attach that token and the API views do not enforce authentication. Do not
  expose this application or its data as a multi-user production service
  without implementing and reviewing server-side authentication and
  authorization.
- Public model catalogs and source specifications can change or become
  unavailable; matching and metadata may be incomplete or stale.
- Inventory uploads append new deployment IDs and do not remove or update
  existing inventory records. The project is configured for SQLite and a
  single local development deployment by default.
- Automated email requires a correctly configured Microsoft Entra
  application, Graph permissions, and sender mailbox.
- The requirements file pins a broad set of packages. Some listed Azure,
  Microsoft SQL Server, or database-related packages do not appear to be
  imported by the current application modules; they are retained pending a
  dependency ownership review.
- There is no frontend test runner configured in `package.json`; current
  automated tests are Django backend tests.

### Future improvements

- Enforce authentication and authorization on the API before exposing
  workspaces to multiple users or networks.
- Surface external-feed failures distinctly from an active/no-match lifecycle
  result.
- Add frontend component tests and expand backend coverage for degraded
  external-service behavior.
- Evaluate a production database and deployment-specific settings if the
  project grows beyond local use.

## Contributing

Keep migrations, `package-lock.json`, and source configuration templates under
version control. Do not commit generated databases, uploaded inventory files,
secrets, or presentation artifacts.
