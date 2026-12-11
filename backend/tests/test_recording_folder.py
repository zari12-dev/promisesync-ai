"""Reading a recordings folder the way the watcher has to read it.

The watcher runs unattended on somebody's computer. Everything it gets wrong
it gets wrong silently: half a meeting transcribed, the same call uploaded
twice, a discount filed against the wrong order. These check the decisions
it makes before it acts.
"""

import json

import pytest

from app.parsers.recording_folder import (
    Seen,
    audio_in,
    candidates,
    is_settled,
    meeting_name,
    po_from_folder,
    sizes_of,
    vendor_from_folder,
    youngest_age,
)

BOOKED = "2026-12-10 14.30.15 PO-104 — Acme Wholesale Supply"


def make(folder, names, size=100):
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
    return folder


# ---------- which order a recording is about ----------

@pytest.mark.parametrize(
    "folder_name, expected",
    [
        (BOOKED, "PO-104"),
        ("2026-12-10 14.30.15 PO 104 — Acme", "PO-104"),
        ("2026-12-10 14.30.15 purchase order 104", "PO-104"),
        ("PO-104 review", "PO-104"),
    ],
)
def test_the_order_is_read_from_the_folder_name(folder_name, expected):
    """The meeting was booked with the order in its title, and the platform
    names the recording folder after the title. That is the whole chain."""
    assert po_from_folder(folder_name) == expected


@pytest.mark.parametrize(
    "folder_name",
    [
        "2026-12-10 14.30.15 Weekly catch-up",
        "Zartaj Nadeem Personal Meeting Room",
        "2026-12-10 14.30.15 Expo 2026 planning",
    ],
)
def test_a_folder_that_names_no_order_is_not_guessed_at(folder_name):
    """A recording filed against the wrong order is worse than one filed
    against none: it would apply somebody else's discount to an invoice."""
    assert po_from_folder(folder_name) is None


def test_the_platforms_timestamp_is_not_part_of_the_meeting_name():
    assert meeting_name(BOOKED) == "PO-104 — Acme Wholesale Supply"
    assert meeting_name("2026-12-10 14.30.15 Weekly catch-up") == "Weekly catch-up"


def test_the_supplier_is_read_from_the_name_when_it_is_there():
    assert vendor_from_folder(BOOKED) == "Acme Wholesale Supply"


def test_no_supplier_is_invented_when_the_name_has_none():
    assert vendor_from_folder("2026-12-10 14.30.15 PO-104") == ""
    assert vendor_from_folder("2026-12-10 14.30.15 Weekly catch-up") == ""


# ---------- which files to transcribe ----------

def test_one_file_per_speaker_is_preferred_over_the_mixed_recording(tmp_path):
    """A deal needs a supplier who was firm and a buyer who accepted. The
    combined file cannot tell them apart; the per-participant folder can."""
    folder = make(tmp_path / BOOKED, ["audio1234.m4a", "Audio Record/audioTom Hale.m4a"])

    found = audio_in(folder)

    assert [p.name for p in found] == ["audioTom Hale.m4a"]


def test_the_mixed_recording_is_used_when_there_is_nothing_better(tmp_path):
    folder = make(tmp_path / BOOKED, ["audio1234.m4a"])

    assert [p.name for p in audio_in(folder)] == ["audio1234.m4a"]


def test_an_empty_per_participant_folder_does_not_hide_the_recording(tmp_path):
    """Zoom creates the folder before it writes into it."""
    folder = make(tmp_path / BOOKED, ["audio1234.m4a"])
    (folder / "Audio Record").mkdir()

    assert [p.name for p in audio_in(folder)] == ["audio1234.m4a"]


def test_files_that_are_not_audio_are_left_alone(tmp_path):
    folder = make(tmp_path / BOOKED, ["video1234.mp4", "chat.txt", "playback.m3u"])

    assert [p.name for p in audio_in(folder)] == ["video1234.mp4"]


# ---------- when a recording is finished ----------

def test_a_recording_still_being_written_is_not_touched():
    """Acting early transcribes half a meeting and reports half a deal."""
    assert is_settled({"a.m4a": 100}, {"a.m4a": 250}) is False


def test_a_recording_that_has_stopped_growing_is_ready():
    assert is_settled({"a.m4a": 250}, {"a.m4a": 250}) is True


def test_a_new_file_appearing_means_it_is_not_finished():
    """Zoom writes each participant's file in turn."""
    assert is_settled({"a.m4a": 250}, {"a.m4a": 250, "b.m4a": 90}) is False


