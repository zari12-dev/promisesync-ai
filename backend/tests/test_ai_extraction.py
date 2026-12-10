"""Reading a transcript with a language model.

Nothing here calls a real model. Every test feeds a recorded answer, which
is the point: the suite must run offline, cost nothing, and never change its
mind because a provider did.

Most of these are about what happens when the model is *wrong* — invents a
quote, paraphrases one, picks the buyer's line, claims an agreement that was
never made. That is the behaviour worth pinning down, because a model that
could quietly add a promise nobody made would put a false number on an
invoice and sign it with a reviewer's name.
"""

import json

import httpx
import pytest

from app.extraction import ai, find_deals
from app.extraction.deals import extract_deals
from app.parsers.transcript import parse_transcript
from app.rules.matching import MIN_CONFIDENCE
from tests.conftest import read_fixture

FIXTURE = "transcript_teams_PO-104.vtt"


@pytest.fixture
def transcript():
    return parse_transcript(read_fixture(FIXTURE), FIXTURE)


@pytest.fixture
def raw_text():
    return read_fixture(FIXTURE).decode("utf-8")


@pytest.fixture
def gemini(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_backend", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")


def answering(deals, status=200):
    """A client that replies with this list of proposals, Gemini-shaped."""
    payload = json.dumps({"deals": deals})

    def handler(request):
        if status >= 300:
            return httpx.Response(status, json={"error": {"message": "nope"}})
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": payload}]}}]},
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def supplier_line(transcript):
    return next(line for line in transcript.lines if line.side == "supplier")


def buyer_line(transcript):
    return next(line for line in transcript.lines if line.side == "buyer")


# ---------- off by default ----------

def test_nothing_is_asked_unless_a_backend_is_named():
    assert ai.is_enabled() is False


def test_the_rules_alone_run_when_ai_is_off(transcript, raw_text):
    assert find_deals(transcript, raw_text) == extract_deals(transcript, raw_text)


# ---------- the guard that matters ----------

def test_an_invented_quote_is_dropped(transcript, raw_text, gemini):
    """The model may choose lines. It may not write them."""
    kept = ai.propose_deals(
        transcript,
        raw_text,
        client=answering([{
            "quote": "We will of course refund the entire order, no questions asked.",
            "deal_type": "credit",
            "amount": 9000,
            "supplier_firm": True,
            "buyer_accepted": True,
        }]),
    )
    assert kept == []


def test_a_paraphrased_quote_is_dropped(transcript, raw_text, gemini):
    """Near enough is not enough — a reworded quote is an invented one."""
    real = supplier_line(transcript).text
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": real.rstrip(".") + " indeed.",
            "deal_type": "credit",
            "amount": 150,
            "supplier_firm": True,
            "buyer_accepted": False,
        }]),
    )
    assert kept == []


def test_a_quote_matching_a_line_but_not_the_file_is_dropped(transcript, gemini):
    """The second guard, exercised on its own.

    With this parser every line it produces is already verbatim in the file,
    so the line lookup catches invented quotes by itself and the raw-text
    check never fires. It exists for a parser that normalises — one that
    trims, re-cases or collapses whitespace would produce lines that are not
    in the file, and a model could then be believed about text nobody wrote.
    This builds that situation deliberately.
    """
    line = supplier_line(transcript)
    doctored = "a line the file does not contain"
    transcript.lines[transcript.lines.index(line)] = type(line)(
        start=line.start, speaker=line.speaker, side="supplier", text=doctored
    )

    kept = ai.propose_deals(
        transcript,
        raw_text="nothing of the sort appears here",
        client=answering([{
            "quote": doctored,
            "deal_type": "credit",
            "amount": 150,
            "supplier_firm": True,
            "buyer_accepted": False,
        }]),
    )
    assert kept == [], "a quote absent from the original file must not be trusted"


def test_quoting_the_buyer_as_the_promise_is_dropped(transcript, raw_text, gemini):
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": buyer_line(transcript).text,
            "deal_type": "credit",
            "amount": 150,
            "supplier_firm": True,
            "buyer_accepted": True,
        }]),
    )
    assert kept == []


def test_an_agreement_that_never_happened_is_not_recorded(
    transcript, raw_text, gemini
):
    """buyer_accepted only stands if the buyer's words are in the transcript."""
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": supplier_line(transcript).text,
            "deal_type": "credit",
            "amount": 150,
            "supplier_firm": True,
            "buyer_accepted": True,
            "buyer_quote": "Yes, absolutely, we accept all of that.",
        }]),
    )
    assert len(kept) == 1
    assert kept[0].buyer_accepted is False, "an unquotable agreement is no agreement"
    assert kept[0].buyer_quote is None


# ---------- malformed proposals ----------

@pytest.mark.parametrize("proposal", [
    {"deal_type": "credit", "amount": 150, "supplier_firm": True, "buyer_accepted": False},
    {"quote": "", "deal_type": "credit", "amount": 150, "supplier_firm": True, "buyer_accepted": False},
    {"quote": "x", "deal_type": "refund", "amount": 150, "supplier_firm": True, "buyer_accepted": False},
])
def test_a_malformed_proposal_is_dropped(transcript, raw_text, gemini, proposal):
    assert ai.propose_deals(transcript, raw_text, client=answering([proposal])) == []


def test_a_credit_with_no_amount_is_dropped(transcript, raw_text, gemini):
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": supplier_line(transcript).text,
            "deal_type": "credit",
            "supplier_firm": True,
            "buyer_accepted": False,
        }]),
    )
    assert kept == []


def test_a_negative_amount_is_dropped(transcript, raw_text, gemini):
    """The Deal rules require a positive amount, and they still apply."""
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": supplier_line(transcript).text,
            "deal_type": "credit",
            "amount": -150,
            "supplier_firm": True,
            "buyer_accepted": False,
        }]),
    )
    assert kept == []


