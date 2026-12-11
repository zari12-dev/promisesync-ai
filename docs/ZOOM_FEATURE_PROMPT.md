# PromiseSync AI: Zoom supplier calls, fully automatic (free path), v2

How to use: save this file as `docs/ZOOM_FEATURE_PROMPT.md` in my repo, then tell Claude Code:
**"Read docs/ZOOM_FEATURE_PROMPT.md and start with Module Z0."**

---

## 1. Goal (no manual work in the daily flow)

When a buyer company has connected Zoom, nobody should click Record, upload a file, copy a transcript or type speaker names:

```
PO arrives
 → buyer clicks "Schedule supplier call" (the only click)
 → PromiseSync creates the Zoom meeting through the API
     topic "PO-205 · <Supplier> · PS-<code>", settings.auto_recording = "local"
 → PromiseSync emails the supplier the link, the time and a recording notice
 → the meeting happens; Zoom records AUTOMATICALLY on the host's computer
 → the PromiseSync Agent (always running in the background on that computer)
     detects the new recording, waits until Zoom has finished converting,
     transcribes it with faster-whisper (offline, free), works out who spoke,
     normalises PO numbers and amounts, and builds a VTT in my format
 → the agent sends ONLY the transcript text to the backend
 → backend: PS-code → PO → parser → deal extractor → 7 rules → audit trail
 → the deal appears in the web app for human review (confidence capped at 0.89)
```

**One-time setup only** (I accept these):
- create the Zoom developer app
- install the agent once (a `.exe`)
- pair the agent once with a code
- connect Zoom once in the web app
- the host joins meetings from the Zoom **desktop app**

Everything after that must be automatic.

Everything must be **free**: Zoom free plan, faster-whisper, pyannote, Supabase free, Vercel free. No paid APIs.

---

## 2. Real facts from my machine (use these, don't guess)

I tested Zoom free local recording on Windows. Here is what I found:

