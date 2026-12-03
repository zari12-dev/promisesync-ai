# PromiseSync AI

Checks each supplier invoice against the purchase order, the deals agreed in emails and meetings, and the invoice PDF. Overbilled or unclear invoices go to a person, and every decision is recorded in an audit trail.

## Structure

- `backend/` - Python + FastAPI
- `frontend/` - Next.js + TypeScript + Tailwind

## Running it

Two processes. Start the backend first.

### Backend

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in `DATABASE_URL`, then create the tables:

```powershell
alembic upgrade head
```

```powershell
uvicorn app.main:app --reload
```

It listens on `http://localhost:8000`. Interactive API docs are at `/docs`.

### Frontend

```powershell
cd frontend
npm install
```

Copy `.env.example` to `.env.local` (it only holds `NEXT_PUBLIC_API_URL`), then:

```powershell
npm run dev
```

Open `http://localhost:3000`.

### Tests

```powershell
cd backend
pytest
```

## How a document becomes a verdict

1. **Upload** `.csv` purchase orders, `.vtt` call transcripts and `.pdf` invoices on `/upload`. They are read in that order whatever order you drop them in, so an invoice is always matched against data that is already saved.
2. **Parsers** turn each file into the schemas in `app/schemas/`: `po_csv.py`, `invoice_pdf.py`, `transcript.py`.
3. **Extraction** (`app/extraction/deals.py`) finds credits, shortfalls and percentage discounts in the supplier's own words. A deal is only created when the quote appears word for word in the transcript.
4. **Rules** (`app/rules/matching.py`) decide the status. The first rule that matches wins: no PO, overbilled, a deal neither firm nor accepted, low read confidence, underbilled, otherwise verified.
5. **Review** on `/invoices/{invoice_number}`: the arithmetic, the matched purchase order, every deal with its quote, and the one decision the status allows.
6. **Audit** on `/audit`: every document read, deal found, match computed and decision taken. Rows are only added, never changed.

## Organisations and accounts

Create an account at `/signup`, then sign in at `/login`. Signing up either starts a
new organisation by naming it, or joins a colleague's with the invite code they share
from the **Invite a colleague** button.

An organisation is one customer's workspace. Purchase orders, invoices, deals,
decisions and audit lines all carry `org_id`, and **every query filters on it**, so a
new organisation opens on an empty ledger and one customer can never read another's
books. Uniqueness is per organisation too: two customers may both have a `PO-104`, and
the same supplier invoice may exist in both workspaces without colliding.

Anyone holding an organisation's invite code can join it, so treat it like a password. Your name is recorded as
`decided_by` on every decision you make, and as the `actor` on the matching audit
lines — it is taken from your signed-in account, never from a form field, so a
decision cannot be recorded under someone else's name.

The session is an httpOnly cookie, so page scripts can never read it. Signing out
deletes the session row server-side, not just the cookie. Passwords are hashed with
Argon2id, and only the SHA-256 of a session token is stored.

Passwords are refused if they are shorter than 8 characters, among the most commonly
guessed, built from your email address, or made of too few distinct characters. Change
yours at `/account`, which signs every other browser out — a password is usually changed
because it may have leaked.

Failed sign-ins are counted per email and per address over a rolling 15 minutes: 8
failures locks that email out, 20 from one address locks the address. A lockout blocks
the correct password too, otherwise it would only inconvenience the real owner.

## Connecting an ERP

Purchase orders can come straight from an accounting system instead of a CSV upload.
Connect one at `/connections`; invoices are re-checked automatically against whatever
arrives. The connection is read-only — nothing is ever written back to your books.

QuickBooks Online is wired up. To enable it, create an app at
https://developer.intuit.com and put its values in `backend/.env`:

| Setting | Where it comes from |
| --- | --- |
| `QUICKBOOKS_CLIENT_ID` | the app's **Keys & credentials** page |
| `QUICKBOOKS_CLIENT_SECRET` | the same page |
| `QUICKBOOKS_REDIRECT_URI` | you add it there; it must match exactly |
| `QUICKBOOKS_ENVIRONMENT` | `sandbox` while testing, `production` once live |
| `ENCRYPTION_KEY` | generate it, see `.env.example` |

Tokens are encrypted with `ENCRYPTION_KEY` before being stored, and only the access
token is refreshed automatically — Intuit rotates the refresh token on every refresh, so
the new one replaces the old. Changing `ENCRYPTION_KEY` makes stored tokens unreadable
and every connection has to be re-authorised.

A QuickBooks purchase order can hold many lines while ours carries one item, so the
first goods line supplies the description, quantity and unit price while the order total
comes from the order itself. For a multi-line order the shortfall rule, which multiplies
unit price by the units missing, is therefore approximate.

### NetSuite

Also wired up, through the same framework. It differs in one structural way: every
NetSuite URL contains the customer's own **Account ID**, so the app asks for it on the
Connections page before the handshake starts. NetSuite writes it as `1234567` or
`1234567_SB1`; the host name needs `1234567-sb1`, which the connector converts.

In a NetSuite account, create the integration and put its two values in `backend/.env`:

| Setting | Where it comes from |
| --- | --- |
| `NETSUITE_CLIENT_ID` | Setup → Integration → Manage Integrations → New → Client ID, shown **once** |
| `NETSUITE_CLIENT_SECRET` | the same screen, also shown **once** |
| `NETSUITE_REDIRECT_URI` | you enter it on that integration record; it must match exactly |

On the integration record tick **OAuth 2.0**, **Authorization code grant** and the
**REST Web Services** scope. Under Setup → Company → Enable Features → SuiteCloud,
**REST Web Services** and **OAuth 2.0** must be on, and the role the person signs in
with needs permission to view purchase orders and to run SuiteQL.

Orders are read with SuiteQL rather than a purchase-order endpoint, so the field mapping
lives in a query in `app/connectors/netsuite.py` and may need adjusting to a particular
account's configuration. One row comes back per order line; the first line of each order
supplies the item, quantity and unit price, and the total stays the order's own.

Serving several customers from one integration record needs an Intuit-style partner
arrangement with NetSuite; for a single account, the credentials above are that account's
own.

**Signup is currently open** — anyone who can reach the API can register. That is
fine on localhost, but it must be closed before this is deployed anywhere.
