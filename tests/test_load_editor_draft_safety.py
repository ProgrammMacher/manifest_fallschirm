"""Statische Schutzprüfungen für die Load-Draft- und Höhenlogik.

Die eigentliche Browserinteraktion wird ergänzend manuell geprüft; diese Tests
verhindern, dass die zuletzt korrigierten Schutzpfade unbemerkt entfernt werden.
"""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _js() -> str:
    return (ROOT / "app" / "static" / "load" / "load_editor.js").read_text(
        encoding="utf-8"
    )


def test_auto_restore_never_overrides_saved_flash_or_submitted_state():
    js = _js()
    start = js.index("async function maybeAutoRestoreDraft()")
    end = js.index("// 27) Init", start)
    block = js[start:end]
    assert "Load gespeichert" in block
    assert "discardDraft(loadId)" in block
    assert "getLastSubmitMs(loadId)" in block
    assert "draftsEquivalent(draftObj, __serverDraftBaseline)" in block


def test_draft_restore_clamps_only_after_restoring_seat_heights():
    js = _js()
    start = js.index("async function restoreDraft(")
    end = js.index("async function maybeAutoRestoreDraft()", start)
    block = js[start:end]
    seat_loop = block.index("for (const e of seats)")
    final_clamp = block.index("applyLoadHeightToSeatDefaults(currentLoadHeight")
    assert seat_loop < final_clamp
    assert "enforceSeatHeightNotAboveLoad(hSel)" not in block


def test_aff_confirm_only_intercepts_when_candidates_exist():
    js = _js()
    fn_start = js.index("window.bindAffRepeatConfirm = function")
    start = js.index('form.addEventListener("submit"', fn_start)
    end = js.index("}, { capture: true });", start)
    block = js[start:end]
    assert "const affCandidates" in block
    assert "const classicCandidates" in block
    assert (
        block.index("if (!affCandidates.length && !classicCandidates.length) return;")
        < block.index("ev.preventDefault();")
    )
    assert "apiFailed" in block
    assert "Die Warnprüfung konnte nicht abgeschlossen werden" in block
    assert "Speicherung abgebrochen" in block


def test_classic_student_unchanged_requires_same_person_and_status():
    js = _js()
    start = js.index("function classicStudentSeats()")
    end = js.index('form.addEventListener("submit"', start)
    block = js[start:end]
    assert "pidInitial === pid" in block
    assert "savedStatus === currentStatus" in block


def test_editor_marks_only_saved_occupied_seat_heights():
    html = (
        ROOT / "app" / "templates" / "load" / "partials" / "editor_inner.html"
    ).read_text(encoding="utf-8")
    assert "data-server-height=" in html
    assert "if entry and entry.person_id else ''" in html
