# Testing PromiseSync AI by hand

Every feature built so far, where to find it, what to do, and what you should see.
Work top to bottom — later sections rely on data the earlier ones create.

Allow about 45 minutes for the whole thing.

Throughout: **"expected"** is what correct looks like. If you see something else, that
is a bug worth reporting, and the request id on the page or in the logs will find it.

---

## 0. Start it up

Two terminals.

**Terminal 1 — the API:**

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

**Terminal 2 — the app:**

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\frontend; npm run dev
```

Then open <http://localhost:3000>.

**Check first:** open <http://127.0.0.1:8000/health/ready>. You want
`{"status":"ready","database":"ok"}`. If the database says anything else, stop — nothing
below will work, and the problem is `DATABASE_URL` in `backend/.env`.

Leave Terminal 1 visible. Password-reset links are printed there.

### The automated tests

Before testing by hand, confirm the suite is green. It covers far more than you can
click through:

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe -m pytest -q
```

**Expected:** `349 passed`. These run against a throwaway in-memory database and never
touch your Supabase data.

---

## 1. Signing up — a company joins

**Where:** <http://localhost:3000/signup>

Make up a company name you will recognise later, for example `Acme Trial Ltd`.

| Field | What to put |
| --- | --- |
| Your name | Anything |
| Company name | `Acme Trial Ltd` |
| Email | Any address — it does not have to be real |
| Password | At least 8 characters, not a common one |

**Expected:** you land on the dashboard, signed in, with your company name in the top bar.

### Worth trying deliberately

| Try this | Expected |
| --- | --- |
| Password `password` | Refused — too common |
| A password containing your email name | Refused — it says why |
| Password of 5 characters | Refused — minimum is 8 |
| Sign up again with the same email | Refused — the address is taken |

That last one matters: two companies must never share an account.

---

## 2. Signing in, and the lockout

**Where:** <http://localhost:3000/login>

Sign out (top right), then sign back in. **Expected:** straight back to the dashboard.

**Now test the lockout.** Type the wrong password **9 times in a row**.

**Expected:** on about the 9th try the message changes from "wrong email or password" to
telling you to wait. The limit is **8 failures per email in 15 minutes**, and separately
20 per IP address.

This is what stops someone guessing passwords all night. To carry on testing, either
wait 15 minutes or use a different account.

---

## 3. Forgotten password

This is the flow a locked-out customer needs, so test it properly.

**Where:** <http://localhost:3000/login> → **"Forgotten your password?"**

1. Enter your email, press **Send the link**
2. **Expected on screen:** *"If that address has an account, a reset link is on its way."*
3. **Now look at Terminal 1.** Since `EMAIL_BACKEND=console`, the email is printed
   instead of sent. You will see a block like:

```
INFO  promisesync.email  EMAIL NOT SENT (EMAIL_BACKEND=console). It would have gone ...
------------------------------------------------------------
Hello Your Name,
  http://localhost:3000/reset-password?token=zdH84OWWilpyd...
------------------------------------------------------------
```

4. Copy that whole link into the browser
5. Choose a new password → **Expected:** you are signed in automatically

### The parts that actually matter

| Try this | Expected | Why it matters |
| --- | --- | --- |
| Enter an email with **no account** | The **same** message, and **no link** in Terminal 1 | Otherwise this becomes a way to discover who is registered |
| Use the same link a **second** time | *"That link is not valid any more"* | A link in an old mailbox must not keep working forever |
| Ask for a link **twice**, then use the **first** one | Refused | Asking again cancels the previous link |
| On the reset page, enter `password` | Refused as weak — **then use the real one, it still works** | A typo must not cost you the email |
| Sign in with the **old** password | Refused | |
| Sign in somewhere else first, then reset | That other session is signed out | Resetting usually means someone else may have had the old password |

The link is good for **one hour**.

---

## 4. Confirming an email address

There is no button for this yet in the menus, so use the API. With the app open and
signed in, press **F12 → Console** in the browser and run:

