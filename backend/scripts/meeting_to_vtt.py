"""Turn a meeting recorded on this computer into a transcript the app reads.

    .venv\\Scripts\\python.exe scripts\\meeting_to_vtt.py "C:\\Users\\Me\\Documents\\Zoom\\2026-12-10 Meeting\\Audio Record" ^
        --po PO-104 --buyer "Purchasing" --supplier "Northwind Office Supply"

Zoom, Meet and Teams only write a transcript on a paid plan. The same words
can be had for nothing: record the meeting on the computer that is already in
it, and transcribe it here. Nothing leaves this machine.

Point this at Zoom's "Audio Record" folder, which holds one file per person
when "record a separate audio file for each participant" is switched on in
Zoom's recording settings. That setting is what makes the transcript usable:
a deal only counts when the supplier was firm and the buyer accepted, so the
app has to know which of them said what, and one file per person is the only
way to know it without guessing.

Needs the speech model runner, which is not part of the app:

    .venv\\Scripts\\python.exe -m pip install faster-whisper

The first run downloads the model (~500 MB for "small") and is slow. Later
runs use the downloaded copy and need no internet.
"""

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.parsers.recording import (
    attribute,  # noqa: E402
    Spoken,
    read_audio,
    build_vtt,
    speaker_from_filename,
    suggested_filename,
)

AUDIO = {".m4a", ".mp3", ".wav", ".mp4", ".m4v", ".aac", ".flac", ".ogg", ".opus", ".webm"}


def recordings_in(target: Path) -> list[Path]:
    """Every audio file to transcribe, one per speaker where there are several."""
    if target.is_file():
        return [target]
    found = sorted(p for p in target.iterdir() if p.suffix.lower() in AUDIO)
    if not found:
        raise SystemExit(
            f"No audio files in {target}.\n"
            f"Expected one of: {', '.join(sorted(AUDIO))}"
        )
    return found




def transcribe(path: Path, model, language: str) -> list[tuple[float, float, str]]:
    """What was said in one recording, with the time each stretch began."""
    segments, _ = model.transcribe(
        read_audio(path),
        language=language or None,
        vad_filter=True,        # skip the silence between turns
        beam_size=5,
    )
    return [(s.start, s.end, s.text) for s in segments]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Turn a recorded meeting into a transcript the app can read.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "recording",
        type=Path,
        help="Zoom's 'Audio Record' folder (one file per person), or a single audio file",
    )
    parser.add_argument("--buyer", required=True, help="Your side, as spoken of in the meeting")
    parser.add_argument("--supplier", required=True, help="The supplier's name")
    parser.add_argument("--po", default="", help="The purchase order, e.g. PO-104")
    parser.add_argument("--platform", default="zoom", choices=["zoom", "teams", "meet"])
    parser.add_argument(
        "--when", default="", help="When the meeting was, as 2026-12-10 14:30. Defaults to the file's own time"
    )
    parser.add_argument(
        "--model",
        default="small",
        help="Speech model: tiny, base, small, medium, large-v3. Bigger is slower and more accurate",
    )
    parser.add_argument("--language", default="en", help="Spoken language, or '' to detect it")
    parser.add_argument("--out", type=Path, default=None, help="Where to write the .vtt")
    args = parser.parse_args()

    if not args.recording.exists():
        raise SystemExit(f"No such file or folder: {args.recording}")

    files = recordings_in(args.recording)

    if len(files) == 1 and args.recording.is_dir():
        print(
            "Note: only one audio file here, so every line will be attributed to one\n"
            "      speaker. A deal needs a supplier who was firm AND a buyer who\n"
            "      accepted, so this will probably find none. In Zoom: Settings →\n"
            "      Recording → 'Record a separate audio file for each participant'.\n"
        )

    when = (
        datetime.strptime(args.when, "%Y-%m-%d %H:%M")
        if args.when
        else datetime.fromtimestamp(files[0].stat().st_mtime).replace(second=0, microsecond=0)
    )

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise SystemExit(
            "The speech model runner is missing. Install it with:\n"
            "    .venv\\Scripts\\python.exe -m pip install faster-whisper"
        )

    print(f"Loading the '{args.model}' model (the first run downloads it)...")
    model = WhisperModel(args.model, device="cpu", compute_type="int8")

    spoken: list[Spoken] = []
    for path in files:
        speaker = speaker_from_filename(path.stem) if len(files) > 1 else args.supplier
        print(f"  listening to {path.name}  →  {speaker}")
        for start, end, text in transcribe(path, model, args.language):
            spoken.append(Spoken(start=start, end=end, speaker=speaker, text=text))

    if not spoken:
        raise SystemExit("Nothing was said in these recordings, or the audio is silent.")

    # The recording gives names, not sides; this ties them to the company.
    spoken, supplier = attribute(spoken, buyer=args.buyer, vendor=args.supplier)

    vtt = build_vtt(
        spoken,
        platform=args.platform,
        meeting_at=when,
        buyer=args.buyer,
        supplier=supplier,
    )

    out = args.out or (
        (args.recording if args.recording.is_dir() else args.recording.parent)
        / suggested_filename(args.po, when)
    )
    out.write_text(vtt, encoding="utf-8")

    heard = {s.speaker for s in spoken}
    print(f"\n{len(spoken)} thing(s) said by {len(heard)} speaker(s): {', '.join(sorted(heard))}")
    print(f"Written to {out}")
    print("\nUpload that file on the Documents page, or check it first with:")
    print(f'    .venv\\Scripts\\python.exe scripts\\check_ai.py "{out}"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
