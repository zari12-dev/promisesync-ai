

# ---------- a call that promised nothing is still evidence ----------

def test_a_call_read_with_no_promise_is_told_apart_from_no_call(loaded_client):
    """"No deals" has two very different meanings, and only one is reassuring.

    Nobody spoke to the supplier, or somebody did and they promised nothing.
    A page that cannot tell them apart invites a reviewer to assume the
    second when the truth is the first.
    """
    before = loaded_client.get("/api/invoices/INV-2285").json()
    assert before["deals"] == []
    assert before["calls_read"] == 0
    assert not [s for s in before["sources"] if s["role"] == "transcript"]

    silent = (
        b"WEBVTT\n"
        b"NOTE zoom call, 2026-12-11 02:08. Buyer: Maria. Supplier: Brightline Packaging.\n\n"
        b"00:00:01.000 --> 00:00:04.000\n"
        b"Maria: Morning. Just checking in on PO-111, nothing to settle today.\n"
    )
    posted = loaded_client.post(
        "/api/uploads",
        files=[("files", ("quiet-call-PO-111.vtt", silent, "text/vtt"))],
    )
    assert posted.status_code == 200

    after = loaded_client.get("/api/invoices/INV-2285").json()
    assert after["deals"] == []                 # still nothing promised
    assert after["calls_read"] == 1             # but the call was read
    transcripts = [s for s in after["sources"] if s["role"] == "transcript"]
    assert [s["filename"] for s in transcripts] == ["quiet-call-PO-111.vtt"]
    # And the reviewer can open it rather than taking our word for it
    assert transcripts[0]["document_id"] is not None