```js
await fetch("http://localhost:8000/api/auth/email/verify/resend", {method:"POST", credentials:"include"})
```

**Expected:** a confirmation link appears in Terminal 1. Open it.
**Expected:** *"Confirmed."*

Run the same command again. **Expected:** refused — already confirmed.

A reset link **cannot** be used to confirm an address, and vice versa. The two are
deliberately separate.

---

## 5. Uploading documents — the core of the product

**Where:** <http://localhost:3000/upload>

Upload **all six** files from:

```
C:\Users\Administrator\Desktop\promisesync-ai\backend\tests\fixtures\
```

| File | What it is |
| --- | --- |
| `po_export_ERP.csv` | 3 purchase orders from the accounting system |
| `transcript_teams_PO-104.vtt` | A Teams call where deals were agreed |
| `transcript_zoom_PO-120.vtt` | A Zoom call where a discount was *discussed* |
| `invoice_INV-2281_PO-104.pdf` | The supplier's invoice |
| `invoice_INV-2285_PO-111.pdf` | Another invoice |
| `invoice_INV-2294_PO-120.pdf` | Another invoice |

**Expected — a report per file:**

| File | Expected result |
| --- | --- |
| `po_export_ERP.csv` | 3 new purchase orders |
| `transcript_teams_PO-104.vtt` | **2 deals** saved for PO-104 |
| `transcript_zoom_PO-120.vtt` | **1 deal** saved for PO-120 |
| `invoice_INV-2281_PO-104.pdf` | Saved — **Overbilled** |
| `invoice_INV-2285_PO-111.pdf` | Saved — **Verified** |
| `invoice_INV-2294_PO-120.pdf` | Saved — **Pending review** |

### What it accepts

Four kinds, and the page says so: **`.csv`** purchase orders, **`.vtt`** calls,
**`.eml`** email threads, **`.pdf`** invoices.

There is no sample `.eml` in the fixtures, so to test email threads export a real one
from your mail client — in Outlook, **File → Save As → .eml**. A deal agreed in an email
is read the same way as one agreed on a call, with the sender's domain deciding who is
the buyer and who the supplier.

### Also worth trying

| Try this | Expected |
| --- | --- |
| Upload the same invoice **again** | Recognised as a duplicate, not counted twice |
| Upload a `.docx` or an image | Refused, naming what it accepts. The file picker filters these out, so choose **All files** in the dialog to force one through |
| Upload a file over **4 MB** | Refused **before** anything is sent, naming the file and its size |

**Order does not matter.** Upload the invoices first and the transcripts after — the
invoices are re-checked automatically when new evidence arrives. Worth trying, because
in real life the invoice often arrives before anyone uploads the call.

---

## 6. The dashboard

**Where:** <http://localhost:3000>

**Expected:** *"1 invoice overbilled by $150.00, and 1 more needs a look"*, with tiles
reading Open reviews **2**, Overbilled **1**, Pending review **1**.

---

## 7. The review queue

**Where:** <http://localhost:3000/invoices>

**Expected — worst first, in this order:**

| Invoice | Vendor | Billed | Expected | Difference | Status |
| --- | --- | --- | --- | --- | --- |
| INV-2281 | Acme Wholesale Supply | $1,000.00 | $850.00 | **$150.00 over** | Overbilled |
| INV-2294 | Delta Freight Co | $1,250.00 | $1,250.00 | No difference | Pending review |
| INV-2285 | Brightline Packaging | $4,200.00 | $4,200.00 | No difference | Verified |

The order is the point: the invoice that will cost you money is at the top.

Click the status tabs and the search box. **Expected:** the tab counts match the number
of rows each tab shows.

---

## 8. The evidence — the most important screen

**Where:** click **INV-2281**

This is where the product either earns trust or loses it. Check that **every number is
traceable**:

**Expected under "How the figures were reached":**

