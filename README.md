# PromiseSync AI

Checks each supplier invoice against the purchase order, the deals agreed in emails and meetings, and the invoice PDF. Overbilled or unclear invoices go to a person, and every decision is recorded in an audit trail.

## Structure

- `backend/` - Python + FastAPI
- `frontend/` - Next.js + TypeScript + Tailwind

## Testing it by hand

See [TESTING.md](TESTING.md) — every feature, where to find it, what to do and what you
should see, in an order that builds on itself. It also says plainly what cannot be
tested until the app is deployed.

## Deploying

See [DEPLOYMENT.md](DEPLOYMENT.md). Two Vercel projects — the API and the app — plus
the Supabase database, free and with no payment card. It also explains what being
serverless changes: 4 MB uploads, migrations as a deliberate step, and cold starts.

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
3. **Extraction** (`app/extraction/`) finds credits, shortfalls and percentage discounts in the supplier's own words. A deal is only created when the quote appears word for word in the transcript. Two finders run: `deals.py` by rule, and `ai.py` with a language model when one is configured.
4. **Rules** (`app/rules/matching.py`) decide the status. The first rule that matches wins: no PO, overbilled, a deal neither firm nor accepted, low read confidence, underbilled, otherwise verified.
5. **Review** on `/invoices/{invoice_number}`: the arithmetic, the matched purchase order, every deal with its quote, and the one decision the status allows.
6. **Audit** on `/audit`: every document read, deal found, match computed and decision
   taken. The table is append-only, enforced by database triggers rather than by
   convention: UPDATE and DELETE are both refused, including from a direct connection.

### When a deal cannot be priced

A shortfall is priced as the missing units times a unit price. On a single-line order
that is exact. On an itemised order — which is what an ERP connector usually returns —
"we only have 90 units" does not say which line it refers to, and the lines have
different prices.

Rather than produce a figure it cannot stand behind, the invoice is held with reason
`AMBIGUOUS_DEAL` and **no expected amount or variance is shown**. This check runs before
the overbilled rule, so an invoice is never accused of being overbilled against an
expected amount that silently dropped a deduction. Flat credits and percentage discounts
are unaffected: neither needs to know which line it applies to.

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

## Evidence and proof

Every uploaded file is kept, exactly as it arrived, against the organisation that
uploaded it — including files the parsers rejected, since those are often the ones
someone needs to look at. The bytes live in the `documents` table: for invoice PDFs and
CSV exports that is simpler than a second system to configure, and it inherits the
database's backups. Nothing but that table reads the bytes, so moving to object storage
later is a change in one place.

`GET /api/invoices/{invoice_number}/proof.html` produces an **audit proof**: one
self-contained page holding the invoice, the matched purchase order, every deal with its
verbatim quote, the arithmetic, the decision, the SHA-256 of each source file, the audit
trail, and the thresholds the rules applied. No stylesheet, script or font is fetched, so
it still renders years later on a machine with no network, and it prints to PDF from any
browser. `/proof` returns the same content as JSON. Generating one is itself recorded as
`AUDIT_PROOF_GENERATED`.

## Deals written in an email

`.eml` files are read alongside call transcripts. An email is turned into the same shape
as a transcript, so the deal extractor and matching rules are the ones already in use — a
promise means the same thing whether it was spoken or written.

Which side is which is decided by the sender's domain: anyone writing from your
organisation's own domain is the buyer, everyone else is the supplier. Quoted history and
signatures are dropped, so a promise is not found again in every reply that repeats it.

A promise found in a single email is **shown but not counted**, because the extractor
needs the buyer's acceptance near it and one email carries only one side. The invoice
goes to review rather than being verified automatically — the safe outcome, and the same
one an unconfirmed deal on a call produces.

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

**NetSuite credentials belong to the customer, not to this server.** Every other
provider here is one app of ours that many customers connect to. A NetSuite integration
record lives inside a customer's own account and yields a client id and secret specific
to it, so each organisation enters their own on the Connections page. They are stored
encrypted against that organisation, alongside the tokens, and the secret is never
returned by the API — not even to the organisation that supplied it.

