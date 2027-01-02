"""Slice E E2E regressions (2027-01-01): streaming citation budget,
Hindi grounded-number/verdict guards, fastpath field sanitisation,
dossier single audit row. Unit-level: no Ollama, no DB seeding."""
import uuid
from types import SimpleNamespace


def _retrieved(n, score=0.9):
    return [SimpleNamespace(
        document=SimpleNamespace(
            id=uuid.uuid4(), title=f"SOP {i}", rev_code="A",
            source_type="SOP", internal_route="/sop-vault"),
        chunk=SimpleNamespace(text=f"torque 25 Nm chunk {i}",
                              section_ref=None),
        score=score) for i in range(n)]


def test_stream_guard_sized_to_packed_context(monkeypatch):
    """6 retrieved -> pack keeps 3. A model token [SRC-6] must
    never flush to the client (pre-fix the guard was sized to
    the pre-pack list and emitted it; only done was cleaned)."""
    from app.ai import router as ai_router

    class FakeClient:
        chat_model = "fake"

        def chat_stream(self, messages):
            yield "Torque 25 Nm [SRC-6] [SRC-1]"

    monkeypatch.setattr(ai_router, "get_client",
                        lambda s=None: FakeClient())
    monkeypatch.setattr(
        ai_router, "_log_interaction",
        lambda *a, **k: SimpleNamespace(id=uuid.uuid4()))
    gen = ai_router._stream_chat(
        None, SimpleNamespace(id=uuid.uuid4()),
        SimpleNamespace(message="torque?", language=None),
        _retrieved(6), 0.9, SimpleNamespace())
    out = "".join(gen)
    token_frames = [ln for ln in out.splitlines()
                    if '"token"' in ln]
    assert token_frames and "[SRC-6]" not in "".join(token_frames)
    assert "[SRC-1]" in out and "event: done" in out


def test_hindi_spelled_number_grounded_guard():
    from app.ai.safety import guard_answer
    # Invented Hindi spec: same laundering as "fifty Nm".
    assert "[verify]" in guard_answer(
        "Torque पचास Nm hai [SRC-1]", ["Torque limit documented"])
    # Evidence-grounded Hindi word / digit form both pass.
    assert "पचास" in guard_answer(
        "Torque पचास Nm hai [SRC-1]", ["Torque पचास Nm"])
    assert "50" in guard_answer(
        "Torque 50 Nm hai [SRC-1]", ["Torque पचास Nm"])


def test_hinglish_verdict_stripped_procedural_kept():
    from app.ai.safety import strip_verdict_phrases
    assert "approved" not in strip_verdict_phrases(
        "Yeh part approved hai [SRC-1]")
    assert "reject kar do" not in strip_verdict_phrases(
        "Is lot ko reject kar do [SRC-1]")
    # Procedural SOP wording (no demonstrative subject) survives.
    kept = strip_verdict_phrases(
        "NG ho to lot ko SOP ke hisab se quarantine karo [SRC-1]")
    assert "quarantine" in kept


def test_fastpath_list_sanitises_master_data_fields():
    """part_number/revision are free text: a forged [SRC-99] or
    URL in master data must not reach the instant answer."""
    import datetime

    from app.ai import fastpath

    class FakeQuery:
        # inspection_list_answer reuses one query object for the
        # counts .all() then the rows .all().
        def __init__(self, state):
            self._state = state

        def filter(self, *a):
            return self

        def with_entities(self, *a):
            return self

        def group_by(self, *a):
            return self

        def join(self, *a):
            return self

        def order_by(self, *a):
            return self

        def limit(self, *a):
            return self

        def all(self):
            return self._state.pop(0)

    now = datetime.datetime(2026, 12, 31,
                            tzinfo=datetime.timezone.utc)
    row = ("FPA-2026-000001", "SUBMITTED", "MLD-06",
           "PN [SRC-99] https://evil.test", "A [SRC-98]",
           "B1 www.evil.test", now, now, uuid.uuid4())
    counts = [("SUBMITTED", 1)]

    class FakeDb:
        def __init__(self):
            self.state = [counts, [row]]

        def query(self, *a):
            return FakeQuery(self.state)

    user = SimpleNamespace(
        id=uuid.uuid4(),
        roles=[SimpleNamespace(code="QUALITY_ENGINEER")])
    result = fastpath.inspection_list_answer(FakeDb(), user)
    answer = result["answer"]
    assert "[SRC-99]" not in answer and "[SRC-98]" not in answer
    assert "evil.test" not in answer
    assert answer.count("[SRC-") == 1  # only the real citation
    assert result["citations"][0]["tag"] == "SRC-1"


def test_dossier_json_single_interaction_log():
    """Source-level guard: exactly one _log_interaction call in
    the dossier handler (JSON previously logged twice)."""
    import inspect

    from app.ai import router as ai_router
    src = inspect.getsource(ai_router.machine_dossier)
    assert src.count("_log_interaction(") == 1
