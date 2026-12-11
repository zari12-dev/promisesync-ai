"""Install the recording watcher so it runs by itself, and then stay out of sight.

    .venv\\Scripts\\python.exe scripts\\install_watcher.py --token psw_... --api http://localhost:8001

Run once, on the computer that hosts the meetings. Afterwards nobody has to
start anything: the watcher begins when the person logs in, with no window,
and sends each finished recording's transcript in on its own.

This is the whole difference between a script and a product. A manager will
not open a terminal after every call, and a tool that depends on them doing
so quietly stops being used — which, here, means an invoice goes unchecked.

Nothing leaves the machine except the transcript, to your own PromiseSync.
The recording itself stays where the platform put it.

    --remove    stop it running and forget the credential
    --status    say whether it is installed and when it last sent something
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

TASK = "PromiseSync Recording Watcher"
HOME = Path.home() / ".promisesync"
CONFIG = HOME / "config.json"
LOG = HOME / "watcher.log"


def write_config(token: str, api: str, buyer: str, folder: Path, model: str) -> None:
    """Keep the settings where only this user's account can read them.

    The credential in here opens exactly one door — handing a transcript in —
    and nothing else, which is the only reason it is reasonable to leave it
    on a desktop machine at all.
    """
    HOME.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(
        json.dumps(
            {"token": token, "api": api.rstrip("/"), "buyer": buyer,
             "folder": str(folder), "model": model},
            indent=2,
        ),
        encoding="utf-8",
    )
    if os.name == "nt":
        # Take the inherited permissions off and grant this user only, so
        # another account on a shared machine cannot read the credential.
        subprocess.run(["icacls", str(CONFIG), "/inheritance:r",
                        "/grant:r", f"{os.environ.get('USERNAME', '')}:F"],
                       capture_output=True)


def read_config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def schedule(python: Path, watcher: Path) -> tuple[bool, str]:
    """Ask Windows to start the watcher at logon, with no window.

    pythonw.exe rather than python.exe: the console version flashes a black
    window at every logon, which people reasonably read as something being
    wrong and go looking for a way to switch it off.
    """
    quiet = python.with_name("pythonw.exe")
    runner = quiet if quiet.exists() else python

    command = (
        f'"{runner}" "{watcher}" --from-config'
        if runner != python
        else f'"{runner}" "{watcher}" --from-config'
    )

    done = subprocess.run(
        ["schtasks", "/create", "/tn", TASK, "/tr", command,
         "/sc", "onlogon", "/rl", "limited", "/f"],
        capture_output=True, text=True,
    )
    if done.returncode != 0:
        return False, (done.stderr or done.stdout).strip()[:300]
    return True, str(runner)


def unschedule() -> bool:
    done = subprocess.run(["schtasks", "/delete", "/tn", TASK, "/f"],
                          capture_output=True, text=True)
    return done.returncode == 0


def installed() -> bool:
    return subprocess.run(["schtasks", "/query", "/tn", TASK],
                          capture_output=True).returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--token", help="The code from the Recording page")
    parser.add_argument("--api", default="http://localhost:8001")
    parser.add_argument("--buyer", default="", help="Your side's name, for the transcript")
    parser.add_argument("--folder", type=Path, default=Path.home() / "Documents" / "Zoom")
    parser.add_argument("--model", default="small", help="tiny, base, small, medium, large-v3")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()

    if os.name != "nt":
        print("This installer is for Windows. On other systems run the watcher "
              "from your own startup or service manager.")
        return 1

    if args.status:
        config = read_config()
        print(f"Installed to start at logon : {'yes' if installed() else 'no'}")
        print(f"Settings                    : {CONFIG if config else 'none'}")
        print(f"Watching                    : {config.get('folder', '-')}")
        print(f"Sending to                  : {config.get('api', '-')}")
        print(f"Log                         : {LOG if LOG.exists() else 'nothing yet'}")
        if LOG.exists():
            tail = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            for line in tail[-6:]:
                print(f"  {line}")
        return 0

    if args.remove:
        gone = unschedule()
        # The credential goes too: leaving it behind on a machine somebody is
        # done with is the one thing this is meant to avoid.
        CONFIG.unlink(missing_ok=True)
        print("Stopped and forgotten." if gone else "It was not installed; settings cleared.")
        print("It can no longer send anything. To cut it off at the server as "
              "well, switch it off on the Recording page.")
        return 0

    if not args.token:
        print("Which computer is this? Open the Recording page in PromiseSync, "
              "set up a computer, and run the command it gives you.")
        return 1

    watcher = Path(__file__).resolve().parent / "watch_recordings.py"
    if not watcher.exists():
        print(f"Cannot find the watcher at {watcher}")
        return 1

    try:
        from faster_whisper import WhisperModel  # noqa: F401
    except ImportError:
        print("The speech model runner is missing. Install it first:\n"
              "    .venv\\Scripts\\python.exe -m pip install faster-whisper")
        return 1

    if not args.folder.is_dir():
        # Not a failure: Zoom creates it on the first recording.
        print(f"Note: {args.folder} does not exist yet. Zoom makes it when you "
              f"first record a meeting; the watcher will pick it up then.")

    write_config(args.token, args.api, args.buyer, args.folder, args.model)
    ok, detail = schedule(Path(sys.executable), watcher)

    if not ok:
        print(f"Settings saved, but Windows would not schedule it: {detail}\n"
              f"You can still run it yourself:\n"
              f'    "{sys.executable}" "{watcher}" --from-config')
        return 1

    print(f"Done. Nothing else to do on this computer.\n\n"
          f"  Watching      {args.folder}\n"
          f"  Sending to    {args.api}\n"
          f"  Starts        when you log in, with no window\n"
          f"  Log           {LOG}\n\n"
          f"Record your meetings to this computer, with a separate audio file "
          f"per participant, and the transcripts arrive on their own.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