They come from: Setup → Integration → Manage Integrations → New → Client ID and Client
Secret, both shown **once**. The redirect URI goes on that same integration record and
must match `NETSUITE_REDIRECT_URI` exactly.

`NETSUITE_CLIENT_ID` and `NETSUITE_CLIENT_SECRET` in `.env` remain as an optional
fallback, for running against a single NetSuite account or through a partner
integration that works across accounts.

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

## Meetings and calls

Microsoft Teams and Google Meet can be connected so transcripts arrive by
themselves. Zoom is deliberately not among them: see below. A fetched
transcript is turned into the same shape an uploaded `.vtt` produces, then handed to the deal extractor and matching rules already in use — a
promise means the same thing however it reached us. The transcript itself is kept as
evidence, and re-syncing the same meeting adds nothing.

| Platform | App registration | Hard requirement |
| --- | --- | --- |
| **Google Meet** | Google Cloud project with the Meet API enabled, plus an OAuth client | Workspace plan that includes transcripts |
| **Microsoft Teams** | Azure app registration | See below — this one is different |

**Teams does not redirect anyone.** Reading a transcript needs the Graph *application*
permission `OnlineMeetingTranscript.Read.All`, which no user can consent to, so there is
no consent screen to send someone to. The app authenticates as itself against a tenant,
and you enter the tenant ID instead of approving a link.

Admin consent alone is not enough, and this is the step that catches almost everyone: a
Teams administrator must also create and grant an application access policy, or Graph
answers 403 even though the permission shows as granted.

    New-CsApplicationAccessPolicy -Identity PromiseSync -AppIds "<client-id>"
    Grant-CsApplicationAccessPolicy -PolicyName PromiseSync -Global

**Real transcripts have no header.** The uploaded-file parser expects a hand-written
`NOTE Teams call, ... Buyer: ... Supplier: ...` line, which no platform writes. The
metadata comes from the API response instead, and `app/parsers/meeting_transcript.py`
joins the two.

**Which side is which** is a heuristic: a speaker whose display name matches someone with
an account in your organisation is the buyer, everyone else is the supplier. Someone
attending under a different display name will be read as the supplier. It fails safe — a
buyer line misread that way produces a deal with no acceptance, which is shown but not
counted, so the invoice goes to a person rather than being settled on a guess.

**Syncing is manual for now.** Transcripts appear after a meeting ends, so the clean
design is webhooks, which need a public HTTPS URL. Until this is deployed, Sync now
fetches everything since the last sync.

**Starting a new organisation** is controlled by `ALLOW_OPEN_SIGNUP`. It defaults to
true, which is right for local development. **Set it to false anywhere reachable** —
people then join an existing organisation with an invite code, which keeps working
either way.

**How a company with no colleague gets in.** An invite code is no use to somebody
who has never heard of us, so `/request-access` is the front door: they leave their
name, company and email, and nothing at all is created. An admin sees the queue at
`/access-requests` and either approves — which creates the organisation and emails
them its invite code — or declines, which sends nothing.

Who counts as an admin is `ADMIN_EMAILS`, a comma-separated list. Left empty, nobody
does: an unset admin list must never mean every signed-in customer. To everybody
else those routes answer 404 rather than 403, so finding the URL tells you nothing
about who holds the keys.

Approving never sets a password. It hands over an invite code, and the person
chooses their own — which is also why nothing breaks when `ALLOW_OPEN_SIGNUP` is
false, since joining by code always works.

## A meeting with no paid plan

Zoom, Meet and Teams each write a transcript only on a paid plan: Zoom wants Pro
or above for cloud recording, Google Meet wants Business Standard or above, and
Teams wants a work or school account. A free account gets live captions, which
are not saved.