1. A finished meeting creates a folder like
   `...\Documents\Zoom\2026-12-10 22.32.18 Zartaj Nadeem's Zoom Meeting\`.
   - The folder name has the **date, time and meeting topic**.
   - The apostrophe in the name may be a curly `’`. Never build this path from typed text; always discover it from the filesystem.
   - Documents may be redirected to OneDrive. Find the real Zoom recording folder: check Zoom's own setting first, then `Documents\Zoom`, then `OneDrive\Documents\Zoom`, then search for `recording.conf` under the user's home.
2. Each folder contains a `recording.conf`, e.g.
   `{"items":[{"audio":"audio1097706247.m4a","prefix":"","process":100,"video":"video1097706247.mp4"}],"magic_number":"097706247"}`
   - `process: 100` means conversion is finished. **Use this to know the recording is ready.** Also check that the file sizes stay stable.
3. If recording was stopped and started again, Zoom writes **several parts** into the same folder: `audio1<magic>.m4a`, `audio2<magic>.m4a`, `audio3<magic>.m4a`, ... and matching `videoN<magic>.mp4` files.
   - The part number is the digits between `audio` and `magic_number`.
   - Transcribe the parts **in order** and add time offsets (the sum of earlier part durations).
   - Ignore the video files.
   - My real example: 4 parts of 113 s, 25 s, 48 s and 4.5 s.
4. I enabled "Record a separate audio file for each participant who speaks", but **no `Audio Record` folder was created** in my tests. So:
   - If an `Audio Record` subfolder exists, use one file per participant, with the speaker name taken from the file name.
   - Otherwise (the normal case for me), use **pyannote speaker diarization** on the mixed audio. Then map the diarized speakers to real names automatically (see Z4). It needs a free Hugging Face token (`HF_TOKEN`).
5. Zoom's built-in "My Notes" AI transcript exists on the free plan, but it has a monthly AI limit and no reliable export. **Do not depend on it.**
6. My test recordings are in `C:\Users\Administrator\Documents\Zoom\...` and copies are in `C:\ps-test\zoom\`. **Never copy audio into the repo.**

---

## 3. How you must work with me

- I am Zartaj, an AI engineering intern. Python is my strongest language. I am a beginner in JS/TS.
- **Explain every step in Roman Urdu**, with English technical terms, simple and step by step. I must be able to explain every file in my evaluation: what it does and why.
- Work **module by module** (Z0 → Z6). **Stop after each module** and wait for my "ok, next".
- **Never run `git commit` or `git push` yourself.** After each module, give me:
  - the files changed, each with a one-line purpose
  - the exact PowerShell git commands
  - clear Conventional Commit messages (feat:, test:, fix:, docs:, chore:), with small separate commits
- I use **Windows + PowerShell + VS Code**. All commands must be PowerShell.
- Use one branch per module: `feat/zoom-connect`, `feat/po-meetings`, `feat/recording-agent`, `feat/agent-ingest`, `feat/agent-autostart`, `feat/zoom-frontend`.
- **`.env` files are never committed.** Only `.env.example` with empty values. Make sure `.gitignore` covers `agent/.env`, `agent/output/`, `agent/queue/`, `*.m4a`, `*.mp4`.
- **No dummy data.** Use my real recordings, PO CSV, invoice PDFs and VTT files. Small literal strings are OK only in unit tests of pure functions.
- **Keep the existing architecture.** It is layered: routes → services → rules (pure) → parsers/extraction → models. Plus Alembic migrations, `org_id` multi-tenancy, the append-only `audit_events` table (Postgres triggers), Fernet-encrypted connector tokens (`core/crypto.py`), and admin routes that return 404 to non-admins.
- **Read before writing**, and follow the same patterns:
  - `backend/app/connectors/base.py`, `google_meet.py`, `teams.py`
  - `services/connectors.py` (`PROVIDERS`)
  - `services/transcripts.py` (it already maps `"zoom"`)
  - `parsers/meeting_transcript.py`, `parsers/transcript.py`
  - `extraction/deals.py`, `extraction/ai.py`
  - `services/email.py`, `core/config.py`, `models/*`, `.env.example`
- A Zoom connector existed before and was removed. Check `git log --all --oneline -- backend/app/connectors/zoom.py` and reuse what is good.
- Run the full backend `pytest` at the end of every module. All old tests must still pass.

---

## 4. Modules

### Z0: Discovery and a working transcription on my real recording (no repo changes)
- Read the files above. Explain to me in Roman Urdu:
  - the connector pattern
  - the exact VTT format my parser expects
  - where POs appear in the frontend
- Find my real Zoom recordings yourself (search for `recording.conf`). Show me the folders and the parts in each.
- In a scratch folder **outside the repo** (`C:\ps-test`), make faster-whisper transcribe my real multi-part recording correctly, in order and with offsets. I tried this myself and got stuck on path and copy problems. Show me the transcript.
- Then list the new tables, routes, files and env vars you plan to add. Wait for my ok.

### Z1: Zoom connector (`feat/zoom-connect`)
- `backend/app/connectors/zoom.py`:
  - user-managed OAuth: authorize `https://zoom.us/oauth/authorize`; token and refresh `https://zoom.us/oauth/token` (HTTP Basic auth with client id and secret)
  - `oauth_states` for CSRF
  - tokens encrypted in `connections`
  - `get_me()` with `GET /v2/users/me`
- Register `zoom` in `PROVIDERS`. Add `ZOOM_CLIENT_ID`, `ZOOM_CLIENT_SECRET`, `ZOOM_REDIRECT_URI` to `config.py`. The connector is disabled cleanly when they are empty.
- Scopes: `user:read:user`, `meeting:write:meeting`, `meeting:read:meeting`.
- Tests with mocked HTTP, like the existing connector tests:
  - connect and callback
  - bad state rejected
  - refresh
  - tokens never stored in plain text

### Z2: PO meetings and the automatic invite (`feat/po-meetings`)
- Migration and model `po_meetings`:
  - id, org_id, po_id, zoom_meeting_id, join_url, short_code (unique, e.g. `PS-7F3K`), host_user_id, supplier_email, scheduled_at, created_at
  - status: `scheduled | held | transcript_received | needs_review | failed`
  - recording_mode: `local | cloud`
- `services/po_meetings.py` `schedule_call()`:
  - `POST /v2/users/me/meetings` with type 2, topic `PO-205 · <Supplier> · PS-XXXX`, start_time, duration, timezone, and settings `auto_recording="local"`, `join_before_host=false`
  - save the row
  - email the supplier through `services/email.py` (join link, time, timezone, recording and consent notice)
  - audit `meeting_created` and `invite_sent`
- Routes: `POST /api/purchase-orders/{po_number}/meeting` and `GET` for status. Both scoped by `org_id`.
- Tests:
  - create-meeting mocked
  - email sent
  - audit written
  - cross-org isolation
  - a second schedule for the same PO needs explicit confirmation

### Z3: Recording agent core (`feat/recording-agent`)
New top-level `agent/` folder, separate from backend and frontend, with its own `requirements.txt`, `.env.example` and README.
- `locate.py`: find the Zoom recording folder (see facts 1 and 6). The result is overridable with `WATCH_FOLDER`.
- `watcher.py`: `watchdog` plus a periodic rescan (so missed events are caught).
  - A recording is **ready** when `recording.conf` says `process: 100` and the file sizes have been stable for 60 s.
  - Keep a local `agent/state.json` of processed folders (keyed by sha256 of the audio), so a restart never processes a folder twice.
- `audio_parts.py`: read `recording.conf` and `magic_number`, then order the `audioN<magic>.m4a` parts and compute the offsets (fact 3).
- `transcribe.py`: faster-whisper, `WHISPER_MODEL` (default `small`), CPU int8, `vad_filter=True`, language `en`.
- `diarize.py`:
  - per-participant files if an `Audio Record` folder exists
  - otherwise pyannote `speaker-diarization-3.1` with `HF_TOKEN`, run over the parts in order
  - then assign each Whisper segment to the speaker with the most overlap
- `normalize.py`:
  - "P.O. 205" / "PO 205" / "p o two oh five" → `PO-205`
  - "five hundred dollars" → `$500`
  - "ten percent" → `10%`
  - keep the original text as well, for audit
- `vtt_builder.py`: produce exactly the format my backend parser accepts. Copy it from my existing VTT fixtures.
- `agent.py --dry-run --folder <path>`: process one folder and write the VTT to `agent/output/`.
- Tests:
  - parts ordering and offsets using my real `recording.conf` content
  - normalize
  - the vtt_builder output must parse with my real backend parser
  - readiness detection
  - no Whisper or pyannote inside unit tests

### Z4: Agent ↔ backend, no manual step (`feat/agent-ingest`)
- Migration and model `devices`:
  - id, org_id, user_id, name
  - token_hash (SHA-256, like user_sessions)
  - created_at, last_seen, revoked_at
- Pairing:
  - `POST /api/devices/pairing-code` returns a code that expires in 10 min and works once
  - `POST /api/devices/pair` returns the device token once
- `POST /api/agent/transcripts` (Bearer device token). The body has:
  - `short_code` parsed from the folder name (the topic contains `PS-XXXX`)
  - folder start time, audio sha256, VTT text, and diarized speaker labels with their segments
- Backend logic:
  - **Idempotent** on the sha256: the same recording twice creates nothing new.
  - Match short_code → po_meeting → PO. Fallback: same host and start time within ±30 min of a scheduled po_meeting. If nothing matches → `needs_review`.
  - **Automatic speaker naming, no typing:**
    - The meeting has exactly two sides: the host (the buyer user who scheduled it) and the supplier (supplier_email on the po_meeting).
    - Map the diarized speakers to Buyer and Supplier. The diarized speaker who speaks first, or the one whose voice matches earlier meetings of this host, is the host. (Store a voice embedding per host user, if pyannote gives one, to improve this over time.)
    - If this is uncertain, still process it, but mark it `needs_review` with a one-click swap in the UI.
  - Run the existing parser → extractor → 7 rules.
  - New `SourceType.AUDIO_AGENT`. Cap the confidence at **0.89**, like `extraction/ai.py`. Rules win on conflicts.
  - Update the po_meeting status. Audit `device_paired` and `transcript_received_from_agent`.
- Agent side:
  - `agent.py --pair <CODE>` stores the token safely (Windows Credential Manager via `keyring`, otherwise `agent/.env`)
  - normal mode sends automatically
  - when offline, queue in `agent/queue/` and retry with backoff
- Tests:
  - 401 for a wrong or revoked token
  - duplicate sha256
  - cross-org isolation
  - confidence cap
  - unknown short_code → needs_review
  - end-to-end with my real VTT output posted as if from the agent

### Z5: Agent runs by itself (`feat/agent-autostart`)
- Package the agent with **PyInstaller** into `PromiseSyncAgent.exe`.
- Start automatically at Windows login (Startup folder shortcut or Task Scheduler), with no console window.
- Tray icon (`pystray`) showing Running / Processing / Error / Paused, plus "Open logs" and "Pause".
- Rotating log file in `%LOCALAPPDATA%\PromiseSyncAgent\logs`.
- On first run:
  - download the Whisper and pyannote models once
  - show a short consent and recording-law notice
- Give me a README with simple install steps for a customer, and a checklist I can show in my evaluation.

### Z6: Frontend (`feat/zoom-frontend`)
Match my existing Tailwind style and palette.
- Connections page: Zoom card (connect / disconnect / status), and "Connect this computer" (pairing code, devices list, revoke).
- PO view:
  - "Schedule supplier call" (date-time picker, supplier email prefilled)
  - meeting status badge (Scheduled → Held → Transcript ready / Needs review)
  - join link
  - "Upload recording" as an emergency backup only
  - If no PO page exists yet, propose the smallest one that fits the current routing first.
- Invoice page: deals from audio show the source "Zoom call (audio)", a review badge, the timestamp, and a one-click "swap speakers" when needed.

### Later, only when I ask: cloud path for Zoom Pro customers
It covers:
- `auto_recording="cloud"`
- scopes `cloud_recording:read:list_recording_files` and `cloud_recording:read:meeting_transcript`
- webhook `recording.transcript_completed` with signature verification and `ZOOM_WEBHOOK_SECRET`
- a "Sync now" fallback

**Do not build this until I ask.**

---

## 5. Done checklist for every module

- `pytest` is all green, and the new tests are listed.
- `git status` shows no `.env`, audio, video, `agent/output` or `agent/queue` or `state.json`.
- The `.env.example` files are updated with empty values.
- I have a Roman Urdu explanation of what was built, why, and how to test it on localhost.
- I have the exact git commands and commit messages to run myself.

---

# Appendix: Z0 findings — what the real machine actually says

Added after Module Z0 ran against the real recordings. Where this appendix
disagrees with section 2 above, **this appendix is what the code follows**,
because it was measured rather than remembered.

## A1. `Audio Record` DOES get created (fact 4 is wrong)

`2026-12-10 22.32.18 Zartaj Nadeem's Zoom Meeting\Audio Record\` exists and
holds one file per participant per part:

| file | speaker | duration |
| --- | --- | --- |
| `audioZartajNadeem11097706247.m4a` | ZartajNadeem | 113.13 s |
| `audioAlisupplier21097706247.m4a` | Alisupplier | 113.13 s |
| `audioAlisupplier32097706247.m4a` | Alisupplier | 25.51 s |
| `audioAlisupplier43097706247.m4a` | Alisupplier | 48.43 s |

So the per-participant path is the normal case on this machine, not the
exception. Diarisation stays as the fallback for the recordings that have no
`Audio Record` folder (the four October ones and `22.21.38`).

## A2. File name shape, and why the digits must not be trusted

`audio` + `<DisplayNameWithoutSpaces>` + `<fileIndex><partNumber>` + `<magic_number>` + `.m4a`

`fileIndex` counts files in the folder (1, 2, 3, 4); `partNumber` is the
recording part (1, 1, 2, 3). Both are written without a separator, so once a
meeting has ten or more participant files the two run together and cannot be
told apart (`10` + `12` reads the same as `1` + `012`).

**The part is therefore matched by duration, not by digits.** Each participant
file is exactly as long as its part (within 0.03 s), padded with silence where
that person is not speaking. Durations that match no part stop the run rather
than guess.

## A3. Zoom strips spaces out of display names

"Zartaj Nadeem" becomes `ZartajNadeem`, "Ali supplier" becomes `Alisupplier`.
The spaces cannot be put back. Matching a speaker to a side therefore compares
space-stripped, lower-cased forms against the known buyer and supplier names.

## A4. faster-whisper cannot open a file on this machine

`faster_whisper` 1.2.1 calls `av.open(..., metadata_errors="ignore")`, and
PyAV 19.0.2 removed that argument, so passing a path raises
`TypeError: open() got an unexpected keyword argument 'metadata_errors'`.

`app/parsers/recording.py:read_audio` already decodes with ffmpeg into a numpy
array, and faster-whisper accepts an array directly, which never touches PyAV.
**Every call must pass samples, never a path.**

## A5. pyannote is out; sherpa-onnx is already in

Section 2 asks for pyannote with an `HF_TOKEN`. pyannote pulls torch (2–3 GB)
and this machine has 7 GB free on a 98%-full disk. `app/parsers/diarise.py`
already does the same job through sherpa-onnx: the same pyannote segmentation
model exported to ONNX, ~46 MB, no torch and no token. Its models are on disk
at `~\.promisesync\models\`. Z3's `diarize.py` reuses it.

## A6. A manually started Zoom meeting carries no order number

The real folders are named `... Zartaj Nadeem's Zoom Meeting`, so
`po_from_folder` returns `None` and `vendor_from_folder` returns `""`. This is
exactly what Z2 fixes: PromiseSync creates the meeting with the topic
`PO-205 · <Supplier> · PS-XXXX`, so the folder name carries both the order and
the short code.

## A7. The multi-part offsets were never applied

`scripts/watch_recordings.py:one_per_speaker` records `segment.start` as it
comes, with no part offset, so parts 2 and 3 would land on top of part 1. The
agent must add the cumulative part offset.

## A8. `Documents\Zoom\meeting1` is a half-finished copy

It holds `recording.conf` (which names `audio1…`) and only
`audio4097706247.m4a`, 3.3 KB of near-silence. Running the earlier test script
against it is why `C:\ps-test\output\test_output.vtt` came out 8 bytes long:
VAD removed every segment, so the VTT had a header and nothing else. Nothing
was wrong with Whisper.
