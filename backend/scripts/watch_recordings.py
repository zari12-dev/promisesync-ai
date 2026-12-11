"""Watch for finished meeting recordings and send their transcripts in.

    .venv\\Scripts\\python.exe scripts\\watch_recordings.py --email you@company.com

Runs on the computer that sits in the meetings. When a recording finishes,
it transcribes it here and uploads the transcript, so nobody has to remember
to do anything after a call.

Why here and not on the server: the server is not in the meeting and never
hears a word of it. The audio exists on this machine, so this is the only
place without a paid plan that can reach it.

What it needs
  * Zoom set to record to this computer, with "Record a separate audio file
    for each participant" switched on. Without that there is no way to tell
    the supplier's words from the buyer's, and a deal needs both.
  * Meetings booked from a purchase order, so the order number is in the
    meeting's name and therefore in the recording folder's name. A recording
    that names no order is left alone and reported, never guessed at.
  * The speech model runner:  pip install faster-whisper

Nothing is sent anywhere except the transcript, to your own PromiseSync.
The audio stays on this machine.
"""

import argparse
import getpass
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.parsers.recording import (  # noqa: E402
    Spoken,
    attribute,
    build_vtt,
    read_audio,
    speaker_from_filename,
)
from app.parsers.diarise import (  # noqa: E402
    NOBODY,
    Ears,
    Voices,
    attach,
    longest_run,
    name_speakers,
    pick_ours,
)
from app.parsers.recording_folder import (  # noqa: E402
    Seen,
    youngest_age,
    audio_in,
    candidates,
    is_settled,
    po_from_folder,
    sizes_of,
    vendor_from_folder,
)

DEFAULT_ZOOM = Path.home() / "Documents" / "Zoom"
STATE = Path.home() / ".promisesync" / "watched.json"
SESSION = Path.home() / ".promisesync" / "session.json"


CONFIG = Path.home() / ".promisesync" / "config.json"
VOICES = Path.home() / ".promisesync" / "voices.json"
MODELS = Path.home() / ".promisesync" / "models"
LOG = Path.home() / ".promisesync" / "watcher.log"


def say(message: str, *, to_log: bool) -> None:
    """Say it where somebody will see it.

    Installed, there is no console to print to, and a watcher nobody can ask
    "are you working?" is a watcher nobody trusts. So the same words go to a
    file, kept small enough to read.
    """
    print(message)
    if not to_log:
        return
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        with LOG.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp}  {message}\n")
        if LOG.stat().st_size > 400_000:
            kept = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-1500:]
            LOG.write_text("\n".join(kept) + "\n", encoding="utf-8")
    except OSError:
        pass        # unattended: never die over a log


def from_config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit(
            f"Not set up on this computer yet. Open the Recording page in "
            f"PromiseSync and run the command it gives you.\n({CONFIG} is missing)"
        )


def sign_in(api: str, email: str, client: httpx.Client) -> None:
    """Sign in once and keep the session, so the password is asked for rarely.

    The password is never written down: only the session the server issues,
    which expires on its own.
    """
    if SESSION.exists():
        try:
            stored = json.loads(SESSION.read_text(encoding="utf-8"))
            client.cookies.update(stored.get("cookies", {}))
            if client.get(f"{api}/api/auth/me").status_code == 200:
                return
        except (OSError, ValueError, httpx.HTTPError):
            pass        # a stale session is not an error, just a sign-in

    password = getpass.getpass(f"Password for {email}: ")
    response = client.post(
        f"{api}/api/auth/login", json={"email": email, "password": password}
    )
    if response.status_code != 200:
        raise SystemExit(f"Could not sign in: {response.text[:200]}")

    SESSION.parent.mkdir(parents=True, exist_ok=True)
    SESSION.write_text(json.dumps({"cookies": dict(client.cookies)}), encoding="utf-8")
    print("Signed in.")


def one_per_speaker(files, model, language, supplier, voices, ears):
    """A recording the platform already split up, which says who is who.

    Nothing has to be worked out here: Zoom named each file after the person
    in it. While we are passing through, our own file is a clean sample of
    our own voice — so it is kept, and mixed recordings start working later
    without anybody being asked to read a sentence into a microphone.
    """
    spoken = []
    for path in files:
        who = speaker_from_filename(path.stem)
        audio = read_audio(path)
        segments, _ = model.transcribe(
            audio, language=language or None, vad_filter=True, beam_size=5
        )
        for segment in segments:
            spoken.append(Spoken(segment.start, segment.end, who, segment.text))
    return spoken