def test_an_empty_answer_is_fine(transcript, raw_text, gemini):
    assert ai.propose_deals(transcript, raw_text, client=answering([])) == []


# ---------- a good proposal ----------

def test_a_real_quote_becomes_a_deal(transcript, raw_text, gemini):
    line = supplier_line(transcript)
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": line.text,
            "deal_type": "credit",
            "amount": 150,
            "supplier_firm": True,
            "buyer_accepted": False,
        }]),
    )
    assert len(kept) == 1
    deal = kept[0]
    assert deal.quote == line.text
    assert deal.supplier_speaker == line.speaker
    assert deal.po_number == transcript.po_number
    assert str(deal.amount) == "150.00"


def test_a_model_deal_can_never_apply_itself(transcript, raw_text, gemini):
    """The safety interlock.

    A deal counts only at MIN_CONFIDENCE or above. Everything a model finds
    sits below that, so it reaches a human before it can touch an invoice.
    """
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": supplier_line(transcript).text,
            "deal_type": "credit",
            "amount": 150,
            "supplier_firm": True,
            "buyer_accepted": False,
        }]),
    )
    assert kept[0].confidence < MIN_CONFIDENCE


def test_the_ceiling_cannot_be_raised_past_the_interlock(
    transcript, raw_text, gemini, monkeypatch
):
    """Even a reckless setting cannot let a model auto-approve."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_confidence_ceiling", 0.99)
    kept = ai.propose_deals(
        transcript, raw_text,
        client=answering([{
            "quote": supplier_line(transcript).text,
            "deal_type": "credit",
            "amount": 150,
            "supplier_firm": True,
            "buyer_accepted": False,
        }]),
    )
    assert kept[0].confidence < MIN_CONFIDENCE


# ---------- failures must not break an upload ----------

def test_a_dead_provider_leaves_the_rules_working(
    transcript, raw_text, gemini, monkeypatch
):
    monkeypatch.setattr(
        ai, "_ask",
        lambda *a, **k: (_ for _ in ()).throw(ai.AIError("provider down")),
    )
    assert find_deals(transcript, raw_text) == extract_deals(transcript, raw_text)


def test_a_refused_request_raises_for_scripts(transcript, raw_text, gemini):
    with pytest.raises(ai.AIError, match="403"):
        ai.propose_deals(transcript, raw_text, client=answering([], status=403))


def test_a_missing_key_says_so(transcript, raw_text, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_backend", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    with pytest.raises(ai.AIError, match="GEMINI_API_KEY"):
        ai.propose_deals(transcript, raw_text)


def test_an_unknown_backend_is_refused_by_name(transcript, raw_text, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_backend", "llama")
    with pytest.raises(ai.AIError, match="llama"):
        ai.propose_deals(transcript, raw_text)


def test_answer_that_is_not_json_is_refused(transcript, raw_text, gemini):
    def handler(request):
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Sure! Here you go:"}]}}]},
        )

    with pytest.raises(ai.AIError, match="did not return JSON"):
        ai.propose_deals(
            transcript, raw_text,
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        )


# ---------- merging with the rules ----------

def test_the_rules_win_a_tie(transcript, raw_text, gemini, monkeypatch):
    """Both finders see the same promise: keep the reproducible one."""
    from_rules = extract_deals(transcript, raw_text)
    assert from_rules, "fixture should contain at least one rule-found deal"
    original = from_rules[0]

    monkeypatch.setattr(
        ai, "propose_quietly",
        lambda t, r, c=None: [original.model_copy(update={"confidence": 0.5})],
    )

    merged = find_deals(transcript, raw_text)
    assert len(merged) == len(from_rules)
    same = next(d for d in merged if d.quote == original.quote)
    assert same.confidence == original.confidence, "the rules' score must survive"


def test_what_the_rules_missed_is_added(transcript, raw_text, gemini, monkeypatch):
    from_rules = extract_deals(transcript, raw_text)
    invented = from_rules[0].model_copy(
        update={"quote": "a different line entirely", "confidence": 0.89}
    )
    monkeypatch.setattr(ai, "propose_quietly", lambda t, r, c=None: [invented])

    merged = find_deals(transcript, raw_text)
    assert len(merged) == len(from_rules) + 1


def test_the_request_carries_the_key_and_asks_for_json(transcript, raw_text, gemini):
    """What actually goes over the wire."""
    seen = {}

    def handler(request):
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        seen["url"] = str(request.url)
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": '{"deals": []}'}]}}]}
        )

    ai.propose_deals(
        transcript, raw_text,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    assert seen["key"] == "test-key"
    assert "generateContent" in seen["url"]
    config = seen["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"]["properties"]["deals"]["type"] == "array"
    assert "supplier" in seen["body"]["systemInstruction"]["parts"][0]["text"].lower()


def test_the_transcript_is_sent_and_nothing_is_attached(transcript, raw_text, gemini):
    """Only the conversation leaves this building.

    Not a keyword scan — the speakers may well say "invoice" on the call,
    and their own words are the thing being sent. What this pins down is
    that the prompt is *exactly* the transcript lines and nothing has been
    quietly attached to it: no invoice record, no purchase order, no
    amounts from the database, no audit trail.
    """
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": '{"deals": []}'}]}}]}
        )

    ai.propose_deals(
        transcript, raw_text,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    parts = seen["body"]["contents"]
    assert len(parts) == 1 and len(parts[0]["parts"]) == 1
    assert parts[0]["parts"][0]["text"] == ai._transcript_for_prompt(transcript)

    # and the body carries only the four keys we meant to send
    assert set(seen["body"]) == {"contents", "systemInstruction", "generationConfig"}