```
PO-104 order total                                      $1,000.00
10 of 100 units not delivered (10 x 10.00)               -$100.00
   "Sure. Quick heads-up, we only have 90 units of Widget A in stock."
Credit agreed on the teams call                           -$50.00
   "We'll ship 90 now and I can apply a $50 late-delivery credit..."
Expected amount                                           $850.00
Invoice total                                           $1,000.00
Overbilled by                                             $150.00
```

**Check each of these:**

- Both deductions quote the **actual words** from the call
- Each shows **who said it and when** (Tom, Acme Sales, 5 Nov 2026, 14:20)
- Each shows the buyer **accepting** it
- Each shows a **confidence** figure
- The source document is named, and downloads when clicked

Now open **INV-2294** and read why it is only *pending*:

**Expected:** the deal is shown as **not counted**, because the supplier **hedged**
("Probably we can do a 3% discount…"), the **buyer never accepted**, and confidence is
**below 90%**.

That is the behaviour that matters most: the system does **not** guess. A vague promise
on a call is never turned into money off an invoice — it goes to a human instead.

---

## 9. Recording a decision

Still on **INV-2281**, scroll to **Decision**.

1. **Expected:** the button is **disabled** until the call note is at least 10 characters
2. Type a real note — who you spoke to, what was agreed
3. **Expected:** the counter says it is long enough and the button turns on
4. Press **Approve short pay**

**Expected:**
- The form is replaced by a read-only record: who decided, when, what was short-paid
- The audit trail beside it gains **Decision recorded** and **Status changed**
- The invoice is now **Resolved**

Then **reload the page**. **Expected:** the decision is still there and **there is no way
to change it**. One decision per invoice, final.

Try **INV-2294** too — it offers **Confirm match** instead, because nothing is overbilled.

---

## 10. The audit proof

On any invoice, click **Audit proof** (top right of the detail page).

**Expected:** a clean printable page opens containing the invoice, the purchase order,
how the figures were reached, the decision, and the full trail.

**The test that matters:** turn your **wi-fi off** and reload that page. It must still
render perfectly — no fonts, images or styles fetched from anywhere. This is what makes
it usable as evidence years later.

Press **Ctrl+P**. **Expected:** it prints sensibly.

---

## 11. The audit trail

**Where:** <http://localhost:3000/audit>

**Expected:** every document read, deal found, match computed, decision taken and status
change, newest first, each with who did it. Filter chips across the top.

### Prove it cannot be rewritten

The page claims *"nothing here is edited or removed."* Do not take that on trust — there
is a script that attacks your real database and reports whether it held:

```powershell
cd C:\Users\Administrator\Desktop\promisesync-ai\backend; .\.venv\Scripts\python.exe scripts\check_append_only.py
```

It tries to change a row, delete a row, and empty the table two different ways.

**Expected:**

```
  REFUSED   UPDATE a row
  REFUSED   DELETE a row
  REFUSED   TRUNCATE the table
  REFUSED   TRUNCATE ... CASCADE

All attempts refused by the database, and nothing changed.
```

If any line says **SUCCEEDED**, the trail is not protected and that is serious.

These are enforced by the **database**, not by politeness in the application code — so a
mistaken script, a migration, or someone on a direct connection is refused too. What it
does **not** stop is a database superuser who drops the triggers first; nothing at this
layer can. It stops the accident and the casual edit, which is what actually happens.

---

## 12. Lists that do not grow without limit

With only 3 invoices you will not see the **Show more** button, because the page loads 50
at a time. To see paging work, ask the API directly.

Open <http://localhost:8000/docs>, use **POST /api/auth/login** to sign in, then
**GET /api/invoices** with **limit = 2**.

**Expected:** 2 invoices back, and in the response headers:

```
X-Total-Count: 3        how many there are in total
X-Limit: 2
X-Offset: 0
X-Has-More: true        there is another page
```

Then **limit = 2, offset = 2** → 1 invoice, `X-Has-More: false`.

Try **limit = 99999**. **Expected:** refused. One request must not be able to ask for a
million rows.

---

