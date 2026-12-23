from app.services.note_intent import recent_notes_count


def test_pure_recency_requests_detected() -> None:
    assert recent_notes_count("list recent notes") == 3
    assert recent_notes_count("can you list the last 3 notes") == 3
    assert recent_notes_count("list last 2 notes") == 2
    assert recent_notes_count("show my latest notes") == 3
    assert recent_notes_count("newest note") == 3
    assert recent_notes_count("give me the last five notes please") == 5


def test_topical_requests_are_not_recency() -> None:
    assert recent_notes_count("recent notes about fame") is None
    assert recent_notes_count("what did I save about the meeting?") is None
    assert recent_notes_count("delete my last note") is None
