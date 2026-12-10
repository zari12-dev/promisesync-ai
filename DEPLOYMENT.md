# Deploying PromiseSync AI

Everything on **Vercel**, free, and no payment card:

| Part | Where | Cost |
| --- | --- | --- |
| Database | Supabase — the one you already have | Free |
| API | Vercel project #1, root directory `backend` | Free |
| App | Vercel project #2, root directory `frontend` | Free |

Two projects from one repository. Vercel runs the API as a Python function and
the app as Next.js.

> **Vercel's free Hobby plan is for non-commercial use only.** Fine while you are
> building and demonstrating. Before charging anyone you need Vercel Pro, or move
> the API to a host you pay for. Nothing in the code changes either way.

`render.yaml` and `backend/Dockerfile` are still in the repository if you ever want
Render or a container host instead. Nothing here depends on them.

---

## What serverless changes

Three things are genuinely different from an ordinary server. None is a bug, and
each is handled:

| | What it means |
| --- | --- |
| **4 MB uploads** | Vercel refuses any request body over 4.5 MB *before* your code runs, so the app's own limit is 4 MB and the browser checks the size first. The person gets a sentence naming the file, not a bare "413". |
| **Migrations are a step you take** | There is no startup moment, so `alembic upgrade head` cannot run on boot. You run `scripts/migrate.py` yourself, before deploying code that needs the new tables. |
| **Cold starts** | The first request after a quiet spell takes a few seconds. |

Uploaded documents are stored in the database, not on disk, which is what makes a
read-only host workable at all.

---

## 1. Generate the production encryption key

**Do not reuse the development key.**

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep it safe. It encrypts the ERP and meeting tokens; lose it and every customer
has to reconnect everything.

## 2. Migrate the database

Do this **before** the first deploy, and again whenever a migration is added.

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe scripts\migrate.py
```

It prints which database it is pointed at — password masked — and what it is about
to apply, then asks. Against a different database, pass `--url "postgresql://..."`.

## 3. Deploy the API

1. vercel.com → sign up **with GitHub** (no card)
2. **Add New → Project** → this repository
3. **Root Directory → `backend`** ← the important one
4. Vercel detects Python. Leave the build settings alone
5. Add these environment variables:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | the same Supabase URL as in `backend/.env` |
| `ENCRYPTION_KEY` | from step 1 |
| `ENVIRONMENT` | `production` |
| `ALLOW_OPEN_SIGNUP` | `false` |
| `ADMIN_EMAILS` | your own address — who may decide access requests |
| `MAX_UPLOAD_MB` | `4` |
| `FRONTEND_ORIGIN` | leave blank — step 5 fills it |

`ADMIN_EMAILS` is comma-separated. Leave it out and nobody can review access
requests, which is the safe way round but means the `/request-access` queue is
never read — so set it to at least your own address.

6. Deploy. Note the URL, e.g. `https://promisesync-api.vercel.app`

**Check it:** open `https://your-api.vercel.app/health/ready`. You want
`{"status":"ready","database":"ok"}` — which also proves it reached Supabase.

If you get a 404 instead, Vercel did not find the entrypoint. Add a
`backend/pyproject.toml` containing exactly:

```toml
[tool.vercel]
entrypoint = "index:app"
```

## 4. Deploy the app

1. **Add New → Project** → the same repository again
2. **Root Directory → `frontend`**
3. Environment variables:

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | your API URL from step 3, **no trailing slash** |
| `NEXT_PUBLIC_MAX_UPLOAD_MB` | `4` — must match `MAX_UPLOAD_MB` on the API |

4. Deploy. Note the URL, e.g. `https://promisesync.vercel.app`

Set those variables **before** deploying: Next.js bakes `NEXT_PUBLIC_*` values in at
build time, so adding them afterwards means redeploying.

## 5. Point them at each other

In the **API** project, set `FRONTEND_ORIGIN` to your app URL and redeploy.

This matters twice over: it is the CORS allow-list, **and** the two are different
sites, so the session cookie goes out `SameSite=None; Secure`. That part is
automatic — `ENVIRONMENT=production` decides it — but the browser only returns the
cookie to an origin CORS already permits. Get this wrong and everyone silently
appears signed out.

## 6. Update every redirect URI

Each provider must point at the **deployed** API. Set these in the API project's
environment variables *and* on each provider's own settings page — they must match
exactly:

```
https://your-api.vercel.app/api/connectors/quickbooks/callback
https://your-api.vercel.app/api/connectors/zoom/callback
https://your-api.vercel.app/api/connectors/google_meet/callback
https://your-api.vercel.app/api/connectors/netsuite/callback
```

## 7. Turn on email

Until you do, `EMAIL_BACKEND` stays `console` and password-reset links are only
written to the Vercel logs — readable by you, useless to a customer.

The free route is **Resend**: it works over HTTPS, which matters because serverless
functions cannot hold SMTP connections open well. In the API project add:

```
EMAIL_BACKEND=resend
RESEND_API_KEY=...
EMAIL_FROM=PromiseSync AI <noreply@your-verified-domain>
```

Resend only sends from a domain you have verified with them. With no domain, leave
it as `console`.

### Step by step

1. Sign up at [resend.com](https://resend.com) — free tier, no card, 3,000 messages
   a month
2. **Domains → Add Domain** → enter a domain you own
3. Copy the DNS records it shows (an MX, and TXT records for SPF and DKIM) into your
   domain registrar. Verification usually lands within the hour
4. **API Keys → Create API Key** → sending permission is enough
5. Add the three variables above to the API project in Vercel, then **Redeploy**

### Then prove it actually sends

Do not assume. A reset link nobody receives looks exactly like one that worked —
the endpoint answers 202 either way, deliberately.

```bash
cd backend
.venv/Scripts/python.exe scripts/check_email.py you@yourdomain.com
```

Run it with the same values you put in Vercel. It prints the settings in force, sends
one real message, and on failure names the usual causes — wrong key, unverified
sender domain, DNS not live yet.

**No domain of your own?** Resend lets you send to *your own* address without one,
which is enough to test. It will not reach a customer, so keep `console` until the
domain is verified — that way the link at least lands in the logs where you can read
it out to someone, rather than vanishing.

**If the provider goes down**, nothing breaks: sending never raises. A reset silently
logs the failure (and still answers 202, so it cannot be used to discover who has an
account), and an approved company stays approved — the screen tells the reviewer the
invite code needs passing on by hand.

---

## Deploying again, later

1. If you added a migration: run `scripts/migrate.py` **first**
2. Push to GitHub — both projects redeploy themselves

Never let a deploy that needs a new table go out before the migration.

## Before a real customer

- `ALLOW_OPEN_SIGNUP=false` — people join with an invite code
- QuickBooks needs **production** keys from Intuit's review, and
  `QUICKBOOKS_ENVIRONMENT=production`
- The Zoom app must be published on the Marketplace
- The Google consent screen must be verified
- The Azure app registration must be **multitenant**
- Vercel Pro, or another host for the API, because Hobby forbids commercial use

The four review queues take weeks. Submit them the day the URL exists, because they
run while you build everything else.

## What this setup still cannot do

- **Webhooks for transcripts.** Zoom can call us when a transcript is ready, but a
  cold function and the review queues mean syncing stays manual for now.
- **Uploads over 4 MB.** A scanned invoice larger than that has to be reduced
  first — black and white, or a lower resolution. Lifting this means uploading
  straight to object storage instead of through the API, which is real work.