**This is why there is no Zoom connector.** On a free plan the recording never
reaches Zoom's cloud, so there is nothing there for a connector to fetch —
connecting would have bought only meeting titles and times. The words are on the
computer that sat in the meeting, which is where the watcher below reads them
from, on any plan and at no cost. Zoom's transcript *format* is still read, and
so are recordings from a Zoom folder; it is the OAuth connection that is gone.

The words spoken in the meeting are the same words either way, and the computer
sitting in the meeting already hears them. So there is a second route that costs
nothing and sends nothing anywhere:

    .venv\Scripts\python.exe scripts\meeting_to_vtt.py "<Zoom's Audio Record folder>" ^
        --po PO-104 --buyer "Purchasing" --supplier "Northwind Office Supply"

It reads the recording with ffmpeg, transcribes it with a speech model running on
this machine, and writes the WEBVTT that `parse_transcript` already reads. Upload
that file and nothing downstream can tell which route it came by — same parser,
same extractor, same rules, same audit line.

Two things it depends on, both of which matter:

**One audio file per person.** In Zoom: Settings → Recording → "Record a separate
audio file for each participant". A deal counts only when the supplier was firm
*and* the buyer accepted, so the transcript has to say which of them spoke. Speech
models do not know, and guessing would decide a deal. One file per person is the
answer, and the person's name is in the file name already. Given a single mixed
recording the script still runs, and says plainly that it will probably find no
deal.

**Telling people they are being recorded.** Recording somebody without saying so
is illegal in much of the world, and a transcript obtained that way is worthless
as the evidence this tool exists to keep. Say it at the top of the call.

The speech model runner is deliberately not in `requirements.txt`: it is several
hundred megabytes of machine learning runtime that the deployed API would carry
and never use. Install it where you need it:

    .venv\Scripts\python.exe -m pip install faster-whisper

## Recordings that send themselves in

A manager will not open a terminal after every call, and a tool that needs
them to does not get used — which here means an invoice goes unchecked. So
setting a computer up is one visit to one page, and after that nothing.

On the **Recording** page, name the computer that hosts the meetings and
press Set up. The page gives one command to run on that machine:

    .venv\Scripts\python.exe scripts\install_watcher.py --token psw_... --api https://...

That installs the watcher to start at logon with no window, and it is the
last anybody has to think about it. `--status` says whether it is running and
when it last sent something; `--remove` stops it and forgets the credential.

### Why the watcher has a credential of its own

It runs unattended, so it cannot be asked for a password, and storing one on
a desktop machine would hand over the whole account to whoever read the file.
A signed-in session is no better: it expires after a fortnight, and it would
expire *quietly*, so recordings would simply stop arriving and the first sign
of it would be an invoice nobody could check.

So the watcher gets a credential that never expires on a timer and opens
exactly one door — handing a transcript in. It cannot read an invoice, a
decision or a supplier. That narrowness is the only reason it is reasonable
to leave the thing in a file on somebody's desktop, and it is why `uploader`
in `app/api/deps.py` is deliberately not `current_user` with a token bolted
on. Only a hash is stored, so the code is shown once; losing it costs a new
set-up and nothing else.

A computer can be switched off from the same page, which refuses anything it
sends afterwards without touching the person's own sign-in.

### Four decisions in the watcher

Each one is a way this could have failed quietly instead of loudly.

**It knows when a recording is finished, two ways.** Two readings that agree
catch a meeting that ends while it is running. "Nothing written here for a
while" catches one that was already finished before it ever looked — every
past meeting on the first run, and every meeting held while the computer was
off. With only the first rule, the first sighting of a folder could do
nothing but write down its size, so a single pass could never achieve
anything at all.

**It does not guess the order.** A folder whose name carries no order number
is reported and left alone. The number is there because the call was booked
from the order, and a recording filed against the wrong order would apply
somebody else's discount to an invoice.

**It ties each person to a side.** A recording gives names — "Tom Hale" —
while the transcript header names the supplier as a company. Nothing links
the two, so every supplier line read as "unknown" and no deal was ever found,
with a transcript that looked perfectly fine. Whoever is not us is therefore
labelled "Tom Hale (Acme Wholesale Supply)", as the platforms' own exports
do it.