## 13. One company cannot see another's invoices

**The single most important test in this document.** This is a multi-tenant product; if
this leaks, nothing else matters.

1. Sign out
2. Sign up as a **completely different company**, for example `Rival Testing Ltd`
3. **Expected:** the queue is **empty**, stats all zero

Now try to reach the other company's invoice directly:

<http://localhost:3000/invoices/INV-2281>

**Expected:** not found. **Not** the invoice, and **not** a permission error that admits
it exists.

Also open <http://localhost:3000/audit>. **Expected:** empty.

---

## 14. Inviting a colleague

As the first company, press **Invite a colleague** (top right). Copy the code.

Sign out → **Sign up** → **"I have an invite code"** → paste it.

**Expected:** the new person lands in the **same** company and sees the **same** invoices
and audit trail. Their decisions appear under **their own name**.

---

## 15. Connections — the customer's own accounts

**Where:** <http://localhost:3000/connections>

**Expected:** five integrations — QuickBooks Online, NetSuite, Zoom, Google Meet,
Microsoft Teams — each saying **Not connected**.

Read the wording. It should be clear that connecting links **the customer's own**
QuickBooks or Zoom account, not yours, and that access is **read-only**.

NetSuite is different and should say so: the customer enters **their own** client ID,
secret and account ID, because that integration lives inside their NetSuite.

**What you can test now:** that the pages, wording and forms are right, and that
pressing Connect takes you to the provider.

**What you cannot test until deployed:** actually completing a connection. The providers
require a public `https://` address, so localhost cannot finish the handshake. This is
expected, not a bug.

---

## 16. Your account

**Where:** <http://localhost:3000/account>

- **Change password** — needs the current one. Try a wrong current password: refused.
- **Close the organisation** — needs your password. Do this **only on a test company**.

**Expected after closing:** signed out, and sign-in refused with an explanation. The data
is **not deleted** — the audit trail must survive, which is why closing exists instead of
deleting.

---

## 17. Request ids — finding one request again

Press **F12 → Network**, click anything in the app, select a request and look at its
**response headers**.

**Expected:** `X-Request-ID`, something like `a3f9c21e8b4d7f60`.

That same id appears on every log line for that request in Terminal 1. When a customer
says "it broke around three o'clock", you ask for that reference instead of guessing.

**Try an error on purpose.** Sign out, then in the browser console run:

```js
await (await fetch("http://localhost:8000/api/invoices", {credentials:"include"})).json()
```

**Expected:** `{detail: "...", code: "..."}` — a plain message and a code. Never a stack
trace, never a database error, never a file path.

---

## 18. Before you deploy

Three things to confirm in `backend/.env` and in your host's settings:

| Setting | Local | Deployed |
| --- | --- | --- |
| `ENVIRONMENT` | `development` | `production` |
| `ALLOW_OPEN_SIGNUP` | `true` is fine | **`false`** — people join by invite |
| `ENCRYPTION_KEY` | your dev key | **a different one**, generated fresh |

`DEPLOYMENT.md` has the rest.

---

## What cannot be tested yet, and why

Be honest with yourself about these — they are real gaps, not oversights:

| Feature | Blocked on |
| --- | --- |
| Completing a QuickBooks / Zoom / Meet connection | A public `https://` address — deploy first |
| Automatic transcript sync after a meeting | A public address for webhooks, and a service that does not sleep |
| Email actually arriving in an inbox | A provider key (`EMAIL_BACKEND=resend` or `smtp`) |
| Sending a dispute note to a supplier | Not built yet — nowhere stores the supplier's address |
| Restoring from a backup | Never rehearsed |

---

## A quick run-through, if you have 5 minutes

For a demo rather than a test:

1. Sign up
2. Upload all six fixture files
3. Dashboard — *"1 invoice overbilled by $150.00"*
4. Open **INV-2281** — show the quotes from the call that justify every deduction
5. Record the decision
6. Open the **Audit proof** — the evidence, on one printable page

That sequence is the product.
