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


def test_completion_guard_uses_full_form_without_marking_own_snapshot_reads():
    js = _js()
    start = js.index("function collectSaveStateSnapshot()")
    end = js.index("function discardDraft", start)
    block = js[start:end]
    assert "new FormData(form)" in block
    assert "__readingSaveState = true" in block
    assert "if (__readingSaveState) return;" in block
    assert 'form.addEventListener("formdata"' in block
    assert "current !== __saveStateBaseline" in block
    assert "ev.preventDefault();" in block
    assert "if (checkbox && !checkbox.checked) ev.preventDefault();" in block
    assert "Bitte zuerst die Änderungen am Load speichern." in js
    assert (
        'const SAVE_STATE_IGNORED_FIELDS = new Set(["return_to", "show", '
        '"period", "from", "to"]);'
    ) in js


def test_save_pending_is_cleared_only_after_success_or_explicit_discard():
    js = _js()
    restore_start = js.index("async function maybeAutoRestoreDraft()")
    saved_start = js.index("if (savedFlash) {", restore_start)
    saved_end = js.index("const draftObj", saved_start)
    saved_block = js[saved_start:saved_end]
    assert saved_block.index("clearSavePending(loadId)") < saved_block.index(
        "discardDraft(loadId)"
    )

    discard_start = js.index('qs("#draft-discard-btn")')
    discard_end = js.index("function removeDraftBar", discard_start)
    assert "clearSavePending(loadId)" in js[discard_start:discard_end]

    generic_start = js.index("function discardDraft(loadId)")
    generic_end = js.index("function ensureDraftBar", generic_start)
    assert "clearSavePending" not in js[generic_start:generic_end]


def test_save_state_baseline_is_set_after_existing_draft_restore():
    js = _js()
    start = js.index("async function initEditor()")
    block = js[start:]
    before = block.index("const saveStateBeforeDraftRestore")
    restore = block.index("await maybeAutoRestoreDraft()", before)
    baseline = block.index("__saveStateBaseline = draftChangedForm", restore)
    bind = block.index("bindSaveStateTracking(form);", baseline)
    assert before < restore < baseline < bind
    assert "saveStateBeforeDraftRestore !== collectSaveStateSnapshot()" in block


def test_completion_template_keeps_explicit_checkbox_confirmation():
    html = (
        ROOT / "app" / "templates" / "load" / "partials" / "editor_inner.html"
    ).read_text(encoding="utf-8")
    assert 'id="load-complete-form"' in html
    assert "form-check-input complete-confirm-checkbox" in html
    assert 'for="complete_confirm_{{ load.id }}"' in html
    assert "btn btn-sm btn-success complete-ok-btn" in html
    assert "function toggleCompleteConfirm" in html
    assert "function syncCompleteOkState" in html


def test_completion_checkbox_has_scoped_high_contrast_styles():
    html = (
        ROOT / "app" / "templates" / "load" / "partials" / "editor_inner.html"
    ).read_text(encoding="utf-8")
    start = html.index(".complete-form-wrapper .form-check-input.complete-confirm-checkbox")
    end = html.index("</style>", start)
    css = html[start:end]
    assert "width: 1.3rem" in css
    assert "height: 1.3rem" in css
    assert "border: 2px solid #343a40" in css
    assert ".complete-form-wrapper .form-check-input.complete-confirm-checkbox:checked" in css
    assert ".complete-form-wrapper .form-check-input.complete-confirm-checkbox:focus" in css
    assert "padding-left: .35rem" in css
    assert "cursor: pointer" in css
    assert "@media (max-width: 576px)" in css


def test_draft_identity_is_stored_and_checked_for_auto_and_manual_restore():
    js = _js()
    collect_start = js.index("function collectDraftSnapshot()")
    collect_end = js.index("function saveDraftNow", collect_start)
    assert "loadCreatedAt: loadCreatedAtIdentity()" in js[collect_start:collect_end]

    helper_start = js.index("function draftBelongsToCurrentLoad")
    helper_end = js.index("function loadDraft", helper_start)
    helper = js[helper_start:helper_end]
    assert "safeStr(currentLoadId) !== safeStr(loadId)" in helper
    assert "if (!identity || createdAt === null) return false;" in helper
    assert "return draftIdentity === identity;" in helper
    assert "savedAt >= createdAt" in helper
    assert "savedAt <= nowMs()" in helper

    restore_start = js.index("async function restoreDraft(")
    restore_end = js.index("async function maybeAutoRestoreDraft()", restore_start)
    restore = js[restore_start:restore_end]
    assert "if (!draftBelongsToCurrentLoad(loadId, draftObj)) return;" in restore

    html = (
        ROOT / "app" / "templates" / "load" / "partials" / "editor_inner.html"
    ).read_text(encoding="utf-8")
    assert 'data-load-created-at="{{ load.created_at.isoformat() }}"' in html


def test_submit_and_pending_markers_are_limited_to_current_load_creation():
    js = _js()
    submit_start = js.index("function getLastSubmitMs")
    submit_end = js.index("function clearLastSubmit", submit_start)
    assert "n < createdAt" in js[submit_start:submit_end]

    pending_start = js.index("function setSavePending")
    pending_end = js.index("function clearSavePending", pending_start)
    pending = js[pending_start:pending_end]
    assert "String(nowMs())" in pending
    assert 'raw === "1"' in pending
    assert "getLastSubmitMs(loadId) > 0" in pending
    assert "pendingAt >= createdAt" in pending