**It believes the report, not the status code.** A 200 from the upload means
the file was read, not that it was kept. Treating the code as success would
mark the recording done and never look again, so a transcript the parser
refused would vanish silently. A recording is written down as handled only
once the server says it kept it.

### When the recording mixed everybody together

Zoom can write one file per person, and when it does there is nothing to work
out: the file names say who is who. A meeting recorded on a phone, or one
where that setting was never switched on, arrives as a single file with
everybody in it — and a promise needs to know who offered and who accepted.

The voices are separated on this computer (`app/parsers/diarise.py`), with
two small ONNX models and no PyTorch, no account and no API. Then one
question has to be answered: which of them is us.

**Getting that backwards is the worst thing this code can do.** The buyer
would be read as offering the discount and the supplier as accepting it — a
deal that never happened, pointing the wrong way, quoted from a real
meeting. Nobody reviewing it would see anything odd. So it is answered from
a remembered voice or not at all:

* **Our own voice is learned, not asked for.** When a per-participant
  recording comes in, the file named after us is already a clean sample. So
  it is kept while passing through, and mixed recordings start working on
  their own afterwards. Nobody reads a sentence into a microphone.
* **A match must be clear, and it must win clearly.** A speaker who merely
  sounds a bit like us is not us; and if two speakers both look like us,
  neither is chosen. A near-tie is the one case a threshold alone gets
  wrong, and there it would invert the deal half the time.
* **Unmatched means unnamed.** The speakers become "Speaker 1" and
  "Speaker 2", the header names nobody, both sides read as unknown, and no
  deal is extracted. The words are still kept, because losing a real promise
  because nobody could be named would be its own kind of failure.
* **Only our own voiceprint is stored.** Keeping suppliers' would mean
  holding biometric data about people who never agreed to it, to answer a
  question that needs exactly one voice.

The models go in `~/.promisesync/models`. Without them, one file per person
still works and a mixed recording is reported rather than guessed at.

### What it needs

One audio file per person — in Zoom, Settings → Recording → "Record a
separate audio file for each participant". A promise counts only when the
supplier was firm and the buyer accepted, so a single mixed recording cannot
produce one at all.

And everybody knowing they are being recorded. A transcript taken without
saying so is not evidence in the sense this tool means it, whatever the law
where you are.

## Logs, and finding one request again

`EMAIL_BACKEND`'s neighbour here is `ENVIRONMENT`, which also decides the log format:
a sentence per line locally, one JSON object per line in production so a hosted log
viewer can index it.

Every response carries `X-Request-ID`, and every log line from that request carries the
same id. Someone reports "it failed around three o'clock"; you ask for the reference
they were shown and find the exact request instead of guessing. An id arriving from a
proxy is kept, so one request can be followed across services.

An unhandled error returns that reference and nothing else — never a stack trace, never
the exception text. The traceback goes to the log. There is a test that fails if a
secret detail ever reaches the response body.

## Lists that do not grow without limit

The queue and the audit trail take `limit` and `offset`, capped so one request cannot
ask for a million rows, and answer with the totals in headers:

    X-Total-Count   how many rows match, ignoring the window
    X-Limit         how many were returned
    X-Offset        where this window started
    X-Has-More      "true" when another page exists

Headers rather than an envelope, so the responses stay plain arrays. The queue's window
is applied **after** the worst-first sort, not before — sorting a page instead of the
list is the usual way paging quietly reorders things. The filter tabs count by status
over the whole organisation via `/api/stats`, because counting the loaded window would
understate every tab as soon as there is a second page.

## Forgotten passwords and confirming an address

`EMAIL_BACKEND` decides how mail leaves. It defaults to **console**, which writes the
message to the log and sends nothing — so password reset works on a laptop with no
provider signed up for, and the link to click is right there in the output. Set it to
`smtp` (any mail server, including a free Gmail app password) or `resend` (an HTTP API,
for hosts that block SMTP ports) to really send.