def all_in_one(path, model, language, buyer, supplier, voices, ears):
    """A recording with everybody mixed into it, which does not say who is who.

    Separating the voices is the easy half. The hard half is which of them is
    us, and getting that backwards would read the buyer as offering the
    discount and the supplier as accepting it — a deal that never happened,
    pointing the wrong way, quoted from a real meeting. So it is answered
    from our remembered voice or not at all; unnamed speakers mean the
    parser places no side and a person decides.
    """
    audio = read_audio(path)
    spans = ears.separate(audio)
    if not spans:
        return [], False

    ours = None
    if voices.known:
        scores = {}
        for who in sorted({s.speaker for s in spans}):
            run = longest_run(spans, who)
            if run is None:
                continue
            start, end = run
            slice_ = audio[int(start * ears.sample_rate):int(end * ears.sample_rate)]
            scores[who] = voices.score(ears.voiceprint(slice_))
        ours = pick_ours(scores)

    names = name_speakers(spans, ours=ours, us=buyer, them=supplier or "Supplier")

    segments, _ = model.transcribe(
        audio, language=language or None, vad_filter=True, beam_size=5
    )
    said = [(s.start, s.end, s.text) for s in segments]

    return (
        [Spoken(a, b, who, text) for a, b, who, text in attach(said, spans, names)],
        ours is not None,
    )


def transcribe_folder(folder, model, language, buyer, voices=None, ears=None):
    """The recording in this folder, as a transcript. None if it is silent.

    Returns the transcript and whether the two sides could be told apart. A
    transcript whose sides are unknown is still worth sending: the words are
    right, and somebody can say who said them.
    """
    files = audio_in(folder)
    supplier = vendor_from_folder(folder.name)
    split_up = len(files) > 1

    if split_up:
        spoken = one_per_speaker(files, model, language, supplier, voices, ears)
        sides_known = True
    else:
        if ears is None:
            return None, False      # nothing here can tell the voices apart
        spoken, sides_known = all_in_one(
            files[0], model, language, buyer, supplier, voices, ears
        )

    if not spoken:
        return None, False

    if split_up:
        # Without this every supplier line reads as "unknown" and no deal is
        # found, while the transcript itself looks perfectly fine.
        spoken, supplier = attribute(spoken, buyer=buyer, vendor=supplier)

        # Our own file is the best sample of our voice we will ever get for
        # free. Remembering it is what makes mixed recordings work later.
        if voices is not None and ears is not None:
            for path in files:
                if speaker_from_filename(path.stem).strip().lower() in buyer.lower():
                    try:
                        voices.learn(ears.voiceprint(read_audio(path)))
                    except Exception:   # noqa: BLE001 — learning is a bonus
                        pass
                    break
    elif sides_known:
        supplier = supplier or "Supplier"

    when = datetime.fromtimestamp(files[0].stat().st_mtime).replace(second=0, microsecond=0)
    return build_vtt(
        spoken,
        platform="zoom",
        meeting_at=when,
        # With the sides unknown, the header names nobody. The words are
        # still worth keeping; claiming who said them is what would invert
        # the deal.
        buyer=buyer if sides_known else NOBODY,
        supplier=supplier if sides_known else NOBODY,
    ), sides_known


