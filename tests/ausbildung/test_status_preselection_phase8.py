"""Phase 8: Empfehlungsdaten und statische Editor-Schutzprüfungen.

Die statischen JavaScript-Tests sind ausdrücklich KEINE Browsertests. Die
Interaktion im realen Load-Editor muss zusätzlich manuell bzw. mit einer
separat freigegebenen Browserautomatisierung abgenommen werden.
"""
from pathlib import Path

import pytest

from app.services.jump_balance import (
    AffQuota,
    CourseQuota,
    classic_preselection_candidates,
)

ROOT = Path(__file__).resolve().parents[2]
COURSE_STATUS = {
    "Schüler Ek 1": "course_ek1",
    "Schüler Ek 2": "course_ek2",
    "Schüler Ergänz 4": "course_ergaenz",
    "Schüler GK 6": "course_gk",
}


def _quotas(**values):
    result = {
        code: CourseQuota(code, code, 0, 0)
        for code in COURSE_STATUS.values()
    }
    for code, (entitlement, consumed) in values.items():
        result[code] = CourseQuota(code, code, entitlement, consumed)
    return result


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("course_ek1", "Schüler Ek 1"),
        ("course_ek2", "Schüler Ek 2"),
        ("course_ergaenz", "Schüler Ergänz 4"),
        ("course_gk", "Schüler GK 6"),
    ],
)
def test_classic_preselection_uses_each_open_course(code, status):
    jumps = {"course_ek1": 1, "course_ek2": 2, "course_ergaenz": 4, "course_gk": 6}[code]
    quotas = _quotas(**{code: (jumps, 0)})
    assert classic_preselection_candidates(quotas, COURSE_STATUS) == [status]


def test_classic_preselection_keeps_multiple_open_courses_without_priority():
    quotas = _quotas(course_ek1=(1, 0), course_ek2=(2, 1), course_gk=(6, 6))
    assert classic_preselection_candidates(quotas, COURSE_STATUS) == [
        "Schüler Ek 1",
        "Schüler Ek 2",
    ]


def test_classic_preselection_falls_back_to_schueler_only_without_open_course():
    assert classic_preselection_candidates(_quotas(), COURSE_STATUS) == ["Schüler"]
    exhausted = _quotas(course_ek1=(1, 1), course_ek2=(2, 2), course_gk=(6, 6))
    assert classic_preselection_candidates(exhausted, COURSE_STATUS) == ["Schüler"]


def _aff(regular_2=0, regular_1=0, *, repeat_2=0, repeat_1=0, single_2=0, single_1=0, entitlement=7):
    return AffQuota(
        entitlement=entitlement,
        regular_2=regular_2,
        regular_1=regular_1,
        repeat_2=repeat_2,
        repeat_1=repeat_1,
        single_2=single_2,
        single_1=single_1,
    )


def test_aff_preselection_follows_existing_phase_remainders():
    assert _aff(regular_2=0).next_regular_status == "Schueler-Aff-2"
    assert _aff(regular_2=2).next_regular_status == "Schueler-Aff-2"
    assert _aff(regular_2=3).next_regular_status == "Schueler-Aff-1"
    assert _aff(regular_2=3, regular_1=3).next_regular_status == "Schueler-Aff-1"
    assert _aff(regular_2=3, regular_1=4).next_regular_status is None
    assert _aff(entitlement=0).next_regular_status is None


def test_aff_paid_entries_do_not_change_preselection_phase():
    quota = _aff(regular_2=1, repeat_2=4, repeat_1=3, single_2=2, single_1=1)
    assert quota.next_regular_status == "Schueler-Aff-2"
    assert quota.phase2_remaining == 2


def _js():
    return (ROOT / "app" / "static" / "load" / "load_editor.js").read_text(encoding="utf-8")


def _block(js, start, end):
    return js[js.index(start):js.index(end, js.index(start))]


def test_preselection_is_limited_to_direct_person_and_height_contexts():
    js = _js()
    person = _block(js, 'btn.addEventListener("click", async () => {', "// Schirmmiete sofort")
    height = _block(js, "// Sitz-Höhen", "// Guards & Styles")
    restore = _block(js, "async function restoreDraft(", "async function maybeAutoRestoreDraft()")
    paste = _block(js, "async function setSeatFromEntry(", "async function pasteEntriesSequentially")
    assert "captureTrainingPreselectionContext(seat)" in person
    assert "applyStatusFilterForSeat(seat, trainingContext)" in person
    assert "captureTrainingPreselectionContext(seat)" in height
    assert "applyStatusFilterForSeat(seat, trainingContext)" in height
    assert "captureTrainingPreselectionContext" not in restore
    assert "captureTrainingPreselectionContext" not in paste