A reset link is a way into an account, so: only its SHA-256 is stored, it expires in an
hour, it works once, asking for a new one cancels the old, and **using it signs every
session out** — the usual reason to reset is that someone else may have the old
password. `/password/forgot` answers identically whether or not the address has an
account, since saying otherwise would turn it into a way to discover who is registered,
and it is rate-limited because it sends mail.

Confirming an address is the same mechanism with a separate purpose, so neither kind of
link can do the other's job.

### When the provider has a bad minute

Sending goes through `deliver`, which **never raises**. It tries, retries a blip twice
with a short pause, and returns whether the message went; the failure is logged with
the request id rather than thrown.

That is not politeness, it is the enumeration guard again. `/password/forgot` answers
202 whether or not the address has an account — but a send only happens when the
account exists, so if a failed send raised, a real address would 500 and an unknown one
would 202. The mail provider would have become an account oracle, and only on the day
it was switched on. Approving an access request takes the same care for a different
reason: a provider outage must not un-admit a company, so the approval stands and the
reviewer is told the code needs passing on by hand.

A bad API key or an unverified sender domain is **not** retried. Those fail the same way
however often they are asked, and retrying only delays the error.

Before trusting any of it, send one for real:

```bash
.venv/Scripts/python.exe scripts/check_email.py you@yourdomain.com
```

It prints the settings in force, sends one message, and on failure names the usual
causes. A reset link nobody receives looks exactly like one that worked.

## Reading transcripts with a language model

Three regular expressions catch `we'll credit you $150` and miss `we'll knock a
hundred and fifty off the next one` — the same promise, worded differently. That gap
is what `AI_BACKEND` closes. It defaults to **none**: the rule-based extractor runs
alone, exactly as it always has. Set it to `gemini` or `anthropic` and give that
one's key to turn a model on.

Three rules hold it together, and none is optional.

**The model proposes. It never decides.** A proposal becomes a Deal only after it has
been checked against the transcript, and then goes through the same matching rules as
a rule-found deal. Nothing a model says reaches an invoice verdict unexamined.

**A quote must be in the transcript word for word.** The rule-based extractor already
works this way, and it is the defence against invention: a model that paraphrases,
embellishes or imagines a promise has its proposal dropped. It chooses which lines
matter; it does not get to write them. Quoting the buyer is dropped too, as is an
acceptance whose words are not in the file — an agreement nobody can point to did not
happen.

**AI proposals stay under the auto-apply threshold.** A deal counts only at
`MIN_CONFIDENCE` (0.90) or above. `AI_CONFIDENCE_CEILING` defaults to 0.89, and the
module caps it there regardless of the setting, so a deal a model found always reaches
a person. Raising it is a decision about money, not a tuning knob.

If both finders see the same promise, **the rules win** — a regex deal can be
re-derived from the text years later in an audit, and a model's cannot.

A model that cannot be reached costs nothing: the rule-based deals are returned alone
and the upload succeeds. Only the transcript is ever sent — never invoices, purchase
orders, amounts or the audit trail — and a test fails if anything else is attached to
the request.

To see what a model and a prompt are actually worth before paying for them:

```bash
.venv/Scripts/python.exe scripts/check_ai.py tests/fixtures/transcript_teams_PO-104.vtt
```

It prints what the rules found, what the model added, and what counts.

## Retiring an organisation

An organisation is **closed, never deleted**. Deleting is not available and never will
be: the audit trail is append-only, and a trail that could be erased would not be worth
keeping.

Closing is done at `/account`, confirmed with your password so nobody at an unlocked
screen can shut a company's workspace down. It signs everyone out at once, stops the
invite code working, and refuses any later sign-in — while every invoice, decision,
document and audit line stays exactly where it was. The closure is itself recorded in
the trail it cannot erase. A closed organisation can be reopened, which issues a fresh
invite code.