def test_an_empty_folder_is_never_ready():
    """A meeting that has only just started looks exactly like one whose
    files have stopped changing — both read as nothing at all."""
    assert is_settled({}, {}) is False


def test_sizes_are_read_from_the_files_that_would_be_transcribed(tmp_path):
    folder = make(tmp_path / BOOKED, ["Audio Record/audioTom.m4a"], size=42)

    assert sizes_of(folder) == {str(__import__("pathlib").Path("Audio Record/audioTom.m4a")): 42}


# ---------- not doing the same meeting twice ----------

def test_a_recording_already_dealt_with_is_not_done_again(tmp_path):
    """Restarting the watcher must not re-upload every past meeting."""
    folder = make(tmp_path / BOOKED, ["a.m4a"])
    seen = Seen.load(tmp_path / "seen.json")

    assert folder not in seen
    seen.add(folder)
    assert folder in seen


def test_what_has_been_done_survives_a_restart(tmp_path):
    folder = make(tmp_path / BOOKED, ["a.m4a"])
    Seen.load(tmp_path / "seen.json").add(folder)

    assert folder in Seen.load(tmp_path / "seen.json")


def test_two_meetings_about_the_same_order_are_two_meetings(tmp_path):
    first = make(tmp_path / "2026-12-10 09.00.00 PO-104 — Acme", ["a.m4a"])
    second = make(tmp_path / "2026-12-10 16.00.00 PO-104 — Acme", ["a.m4a"])
    seen = Seen.load(tmp_path / "seen.json")

    seen.add(first)

    assert second not in seen


def test_an_unreadable_record_is_treated_as_empty_not_a_crash(tmp_path):
    """The watcher runs unattended. A corrupt state file must cost one
    repeated upload, not a process that stops watching."""
    broken = tmp_path / "seen.json"
    broken.write_text("{ not json", encoding="utf-8")

    assert Seen.load(broken).done == set()


def test_the_record_is_written_where_it_can_be_read_back(tmp_path):
    folder = make(tmp_path / BOOKED, ["a.m4a"])
    path = tmp_path / "state" / "seen.json"

    Seen.load(path).add(folder)

    assert json.loads(path.read_text(encoding="utf-8"))["done"]


# ---------- finding recordings at all ----------

def test_only_folders_holding_audio_are_offered(tmp_path):
    make(tmp_path / BOOKED, ["a.m4a"])
    (tmp_path / "2026-12-09 10.00.00 Notes only").mkdir()
    make(tmp_path / "2026-12-08 10.00.00 PO-111 — Brightline", ["b.m4a"])

    found = [p.name for p in candidates(tmp_path)]

    assert found == ["2026-12-08 10.00.00 PO-111 — Brightline", BOOKED]


def test_a_recordings_directory_that_does_not_exist_is_not_a_crash(tmp_path):
    """Zoom creates it on the first recording; the watcher may start first."""
    assert candidates(tmp_path / "nothing-here") == []


# ---------- a recording that was finished before anyone looked ----------
#
# The watcher starts when somebody logs in, which is usually after the
# meetings, not during them. Needing two readings that agree meant the first
# sighting of a folder could only record its size — so a single pass could
# never do anything at all, and every recording made while the computer was
# off waited for a poll it had no reason to wait for.

def test_a_recording_finished_long_ago_is_ready_on_first_sight():
    assert is_settled({}, {"a.m4a": 250}, age=600) is True


def test_a_recording_written_just_now_still_waits():
    """Zoom is probably still converting it."""
    assert is_settled({}, {"a.m4a": 250}, age=3) is False


def test_with_no_age_to_go_on_two_readings_are_still_enough():
    assert is_settled({"a.m4a": 250}, {"a.m4a": 250}, age=None) is True


def test_an_empty_folder_is_not_ready_however_old():
    """A folder emptied or not yet written to is not a finished meeting."""
    assert is_settled({}, {}, age=99999) is False


def test_a_growing_recording_is_not_ready_even_if_it_started_long_ago():
    """A long meeting still recording: old first file, but the size moved."""
    assert is_settled({"a.m4a": 100}, {"a.m4a": 250}, age=1) is False


def test_how_long_ago_the_last_file_was_written_is_measurable(tmp_path):
    import os
    folder = make(tmp_path / BOOKED, ["a.m4a"])
    path = folder / "a.m4a"
    os.utime(path, (1_000_000, 1_000_000))

    assert youngest_age(folder, 1_000_300) == pytest.approx(300, abs=2)


def test_a_folder_with_nothing_in_it_has_no_age(tmp_path):
    folder = tmp_path / BOOKED
    folder.mkdir()

    assert youngest_age(folder, 1_000_000) is None
