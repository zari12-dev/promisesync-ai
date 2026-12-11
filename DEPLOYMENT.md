# Deploying PromiseSync AI

Free, and **no payment card anywhere**:

| Part | Where | Cost |
| --- | --- | --- |
| Database | Supabase — the one you already have | Free |
| API | Render web service, root directory `backend` | Free |
| App | Vercel project, root directory `frontend` | Free |

One repository, two hosts. `render.yaml` at the root describes the API, so Render
reads it and you fill in only the secrets.

> **Why the API moved off Vercel.** Vercel runs Python as a serverless function,
> which refuses any request body over 4.5 MB before your code sees it, and gives
> no startup moment to run migrations in. Render runs an ordinary process: uploads
> go to 10 MB and `alembic upgrade head` runs on every boot. `backend/vercel.json`
> and `backend/index.py` are still in the repository and still work, if you ever
> want to go back.

---

## What Render's free plan changes

| | What it means |
| --- | --- |
| **It sleeps** | After 15 minutes with no traffic the service spins down. The next request wakes it, and that takes about a minute. The person sees a page that hangs, then works. **Open the API yourself a minute before any demo.** |
| **The disk is temporary** | Anything written to the filesystem is lost on restart. Nothing here depends on it: uploaded documents live in the database. |
| **Monthly hours** | Run out of free instance hours and every free service of yours stops until the next month. |

---

## 1. Generate the production encryption key

**Do not reuse the development key.**

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep it safe. It encrypts the ERP and meeting tokens; lose it and every customer
has to reconnect everything.

## 2. Deploy the API to Render

1. [render.com](https://render.com) → sign up **with GitHub** (no card)
2. **New → Blueprint**, pick this repository. Render finds `render.yaml` and
   proposes one web service, `promisesync-api`
3. It asks for every value marked `sync: false`. The ones you must give now:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | your Supabase connection string |
| `ENCRYPTION_KEY` | from step 1 |
| `FRONTEND_ORIGIN` | your Vercel URL — add it after step 3, then redeploy |
| `ADMIN_EMAILS` | your own address, comma separated for more |

Leave the rest empty for now; the connectors simply report themselves as not
configured until you fill them in.

4. Deploy. Migrations run on start, so there is no separate migration step.
   Note the URL, e.g. `https://promisesync-api.onrender.com`

**Check it:** open `https://your-api.onrender.com/health/ready`. You want
`{"status":"ready"}`. The first open after a quiet spell takes about a minute.

If the deploy fails, read the log: a missing `DATABASE_URL` or a wrong one is by
far the most common cause, and `alembic upgrade head` says so plainly.

## 3. Deploy the app to Vercel

1. [vercel.com](https://vercel.com) → sign up **with GitHub** (no card)
2. **Add New → Project** → this repository
3. **Root Directory → `frontend`**
4. Environment variables:

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | your Render URL, **no trailing slash** |
| `NEXT_PUBLIC_MAX_UPLOAD_MB` | `10` — must match `MAX_UPLOAD_MB` on the API |

5. Deploy. Note the URL, e.g. `https://promisesync.vercel.app`

Set those variables **before** deploying: Next.js bakes `NEXT_PUBLIC_*` values in at
build time, so adding them afterwards means redeploying.

## 4. Point them at each other

In Render, set `FRONTEND_ORIGIN` to your Vercel URL and redeploy.

This matters twice over: it is the CORS allow-list, **and** the two are different
sites, so the session cookie goes out `SameSite=None; Secure`. That part is
automatic — `ENVIRONMENT=production` decides it — but the browser only returns the
cookie to an origin CORS already permits. Get this wrong and everyone silently
appears signed out, with no error anywhere.

## 5. Update every redirect URI

Each provider must point at the **Render** API. Set these in Render's environment
variables *and* on each provider's own settings page — they must match exactly:

```
https://your-api.onrender.com/api/connectors/quickbooks/callback
https://your-api.onrender.com/api/connectors/zoom/callback
https://your-api.onrender.com/api/connectors/google_meet/callback
```

> **This is what finally kills the tunnel.** Zoom refuses a `localhost` redirect,
> which is why a development machine needs a cloudflared tunnel whose address
> changes every time it restarts. Render's address is permanent, so Zoom's
> redirect URL is set once and never again.

## 6. Point the recording watcher at the deployed API

The watcher runs on the manager's own computer, not on Render — the whole point is
that a free-plan recording never leaves that computer until it is sent. Give it the
deployed address:

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe scripts\watch_recordings.py --api https://your-api.onrender.com
```

Its token is created on the Recording page and belongs to one computer. A watcher
that cannot reach the API keeps the recording and retries; it never deletes
anything it has not successfully sent.

## 7. Turn on email

Until you do, `EMAIL_BACKEND` stays `console` and password-reset links are only
written to the Render logs — readable by you, useless to a customer.

The free route is **Resend**. In Render add:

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
5. Add the three variables above in Render, then redeploy

### Then prove it actually sends

Do not assume. A reset link nobody receives looks exactly like one that worked —
the endpoint answers 202 either way, deliberately.

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe scripts\check_email.py you@yourdomain.com
```

Run it with the same values you put in Render. It prints the settings in force, sends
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

Push to GitHub. Render and Vercel each redeploy themselves, and Render runs the
migrations on the way up.

## Before a real customer

- `ALLOW_OPEN_SIGNUP=false` — people join with an invite code
- QuickBooks needs **production** keys, which Intuit grants only after its app
  assessment, and `QUICKBOOKS_ENVIRONMENT=production`
- **The Zoom app must be published**, or the people you want to connect added as
  test users. An unpublished app can only be authorised from inside the developer's
  own Zoom account — this catches everyone out, and it catches them on the day of
  the demo
- Google Meet transcripts need a paid Google Workspace. A free Gmail account can
  show live captions and will never produce a saved transcript, whatever the code
  does
- The Google consent screen must be verified
- Render's free plan sleeps. A paid instance is the fix, and it changes no code

## What this setup still cannot do

- **Webhooks for transcripts.** Zoom can call us when a cloud transcript is ready,
  but that is a paid-plan feature, and the free-plan path goes through the watcher
  instead.
- **Starting the watcher by itself.** It is run by hand today. Making it start with
  the computer is the remaining piece.
