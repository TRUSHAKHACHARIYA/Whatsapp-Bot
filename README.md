# WapiSend — WhatsApp SaaS Platform

Multi-tenant WhatsApp Business SaaS platform for small businesses.

---

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 14, TypeScript, Tailwind CSS, React Query, Zustand |
| Backend | FastAPI, SQLAlchemy (async), Pydantic v2 |
| Database | PostgreSQL 16 |
| Cache / Queue | Redis 7, Celery |
| Messaging | Meta WhatsApp Cloud API |
| Storage | Cloudflare R2 |
| Billing | Razorpay |
| Infra | Docker, Nginx, AWS |

---

## Project Structure

```
wapisend/
├── backend/
│   └── app/
│       ├── main.py              # FastAPI entry point
│       ├── core/config.py       # Settings (env vars)
│       ├── database/
│       │   ├── models.py        # All SQLAlchemy models
│       │   └── session.py       # Async DB session
│       ├── auth/                # JWT auth, signup, login
│       ├── whatsapp/            # Meta Cloud API + webhook
│       ├── bot/engine.py        # Menu bot + FAQ engine
│       ├── leads/               # Lead pipeline CRUD
│       ├── campaigns/           # Broadcast campaigns
│       ├── analytics/           # Dashboard metrics
│       ├── chat/                # Live agent inbox (Phase 3)
│       ├── faq/                 # FAQ management (Phase 2)
│       ├── forms/               # Lead form builder (Phase 2)
│       ├── tenants/             # Tenant settings (Phase 1)
│       └── subscriptions/       # Razorpay billing (Phase 4)
├── frontend/
│   └── src/
│       ├── app/                 # Next.js App Router pages
│       ├── services/api.ts      # Axios client + all API calls
│       ├── store/auth.store.ts  # Zustand auth state
│       ├── components/          # Shared UI components
│       ├── modules/             # Feature modules
│       └── hooks/               # Custom React hooks
├── infra/
│   ├── docker/
│   └── nginx/nginx.conf
└── docker-compose.yml
```

---

## Quick Start

### 1. Clone and configure

```bash
git clone <repo>
cd wapisend
cp backend/.env.example backend/.env
```

### 2. Environment variables (`backend/.env`)

`backend/.env.example` lists every setting with a comment. The ones to fill in:

| Variable | Needed for |
|---|---|
| `SECRET_KEY` | Always. The API will not start with the example value unless `DEBUG=true` |
| `FRONTEND_URL`, `ALLOWED_ORIGINS` | Emailed links, and the browser being allowed to call the API |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET` | Receiving messages. Unsigned webhooks are rejected |
| `RAZORPAY_*` | Payments: API keys, webhook secret and six plan ids |
| `SMTP_*`, `EMAIL_FROM` | Password reset and reminder emails |
| `R2_*` | Optional. Keeps received files after Meta deletes them |

`docker-compose.yml` also reads `POSTGRES_PASSWORD` from a `.env` file next to it. Set it before the
first production start: Postgres stores it when the database is created.

### 3. Start with Docker

```bash
make prod   # nginx on port 80, everything else private
make dev    # hot reload, frontend on 3000 and API on 8000
make seed   # optional demo data: acme-furniture / raj@acmefurniture.com / demo1234
```

Database migrations run every time the backend starts. The bundled nginx serves plain HTTP, so put HTTPS in
front of it (a load balancer, Cloudflare or certbot) before going live. Meta only calls HTTPS webhooks.

Run the API as a single process: the live inbox keeps its WebSocket connections in memory. Celery
workers can be scaled; run exactly one `celery_beat`, which starts scheduled campaigns.

### 4. Local development (without Docker)

**Backend:**
```bash
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python scripts/migrate.py        # also upgrades databases made by older versions
python -m scripts.seed           # optional demo data
uvicorn app.main:app --reload --port 8000
```

In two more terminals, for campaigns and scheduled work:
```bash
celery -A app.core.celery_app worker --loglevel=info -Q celery,campaigns
```
```bash
celery -A app.core.celery_app beat --loglevel=info
```

**Frontend:**
```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

**Tests** (need Postgres, and an empty database whose name contains `test`):
```bash
cd backend && pip install pytest pytest-asyncio
createdb -h localhost -U postgres wapisend_test
pytest
```

---

## API Reference

### Auth
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/auth/signup` | Register tenant + owner |
| POST | `/api/auth/login` | Login → JWT tokens |
| POST | `/api/auth/refresh` | Refresh access token |
| POST | `/api/auth/password-reset/request` | Request reset email |
| POST | `/api/auth/password-reset/confirm` | Confirm reset |

### Leads
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/leads/` | List leads (filterable) |
| GET | `/api/leads/stats` | Pipeline stage counts |
| POST | `/api/leads/` | Create lead |
| PATCH | `/api/leads/{id}` | Update stage/notes |
| DELETE | `/api/leads/{id}` | Delete lead |

### Campaigns
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/campaigns/` | List campaigns |
| POST | `/api/campaigns/` | Create campaign |
| PATCH | `/api/campaigns/{id}` | Update draft |
| POST | `/api/campaigns/{id}/send` | Send now, or resume a paused one |
| DELETE | `/api/campaigns/{id}` | Delete campaign |

### WhatsApp
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/whatsapp/webhook` | Meta webhook verification |
| POST | `/api/whatsapp/webhook` | Receive messages/status |
| GET | `/api/whatsapp/accounts` | List WA accounts |
| POST | `/api/whatsapp/accounts` | Connect WA account |