def test_preselection_uses_height_only_after_user_choice():
    js = _js()
    helper = _block(js, "async function applyTrainingStatusPreselection", "async function syncAffRepeatUi")
    assert 'hselForFilter.dataset.userModified === "1"' in helper
    assert 'const seatHeightVal = heightUserChosen ? safeStr(hselForFilter?.value) : "";' in helper
    assert "loadSeatStatusList(seat, context.personId, p, seatHeightVal)" in helper
    assert "context.personId,\n    seatHeightVal,\n    context.pricingModelId" in helper
    assert "p, context.heightM)" not in helper
    assert "courseQuota.has_any_course === false && !affCourseOpen" in helper
    assert "courseQuota.warning_no_course" in helper


def test_preselection_guards_saved_manual_and_stale_contexts():
    js = _js()
    helper = _block(js, "async function applyTrainingStatusPreselection", "async function syncAffRepeatUi")
    finish = _block(js, "function finishTrainingPreselection", "async function applyTrainingStatusPreselection")
    assert "context.savedStatus || context.personInitial || context.serverHeight" in js
    assert "trainingManualStatusProtected(context)" in finish
    assert "trainingContextIsCurrent(context)" in helper
    assert "trainingContextIsCurrent(context)" in finish
    assert "preventDefault" not in helper
    assert ".checked = true" not in helper
    assert "is_aff_single" not in helper


def test_submit_handlers_do_not_call_preselection():
    js = _js()
    submit_guard = _block(js, "window.bindSubmitGuard = function", "window.bindAffRepeatConfirm = function")
    aff_confirm = _block(js, "window.bindAffRepeatConfirm = function", "// 20) Autocomplete")
    assert "applyTrainingStatusPreselection" not in submit_guard
    assert "applyTrainingStatusPreselection" not in aff_confirm
    assert "requestTrainingRuleValidation" not in submit_guard
    assert "requestTrainingRuleValidation" not in aff_confirm


def test_mixed_aff_priority_precedes_classic_fallback_and_preserves_options():
    js = _js()
    helper = _block(js, "async function applyTrainingStatusPreselection", "async function syncAffRepeatUi")
    assert helper.index("if (affEligible)") < helper.index("if (!selected && !affCourseOpen && classicCandidates.length === 1)")
    assert "selected = affCandidate" in helper
    assert "preferred = affCandidate" in helper
    assert "classicCandidates.length > 1" in helper
    assert "courseQuota.preselection_candidates" in helper
    assert "affQuota.next_regular_status" in helper


def test_preferred_option_is_context_bound_and_value_neutral():
    js = _js()
    block = _block(js, "function applyTrainingPreferredOption", "function finishTrainingPreselection")
    assert "trainingPreferenceKey(trainingContextSnapshot(seat))" in block
    assert "const selectedValue = select.value" in block
    assert "select.value = selectedValue" in block
    assert "submitMs" in js


def test_aff_teacher_shortage_is_hint_not_schueler_fallback():
    js = _js()
    helper = _block(js, "async function applyTrainingStatusPreselection", "async function syncAffRepeatUi")
    assert 'item.code === "aff2_missing_teachers"' in helper
    assert 'item.code === "aff_teachers_insufficient"' in helper
    assert "if (!selected && !affCourseOpen && classicCandidates.length === 1)" in helper
    assert "Für diesen AFF-2-Sprung werden zwei AFF-Lehrer benötigt." in helper
    assert "die Speichervalidierung bleibt verbindlich" in helper
    assert "aff_assignment_invalid" in helper


def test_person_search_passes_course_height_and_generation_context():
    js = _js()
    block = _block(js, "async function runSearch", "function close")
    assert 'params.set("status_code", statusCode)' in block
    assert 'params.set("height_m", heightM)' in block
    assert 'params.set("pricing_model_id", pricingModelId)' in block
    assert "result.generation !== searchGeneration" in block
    assert "result.statusCode !== getStatusCode()" in block
    assert "result.heightM !== safeStr(elHeight(seat)?.value)" in block
    assert "result.personId !== safeStr(elPersonId(seat)?.value)" in block
    assert 'list.innerHTML = "";' in block
