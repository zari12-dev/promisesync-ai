# Deploying PromiseSync AI

Free, and no payment card is needed anywhere:

| Part | Host | Cost |
| --- | --- | --- |
| Database | Supabase — the one you already have | Free |
| API | Render, Docker web service | Free |
| Frontend | Vercel | Free |

Everything deploys from this GitHub repository. Nothing is built on your machine.

---

## 1. Generate the production encryption key

**Do not reuse the development key.** Generate a separate one:

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep it somewhere safe. It encrypts the ERP and meeting tokens, and if it is lost
every connection has to be re-authorised.

## 2. Deploy the API to Render

1. render.com → sign up with GitHub
2. **New → Blueprint** → pick this repository. It reads `render.yaml`

> **If Render asks for a payment card, stop and check the runtime.** It demands
> one before it will run a **Docker** service. `render.yaml` therefore uses
> Render's native Python runtime, which needs no card — the app is plain FastAPI
> installed with pip, so Docker bought us nothing here. `backend/Dockerfile` is
> kept for hosts that do want one. If you are still asked, create the service by
> hand instead: **New → Web Service**, root directory `backend`, runtime Python,
> build `pip install -r requirements.txt`, start
> `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
3. Render will ask for the values marked `sync: false`. Fill in:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | the same Supabase URL as in `backend/.env` |
| `ENCRYPTION_KEY` | the key from step 1 |
| `FRONTEND_ORIGIN` | leave blank for now — step 4 fills it in |
| `QUICKBOOKS_CLIENT_ID` / `_SECRET` | from developer.intuit.com |
| `ZOOM_CLIENT_ID` / `_SECRET` | from marketplace.zoom.us |
| `GOOGLE_CLIENT_ID` / `_SECRET` | from Google Cloud |
| the `*_REDIRECT_URI` entries | step 5 |

4. Deploy. Note the URL, e.g. `https://promisesync-api.onrender.com`

The start command runs `alembic upgrade head` before launching the server, so the
schema is migrated on every deploy. The free tier gives you no shell, and the
alternative is a schema that silently lags the code.

**Check it:** open `https://your-api.onrender.com/health/ready`. It should answer
`{"status":"ready","database":"ok"}` — which also proves it reached Supabase.

## 3. Deploy the frontend to Vercel

1. vercel.com → sign up with GitHub (no card)
2. **Add New → Project** → this repository
3. Set **Root Directory** to `frontend`
4. Environment variable: `NEXT_PUBLIC_API_URL` = your Render URL, no trailing slash
5. Deploy. Note the URL, e.g. `https://promisesync.vercel.app`

> **Vercel's free Hobby plan is for non-commercial use only.** Fine while you are
> building and demonstrating. Before charging anyone, move to Vercel Pro or to
> Cloudflare Pages, whose free tier permits commercial use. The project builds the
> same way on either.

## 4. Point them at each other

In Render, set `FRONTEND_ORIGIN` to your Vercel URL and redeploy.

This matters twice over: it is the CORS allow-list, **and** the API and the frontend
are now on different sites, so the session cookie is issued `SameSite=None; Secure`.
That is automatic — `ENVIRONMENT=production` decides it — but the browser will only
send the cookie back to an origin CORS already permits.

## 5. Update every redirect URI

Each provider must point at the **deployed** API, not localhost. Set these in Render
and on each provider's own settings page — they must match exactly:

```
https://your-api.onrender.com/api/connectors/quickbooks/callback
https://your-api.onrender.com/api/connectors/zoom/callback
https://your-api.onrender.com/api/connectors/google_meet/callback
https://your-api.onrender.com/api/connectors/netsuite/callback
```

## 6. Turn on email (optional, but password reset needs it)

Without this, `EMAIL_BACKEND` stays `console` and reset links are only written to the
Render logs — usable by you, not by a customer.

The free way: a **Resend** account gives a free monthly allowance and works over HTTPS,
which matters because many hosts block outbound SMTP. In Render add:

    EMAIL_BACKEND=resend
    RESEND_API_KEY=...
    EMAIL_FROM=PromiseSync AI <noreply@your-verified-domain>

Resend only sends from a domain you have verified with them. With no domain, keep
`console` until you have one.

## 7. Keep it awake

A free web service sleeps after about 15 minutes idle and takes roughly a minute to
answer the next request. That is survivable for a demo and **not** survivable while
an app reviewer at Intuit or Zoom is clicking through.

`.github/workflows/keep-awake.yml` pings `/health/ready` every ten minutes. Turn it
on by setting one repository variable:

**Settings → Secrets and variables → Actions → Variables → New** 
Name `API_URL`, value your Render URL.

It uses about 4,300 of the 750 monthly service hours, so it fits comfortably, and it
keeps Supabase from pausing itself as well.

---

## What this free setup cannot do

Worth knowing before you promise anything to a customer:

- **Webhooks are not reliable.** Transcripts would arrive by themselves if Zoom
  could call us the moment one is ready, but a sleeping service does not answer in
  time. Until the API is on a paid instance, syncing stays manual.
- **The first request after a quiet spell is slow** — about a minute.
- **5 GB of bandwidth a month** on Render's free tier.
- **Vercel Hobby forbids commercial use.**

Around $7 a month on Render removes the first three. Nothing in the code changes.

## Before a real customer

- `ALLOW_OPEN_SIGNUP` is already `false` in `render.yaml`. Leave it that way; people
  join with an invite code
- QuickBooks needs **production** keys from Intuit's app review, and
  `QUICKBOOKS_ENVIRONMENT=production`
- The Zoom app must be published on the Marketplace
- The Google consent screen must be verified
- The Azure app registration must be **multitenant**

All four are review queues measured in weeks. Submit them as soon as the deployed
URL exists, because they run while you build everything else.