### Contacts
| Method | Endpoint | Description |
|---|---|---|
| GET, POST | `/api/contacts/` | List (search, tag) and add |
| PATCH, DELETE | `/api/contacts/{id}` | Update or delete |
| GET | `/api/contacts/tags` | Tags in use |
| POST | `/api/contacts/import/csv` | CSV import |

### Inbox
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/chat/conversations` | List, with status, unread, assigned and search filters |
| GET, POST | `/api/chat/conversations/{id}/messages` | History; send a reply or internal note |
| POST | `/api/chat/conversations/{id}/media` | Send a file |
| GET | `/api/chat/messages/{id}/media` | Download an attachment |
| POST | `/api/chat/conversations/{id}/takeover`, `/handback` | Pause or resume the bot |
| PATCH | `/api/chat/conversations/{id}/assign`, `/status` | Assign, resolve |
| WS | `/api/chat/ws/{tenant_id}` | Live updates |

### Bot
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/bot/templates` | Ready-made flows |
| POST | `/api/bot/flows/from-template` | Start from one |
| POST | `/api/bot/flows/{id}/save`, `/activate`, `/test` | Edit, go live, try without sending |

### Billing
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/subscriptions/create`, `/verify-payment`, `/cancel` | Razorpay checkout |
| POST | `/api/subscriptions/webhook` | Razorpay events |

### Analytics
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/analytics/dashboard` | Key metrics |
| GET | `/api/analytics/agent-performance` | Per-agent stats |
| GET | `/api/analytics/faq-performance` | FAQ hit counts |

---

## Database Schema (Core Tables)

```
tenants          — Company workspaces (multi-tenant root)
users            — Agents, admins, owners per tenant
whatsapp_accounts — Meta WABA connections
contacts         — WhatsApp contacts per tenant
conversations    — Bot/agent conversation threads
messages         — All messages (inbound + outbound)
bot_flows        — Menu bot flow JSON
faqs             — FAQ question/answer/keywords
forms            — Lead form definitions
form_fields      — Individual form fields
form_responses   — Submitted form data
leads            — Lead pipeline records
campaigns        — Broadcast campaign records
subscriptions    — Razorpay billing per tenant
```

---

## MVP Development Phases

### Phase 1 — Foundation
- [x] Multi-tenant architecture
- [x] JWT auth (signup, login, refresh, password reset)
- [x] Role-based access (owner / admin / agent)
- [x] WhatsApp Cloud API integration
- [x] Webhook ingestion + message storage
- [x] Full database schema

### Phase 2 — Automation
- [x] Menu bot builder (visual flow editor)
- [x] FAQ engine management UI
- [x] Dynamic lead form builder
- [x] Form → Contact → Lead pipeline

### Phase 3 — Live Chat
- [x] Real-time inbox (WebSocket)
- [x] Agent assignment + takeover
- [x] Internal notes
- [x] Conversation history

### Phase 4 — Growth
- [x] Broadcast campaigns
- [x] Razorpay subscription billing
- [x] Analytics dashboard
- [x] Template management

### Phase 5 — White Label
- [x] Custom domain support
- [x] Logo + theme customization
- [x] Email branding

---

## Pricing Plans

| Plan | Price | Agents | Conversations | Numbers |
|---|---|---|---|---|
| Starter | ₹999/mo | 2 | 1,000 | 1 |
| Growth | ₹2,499/mo | 10 | 10,000 | 3 |
| Enterprise | ₹6,999/mo | Unlimited | Unlimited | Unlimited |

---

## WhatsApp Webhook Setup

1. Go to [Meta Developer Portal](https://developers.facebook.com)
2. Create a WhatsApp app
3. Add webhook URL: `https://yourdomain.com/api/whatsapp/webhook`
4. Set verify token to match `WHATSAPP_VERIFY_TOKEN` in `.env`, and put the app's **App Secret** in `WHATSAPP_APP_SECRET`
5. Subscribe to the `messages` field (it includes delivery and read receipts)
6. Connect the number in the app under Settings → WhatsApp Account

## Razorpay Setup

1. Create six subscription plans (three plans, monthly and annual) and copy their ids into `RAZORPAY_PLAN_*`
2. Add the webhook `https://yourdomain.com/api/subscriptions/webhook` with the `subscription.*` events
3. Put that webhook's own secret in `RAZORPAY_WEBHOOK_SECRET`

A workspace whose trial or plan has ended keeps its inbox but cannot send campaigns.

## White Label

Set the logo, colour and domain under Settings. Point the customer's domain at the server with a CNAME
record, add it to `ALLOWED_ORIGINS` if the API is on another host, and issue an HTTPS certificate for it.
`/login?workspace=<slug>` shows the same branding without a domain.

---

## Roadmap

### V2 — AI Layer
- OpenAI / Claude integration
- AI FAQ answering
- Lead qualification bot
- RAG over knowledge base (PDFs, websites)

### V3 — Multi-Agent Platform
- Sales Agent, Support Agent, Marketing Agent
- Workflow automation (n8n-style)
- Omnichannel (Instagram, Email)
- Voice AI