def send(api: str, client: httpx.Client, name: str, vtt: str) -> tuple[bool, str]:
    """Hand the transcript to PromiseSync. Says plainly whether it landed."""
    try:
        response = client.post(
            f"{api}/api/uploads",
            files=[("files", (name, vtt.encode("utf-8"), "text/vtt"))],
            timeout=120,
        )
    except httpx.HTTPError as error:
        return False, f"could not reach PromiseSync: {error}"

    if response.status_code != 200:
        return False, f"PromiseSync answered {response.status_code}: {response.text[:200]}"

    # A 200 means the upload was read, not that it was kept. Reporting
    # "sent" on the status code alone marks the recording done and never
    # looks at it again, so a transcript the parser refused would vanish
    # without anybody being told.
    reports = response.json().get("reports") or []
    if not reports:
        return False, "PromiseSync said nothing about the file"

    report = reports[0]
    if not report.get("ok"):
        trouble = "; ".join(report.get("errors") or []) or report.get("message", "")
        return False, f"{report.get('outcome', 'refused')}: {trouble}"[:200]

    detail = report.get("outcome", "saved")
    if report.get("warnings"):
        detail += " (" + "; ".join(report["warnings"])[:120] + ")"
    return True, detail


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--from-config", action="store_true",
                        help="Read everything from the installed settings")
    parser.add_argument("--email", help="Your PromiseSync sign-in (when not installed)")
    parser.add_argument("--token", help="A watcher code from the Recording page")
    parser.add_argument("--api", default="http://localhost:8001", help="Where PromiseSync is")
    parser.add_argument("--folder", type=Path, default=DEFAULT_ZOOM, help="Zoom's recordings folder")
    parser.add_argument("--buyer", default="", help="Your side's name. Defaults to the sign-in name")
    parser.add_argument("--model", default="small", help="tiny, base, small, medium, large-v3")
    parser.add_argument("--language", default="en")
    parser.add_argument("--every", type=int, default=60, help="Seconds between looks")
    parser.add_argument("--once", action="store_true", help="Look once and stop")
    args = parser.parse_args()

    installed = args.from_config
    if installed:
        config = from_config()
        args.api = config.get("api", args.api)
        args.token = config.get("token") or args.token
        args.buyer = config.get("buyer") or args.buyer
        args.model = config.get("model") or args.model
        if config.get("folder"):
            args.folder = Path(config["folder"])

    if not (args.token or args.email):
        raise SystemExit(
            "Needs either --token (from the Recording page) or --email to sign in."
        )

    api = args.api.rstrip("/")

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise SystemExit(
            "The speech model runner is missing. Install it with:\n"
            "    .venv\\Scripts\\python.exe -m pip install faster-whisper"
        )

    client = httpx.Client(timeout=60, follow_redirects=True)
    if args.token:
        # A credential of the watcher's own: it never expires, so recordings
        # do not quietly stop arriving, and it opens only this one door.
        client.headers["Authorization"] = f"Bearer {args.token}"
        buyer = args.buyer or "Purchasing"
    else:
        sign_in(api, args.email, client)
        buyer = args.buyer or client.get(f"{api}/api/auth/me").json().get("full_name") or "Purchasing"

    say(f"Starting up with the '{args.model}' model.", to_log=installed)
    model = WhisperModel(args.model, device="cpu", compute_type="int8")

    # Separating voices needs two small models. Without them a recording
    # that mixed everybody together cannot be used at all, but one file per
    # person still works, so this is a warning and not a stop.
    voices = Voices.load(VOICES)
    ears = None
    segmentation = MODELS / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"
    embedding = MODELS / "embedding.onnx"
    if segmentation.exists() and embedding.exists():
        try:
            ears = Ears(segmentation, embedding)
        except Exception as error:      # noqa: BLE001 — unattended: carry on
            say(f"Could not load the speaker models: {error}", to_log=installed)
    else:
        say(
            "No speaker models here, so a recording with everybody in one "
            "file cannot be used. One file per person still works.",
            to_log=installed,
        )

    seen = Seen.load(STATE)
    measured: dict[str, dict[str, int]] = {}
    say(f"Watching {args.folder}, sending to {api}.", to_log=installed)

    while True:
        for folder in candidates(args.folder):
            if folder in seen:
                continue

            key = Seen.key(folder)
            now = sizes_of(folder)
            # Either two readings that agree, or nothing written for a while:
            # the platform has stopped. The second is what lets a recording
            # made before the watcher started be picked up at all.
            if not is_settled(
                measured.get(key, {}), now, age=youngest_age(folder, time.time())
            ):
                measured[key] = now
                continue

            po = po_from_folder(folder.name)
            if po is None:
                say(
                    f"{folder.name}: no purchase order in the name, so there is "
                    f"nothing to attach it to. Book calls from an order and the "
                    f"name carries it.",
                    to_log=installed,
                )
                seen.add(folder)        # said once, not every minute
                continue

            say(f"{folder.name}: {po}, transcribing.", to_log=installed)
            try:
                vtt, sides_known = transcribe_folder(
                    folder, model, args.language, buyer, voices, ears
                )
            except Exception as error:   # noqa: BLE001 — unattended: report, keep watching
                say(f"{folder.name}: could not read it — {error}", to_log=installed)
                continue

            if vtt is None:
                say(f"{folder.name}: nothing usable in it.", to_log=installed)
                seen.add(folder)
                continue

            if not sides_known:
                # Worth sending: the words are right. What it must not do is
                # claim who said them, because the wrong claim inverts the
                # deal and nobody reviewing it would see anything odd.
                say(
                    f"{folder.name}: could not tell who is who, so no side is "
                    f"claimed. Record one audio file per participant and this "
                    f"answers itself.",
                    to_log=installed,
                )

            name = f"meeting-{datetime.now():%Y-%m-%d}-{po}.vtt"
            ok, detail = send(api, client, name, vtt)
            if ok:
                seen.add(folder)        # only once it has landed
                say(f"{folder.name}: sent, {detail}.", to_log=installed)
            else:
                say(f"{folder.name}: not sent — {detail}. Will try again.", to_log=installed)

        if args.once:
            return 0
        time.sleep(args.every)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStopped watching.")
