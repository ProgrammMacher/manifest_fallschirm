from __future__ import annotations

from datetime import date, datetime
from html import escape, unescape
import json
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

import pytest

import chrome_isolation


ROOT = Path(__file__).resolve().parents[1]
BROWSER = chrome_isolation.CHROME_EXECUTABLE


def _status_registry_html() -> str:
    from app.helpers.status_code import DISPLAY_LABELS, OFFICIAL_STATUS_CODES, get_status_groups

    def attr(value) -> str:
        return escape(json.dumps(value, ensure_ascii=False), quote=True)

    return (
        "<div id='status-registry-config' "
        f"data-official-status-codes='{attr(list(OFFICIAL_STATUS_CODES))}' "
        f"data-status-groups='{attr(get_status_groups())}' "
        f"data-display-labels='{attr(DISPLAY_LABELS)}' hidden></div>"
    )


@pytest.fixture(scope="module")
def browser_results(tmp_path_factory):
    if BROWSER is None or not BROWSER.is_file():
        pytest.skip("Chrome is required; configure MANIFEST_TEST_CHROME if needed")
    root = tmp_path_factory.mktemp("load_browser_reference")
    source = (ROOT / "app" / "static" / "load" / "load_editor.js").read_text(encoding="utf-8")
    marker = "  window.initLoadEditor = initEditorOnce;"
    assert source.count(marker) == 1
    hook = """  window.__loadReference = {
      computeTandemBlocks: blockAlgorithms.computeTandemBlocks,
      computeInstructionBlocks: blockAlgorithms.computeInstructionBlocks,
      applySeatBlockHighlights, allowedStatusesForPerson,
      personAllowedForStatus, isPersonAllowedForSelectedStatus,
      isAffStudentStatus, isAffTeacherStatus, isAuffuellerAllowedForSeat,
      normalizeEntryArray, setSeatFromEntry, pasteClipboardIntoEditor, bindSeatDropTargets,
      getBaseSeatCount, setExtraSeatsUiCount, getExtraSeatsUiCount,
      setLoadHeightValue, populateStatusSelect, computeWarnings, loadSeatStatusList,
      applyStatusFilterForSeat, isOfficialStatusCode, ensureStatusOption,
      isStatusForbiddenForGearRental, renderGearRentalUi,
      resolveAffectedSeats: validationFeedback.resolveAffectedSeats,
      renderLoadValidationFeedback: validationFeedback.renderLoadValidationFeedback,
      setPayloadState: (total, max) => { lastPayloadTotal = total; lastMaxPayload = max; },
      updatePayloadSum, refreshPayloadWeights, bindAircraftSeatVisibility, afterSeatChange,
      setCachedPerson: (id, person) => { personCache[id] = person; },
      setPricingSpecialStatusList: (items) => { pricingSpecialStatusList = items; },
      setTransferLoadHeight: (height) => { currentLoadHeight = height; },
      setPricingSpecialStatusSelection
    };
"""
    source = source.replace(marker, hook + marker)
    harness = (ROOT / "tests" / "load_rule_browser_reference.js").read_text(encoding="utf-8")
    (root / "load_editor.js").write_text(source, encoding="utf-8")
    (root / "load_block_algorithms.js").write_text(
        (ROOT / "app" / "static" / "load" / "load_block_algorithms.js").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (root / "load_validation_feedback.js").write_text(
        (ROOT / "app" / "static" / "load" / "load_validation_feedback.js").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (root / "load_blocks_view.js").write_text(
        (ROOT / "app" / "static" / "load" / "load_blocks_view.js").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (root / "harness.js").write_text(harness, encoding="utf-8")
    list_template = (ROOT / "app" / "templates" / "load" / "list_inner.html").read_text(encoding="utf-8")
    list_script = list_template.split("<script>", 1)[1].split("</script>", 1)[0]
    (root / "list_source.js").write_text(list_script, encoding="utf-8")
    page = root / "reference.html"
    page.write_text(
        '<!doctype html><meta charset="utf-8">'
        + _status_registry_html()
        + '<pre id="result"></pre>'
        '<script src="load_editor.js"></script><script src="harness.js"></script>',
        encoding="utf-8",
    )
    result = subprocess.run(
        [str(BROWSER), "--headless", "--disable-gpu", "--disable-background-networking",
         "--allow-file-access-from-files",
         "--no-first-run", "--virtual-time-budget=15000",
         f"--user-data-dir={root / 'profile'}", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=True,
    )
    match = re.search(r'<pre id="result">(.*?)</pre>', result.stdout, re.DOTALL)
    assert match, result.stderr
    return json.loads(unescape(match.group(1)))


@pytest.fixture(scope="module")
def load_app(tmp_path_factory):
    home = tmp_path_factory.mktemp("load_rule_reference")
    patch = pytest.MonkeyPatch()
    for key, value in {
        "MANIFEST_RUNTIME_HOME": str(home),
        "MANIFEST_DB_PATH": str(home / "test.db"),
        "MANIFEST_SECRETS_PATH": str(home / "secrets" / "auth_config.json"),
        "MANIFEST_ENV": "dev",
        "MANIFEST_AUTO_CREATE_DB": "1",
        "MANIFEST_AUTO_DB_UPGRADE": "0",
    }.items():
        patch.setenv(key, value)
    from app import create_app, db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz

    try:
        app = create_app()
        app.config.update(TESTING=True)
        with app.app_context():
            db.session.remove()
            database = db.engine.url.database
            assert database is not None
            assert Path(database).resolve() == (home / "test.db").resolve()
            db.create_all()
            field = Flugplatz(name="Referenzplatz", color="#123456", active=True)
            aircraft = Aircraft(type="Referenz", registration="D-REF", seats=4, active=True)
            db.session.add_all([field, aircraft])
            db.session.commit()
            try:
                yield app, field.id, aircraft.id
            finally:
                db.session.remove()
                db.engine.dispose()
    finally:
        patch.undo()


def person(**attributes):
    from app import db
    from app.models.person import Person

    p = Person(first_name="Test", last_name="Person", phone="123", weight_kg=80, **attributes)
    db.session.add(p)
    db.session.flush()
    return p


def new_load(load_app, seats=4, **attributes):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.load import Load

    _, field_id, aircraft_id = load_app
    aircraft = db.session.get(Aircraft, aircraft_id)
    assert aircraft is not None
    aircraft.seats = seats
    load = Load(load_number=1, status="open", height_m=3000,
                airfield_id=field_id, aircraft_id=aircraft_id, **attributes)
    db.session.add(load)
    db.session.commit()
    return load


def save_and_complete(load_app, load, entries, load_height=3000, student_confirm=()):
    from app import db
    from app.models.load import Load

    app, _, _ = load_app
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    form = {"height_m": str(load_height)}
    for seat, p, status, height in entries:
        form.update({
            f"seat_{seat}_person": str(p.id),
            f"seat_{seat}_status_code": status,
            f"seat_{seat}_height_m": str(height),
        })
    for seat in student_confirm:
        form[f"seat_{seat}_student_confirm"] = "1"
    load_id = load.id
    response = client.post(f"/loads/{load_id}/save", data=form)
    assert response.status_code == 302
    with client.session_transaction() as session:
        flashes = session.pop("_flashes", [])
    db.session.expire_all()
    saved = db.session.get(Load, load_id)
    assert saved is not None
    saved_entries = sorted((e.seat, e.person_id, e.status_code, e.height_m) for e in saved._entries_list())
    response = client.post(f"/loads/{load_id}/complete")
    assert response.status_code == 302
    with client.session_transaction() as session:
        complete_flashes = session.pop("_flashes", [])
    db.session.expire_all()
    completed = db.session.get(Load, load_id)
    assert completed is not None
    return saved_entries, completed.status, flashes, complete_flashes


def complete_preexisting(load_app, entries, seats=4):
    from app import db
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    app, _, _ = load_app
    load = new_load(load_app, seats=seats)
    for seat, p, status, height in entries:
        db.session.add(LoadEntry(load_id=load.id, person_id=p.id, seat=seat,
                                 status_code=status, height_m=height))
    db.session.commit()
    load_id = load.id
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    assert client.post(f"/loads/{load_id}/complete").status_code == 302
    with client.session_transaction() as session:
        flashes = session.pop("_flashes", [])
    db.session.expire_all()
    completed = db.session.get(Load, load_id)
    assert completed is not None
    return completed.status, flashes


def test_tandem_three_person_new_load_and_legacy_completion(load_app, browser_results):
    from app.services.load_rules import RuleSeat, validate_complete_load
    from app.services.tandem_block_service import build_tandem_blocks

    guest = person(is_tandem_guest=True)
    master_video = person(is_tandemmaster=True, is_video=True)
    load = new_load(load_app)
    saved, status, _, _ = save_and_complete(load_app, load, [
        (1, guest, "G-TD-Video", 3000), (2, master_video, "TD", 3000),
        (3, master_video, "Video", 3000),
    ])
    assert browser_results["tandem"] == []
    assert not any(
        "Tandemrollen" in warning
        for warning in browser_results["tandemWarnings"]
    )
    assert "Max. Nutzlast überschritten!" in browser_results["tandemWarnings"]
    strict_result = validate_complete_load([
        RuleSeat(1, guest.id, "G-TD-Video"),
        RuleSeat(2, master_video.id, "TD"),
        RuleSeat(3, master_video.id, "Video"),
    ], 4, legacy=False)
    distinct_violation = next(
        violation for violation in strict_result.violations
        if violation.code == "tandem_people_not_distinct"
    )
    assert distinct_violation.seat_numbers == (2, 3)
    assert distinct_violation.person_ids == (master_video.id,)
    assert not saved and status == "completed"
    legacy_status, _ = complete_preexisting(load_app, [
        (1, guest, "G-TD-Video", 3000), (2, master_video, "TD", 3000),
        (3, master_video, "Video", 3000),
    ])
    assert legacy_status == "completed"
    assert not any(block.get("block_type") == "video3" for block in build_tandem_blocks(load))


def test_validation_feedback_browser_marks_priorities_and_navigates(browser_results):
    assert browser_results["feedbackSeatMap"] == [1, 2]
    assert browser_results["errorPlusWarningPriority"]["error"] is True
    assert browser_results["errorPlusWarningPriority"]["warning"] is False
    tooltip = browser_results["errorPlusWarningPriority"]["tooltip"]
    assert tooltip.index("Fehler:") < tooltip.index("Warnung:")
    assert browser_results["personIdTarget"] is True
    assert browser_results["duplicateWarning"] is True
    assert browser_results["duplicateWarningIcon"] == "i"
    assert browser_results["information"] is True
    assert browser_results["blockIds"] == "tandem:1-2"
    assert browser_results["bannerFirstSeverity"] is True
    assert browser_results["navigationHighlight"] is True
    assert browser_results["navigationHighlightCleared"] is True
    assert browser_results["scrolledSeat"] == 1
    assert browser_results["focusedSeat"] == 1


def test_special_status_options_bypass_person_status_filter(browser_results):
    assert browser_results["activeSpecialStatusInStatusSelect"] is True
    assert browser_results["specialStatusUsesSingleDropdown"] is True
    assert browser_results["specialStatusSelectableWithoutPersonStatus"] is True
    assert browser_results["inactiveSpecialStatusHiddenFromSelect"] is True
    assert browser_results["specialStatusSelectableByCategory"] == {
        "Verein": True,
        "Partner-Verein": True,
        "Partnerverein-Schüler": True,
        "Gast": True,
        "Lehrer": True,
        "Schüler": True,
        "Schüler mit unzulässigem Personenstatus": True,
        "AFF-Schüler": True,
        "AFF-Lehrer": True,
        "Mitflieger": True,
        "TD": True,
        "Video": True,
    }


def test_transfer_selection_drag_and_target_values(browser_results):
    assert browser_results["transferPayload"] == "Nutzlast: 190 kg / 1.200 kg"
    entries = browser_results["transferClipboard"]
    assert entries == [
        {"personId": "101", "status": "Gast", "pricingSpecialStatusId": "", "personName": "Normal"},
        {"personId": "102", "status": "__pricing_special_status__:17",
         "pricingSpecialStatusId": "17", "personName": "Sonder"},
    ]
    assert browser_results["transferDrag"] == entries
    assert browser_results["transferNormalOk"] is True
    assert browser_results["transferSpecialOk"] is True
    assert browser_results["transferSeats"] == [
        {"person": "101", "status": "Gast", "special": "", "height": "4000", "gear": False},
        {"person": "102", "status": "__pricing_special_status__:17",
         "special": "17", "height": "4000", "gear": False},
    ]
    assert browser_results["transferInactiveOk"] is False
    assert browser_results["transferInactiveSeat"] == ""
    assert browser_results["transferSingleDrop"] == {
        "person": "101", "status": "Gast", "height": "4000"
    }
    assert browser_results["transferPackageDrop"] == [
        {"person": "101", "status": "Gast", "height": "4000"},
        {"person": "102", "status": "__pricing_special_status__:17", "height": "4000"},
    ]
    assert browser_results["transferLegacyPayload"] == [
        {"personId": "101", "status": "Gast", "pricingSpecialStatusId": "", "personName": ""}
    ]
    assert browser_results["transferCapacity"] == 3


def test_gear_rental_checkbox_statuses_and_label(browser_results):
    for status in ("Video", "Lehrer", "Aff-Lehrer", "TD"):
        row = browser_results["gearRental"][status]
        assert row["forbidden"] is False
        assert row["present"] is True
        assert row["checked"] is True
        assert row["label"] == "Fallschirmmiete"

    forbidden_statuses = (
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4",
        "Schüler GK 6", "Schueler-Aff-1", "Schueler-Aff-2",
        "G-TD", "G-TD-Video", "Mitflieger",
    )
    for status in forbidden_statuses:
        row = browser_results["gearRental"][status]
        assert row["forbidden"] is True
        assert row["present"] is False


def test_interrupted_blocks_and_colors_reference(browser_results):
    from app.services.tandem_block_service import build_tandem_blocks

    definitions = [
        (21, "G-TD"), (22, "Lehrer"), (23, "Verein"), (24, "TD"),
        (25, "Schüler"), (26, "Mitflieger"), (27, "G-TD-Video"),
        (28, "Video"), (29, "TD"), (30, "Lehrer"), (31, "Schüler"),
    ]
    entries = [
        SimpleNamespace(id=seat, seat=seat, person_id=seat, status_code=status)
        for seat, status in definitions
    ]
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))
    server_blocks = {
        (block["block_type"], tuple(sorted(entry.seat for entry in block["entries"])))
        for block in blocks if block["type"] == "block"
    }
    assert server_blocks == {
        ("tandem2", (21, 24)), ("video3", (27, 28, 29)),
        ("instruction", (22, 25)), ("instruction", (30, 31)),
    }
    assert browser_results["interruptedTandem"] == [[27, 29, 28], [21, 24]]
    assert browser_results["interruptedInstruction"] == [[22, 25], [30, 31]]
    colors = browser_results["interruptedColors"]
    assert colors["21"] == colors["24"] and colors["21"] != colors["27"]
    assert colors["27"] == colors["28"] == colors["29"]
    assert colors["22"] == colors["25"] and colors["22"] != colors["30"]
    assert colors["30"] == colors["31"]
    assert colors["23"] == colors["26"] == []
    assert browser_results["singleStudentColor"] == ["instruction-seat-1"]


def test_instruction_secondary_assignment_is_consistent(load_app, browser_results):
    from app.services.tandem_block_service import build_tandem_blocks

    definitions = [(1, "Schüler"), (2, "Lehrer"), (3, "Lehrer"),
                   (4, "Lehrer"), (9, "Lehrer"), (10, "Schüler")]
    entries = [(seat, person(is_teacher=status == "Lehrer", is_student=status == "Schüler"),
                status, 3000) for seat, status in definitions]
    load = new_load(load_app, seats=10)
    saved, status, _, _ = save_and_complete(
        load_app, load, entries, student_confirm=(1, 10)
    )
    blocks = build_tandem_blocks(load)
    assert [4, 10] in browser_results["instruction"]
    assert len(saved) == 6 and status == "completed"
    assert any(any(entry.seat == 4 for entry in block.get("entries", []))
               for block in blocks if block["type"] == "block")


def test_dual_teacher_student_role(load_app, browser_results):
    from app.routes.load import _slot_for_person, _status_allowed_for_person_and_slot

    dual = person(is_teacher=True, is_student=True)
    load = new_load(load_app)
    saved, status, flashes, _ = save_and_complete(load_app, load, [(1, dual, "Schüler", 3000)])
    assert "Schüler" in browser_results["bothRoles"]
    assert browser_results["bothRolesStatusUrl"] == "/loads/api/status/list?person_id=123"
    assert _slot_for_person(dual) == "teacher"
    assert not _status_allowed_for_person_and_slot("Schüler", "Schüler", dual, "teacher")
    assert saved == [] and status == "completed"
    assert any("Status passt nicht zur Person" in message for _, message in flashes)
    existing_status, _ = complete_preexisting(load_app, [(1, dual, "Schüler", 3000)])
    assert existing_status == "completed"


def test_expired_teacher_license(load_app, browser_results):
    teacher = person(is_teacher=True, teacher_license_expires=date(2020, 1, 1))
    student = person(is_student=True)
    load = new_load(load_app)
    saved, status, _, _ = save_and_complete(load_app, load, [
        (1, teacher, "Lehrer", 3000), (2, student, "Schüler", 3000)
    ], student_confirm=(2,))
    assert browser_results["licenseMissing"]["dropdown"] == ["Lehrer"]
    assert browser_results["licenseMissing"]["paste"] is False
    assert browser_results["licenseExpired"] == []
    assert len(saved) == 2 and status == "completed"


def test_missing_waiver_and_deleted_person(load_app, browser_results):
    app, _, _ = load_app
    deleted = person(deleted_at=datetime(2026, 1, 1))
    client = app.test_client()
    assert client.get(f"/loads/api/person/{deleted.id}").status_code == 404
    assert all(p["id"] != deleted.id for p in client.get("/loads/api/person/search?q=Test").get_json())
    load = new_load(load_app)
    saved, status, _, _ = save_and_complete(load_app, load, [(1, deleted, "Gast", 3000)])
    assert browser_results["waiverMissing"] is False
    assert browser_results["deleted"] == []
    assert len(saved) == 1 and status == "completed"


def test_person_dropdown_filters_by_selected_status(browser_results):
    """Status -> Person: nur zum Status zulässige Personen anbieten (kein Fallback)."""
    assert browser_results["personStatusFilter"] == {
        "studentGast": False,     # Schüler + Gast = unzulässig
        "studentEk1": True,       # Schüler + Schüler Ek 1 = zulässig
        "studentGk6": True,       # Schüler + Schüler GK 6 = zulässig
        "memberVerein": True,     # Mitglied + Verein = zulässig
        "memberGast": False,      # Mitglied + Gast = unzulässig
        "guestGast": True,        # Gast + Gast = zulässig
        "noStatus": True,         # kein Status -> alle Personen
        "specialStatus": True,    # Sonderstatus -> Personen-Kategorie ausgesetzt
    }



def test_missing_waiver_for_active_person(load_app, browser_results):
    p = person()
    app, _, _ = load_app
    data = app.test_client().get(f"/loads/api/person/{p.id}").get_json()
    assert data["liability_waiver_valid"] is False
    load = new_load(load_app)
    saved, status, _, _ = save_and_complete(load_app, load, [(1, p, "Gast", 3000)])
    assert browser_results["waiverMissing"] is False
    assert len(saved) == 1 and status == "completed"


def test_filler_intermediate_save_and_completion(load_app, browser_results):
    teacher = person(is_teacher=True)
    filler = person()
    load = new_load(load_app, seats=2)
    saved, status, flashes, _ = save_and_complete(load_app, load, [
        (1, teacher, "Lehrer", 3000), (2, filler, "Auffüller Gast", 3000)
    ])
    assert browser_results["fillerIntermediate"] is True
    assert saved == [] and status == "completed"
    assert any("Auffüller" in message for _, message in flashes)
    existing_status, existing_flashes = complete_preexisting(load_app, [
        (1, teacher, "Lehrer", 3000), (2, filler, "Auffüller Gast", 3000)
    ], seats=2)
    assert existing_status == "open"
    assert any("Auffüller" in message for _, message in existing_flashes)


def test_seat_height_exceeds_load(load_app, browser_results):
    p = person()
    load = new_load(load_app)
    saved, status, _, _ = save_and_complete(load_app, load, [(1, p, "Gast", 4000)])
    assert browser_results["seatHeight"] == "3000"
    assert saved[0][3] == 4000 and status == "completed"


def test_unknown_status_is_rejected_in_browser_and_server(load_app, browser_results):
    p = person()
    load = new_load(load_app)
    saved, status, flashes, _ = save_and_complete(load_app, load, [(1, p, "Alter-Status", 3000)])
    assert browser_results["legacyStatus"] == ""
    assert saved == []
    assert any("kein offizieller Sprungstatus" in message for _category, message in flashes)


def test_retired_tandem_status_is_rejected_in_browser_and_server(load_app, browser_results):
    guest = person(is_tandem_guest=True)
    master = person(is_tandemmaster=True)
    load = new_load(load_app)
    saved, status, flashes, _ = save_and_complete(load_app, load, [
        (1, master, "TD-Vereins-Schirm", 3000), (2, guest, "G-TD", 3000)
    ])
    assert browser_results["legacyTd"] == ""
    assert browser_results["ensureRetiredRejected"] is True
    assert browser_results["ensureTdAllowed"] is True
    assert browser_results["initialRetired"] == ""
    assert browser_results["copiedRetired"] is False
    assert saved == []
    assert any("kein offizieller Sprungstatus" in message for _category, message in flashes)


def test_aff_official_codes(load_app, browser_results):
    from decimal import Decimal

    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.services.load_service import _aff_student_level

    assert browser_results["aff"] == [True, False]
    assert browser_results["affAliasesRejected"] is True
    assert _aff_student_level("Schueler-Aff-1") == 1
    assert _aff_student_level("Schueler_AFF_1") == 0
    teacher = person(is_aff_teacher=True)
    student = person(is_aff_student=True)

    # Phase 7: AFF-Kurssprung erfordert eine gültige AFF-Kursrechnung und die
    # abgeschlossene AFF-2-Phase (drei reguläre AFF-2-Sprünge).
    invoice = Invoice(person_id=student.id, stage="final", total_amount=Decimal("1600.00"))
    db.session.add(invoice)
    db.session.flush()
    db.session.add(InvoiceItem(
        invoice_id=invoice.id, amount=Decimal("1600.00"), vat_rate=Decimal("0.00"),
        net_amount=Decimal("1600.00"), vat_amount=Decimal("0.00"),
        description="AFF-Kurs", item_source="manual", quantity=Decimal("1"),
        unit_price_gross=Decimal("1600.00"), manual_position_code="course_aff",
    ))
    from app.models.billing_config import BillingPrice, BillingPricePeriod

    _, field_id, aircraft_id = load_app
    period = BillingPricePeriod(
        name="AFF Reference Matrix",
        valid_from=date(2020, 1, 1),
        valid_to=None,
        orga_fee_eur=Decimal("0.00"),
        orga_fee_mode="period",
        orga_fee_vat_strategy="max_status",
    )
    db.session.add(period)
    db.session.flush()
    for code in ("Aff-Lehrer", "Schueler-Aff-1", "Schueler-Aff-2"):
        db.session.add(BillingPrice(
            period_id=period.id,
            status_code=code,
            height_m=3000,
            price_eur=Decimal("0.00"),
            ku_credit_payout_basis="gross",
        ))

    history = Load(load_number=2, status="open", height_m=3000,
                   airfield_id=field_id, aircraft_id=aircraft_id,
                   pricing_model_id=period.id)
    db.session.add(history)
    db.session.flush()
    for seat in (1, 2, 3):
        db.session.add(LoadEntry(load_id=history.id, person_id=student.id, seat=seat,
                                 status_code="Schueler-Aff-2", height_m=3000))
    db.session.commit()

    load = new_load(load_app)
    load.pricing_model_id = period.id
    db.session.commit()
    saved, status, _, _ = save_and_complete(load_app, load, [
        (1, teacher, "Aff-Lehrer", 3000), (2, student, "Schueler-Aff-1", 3000)
    ])
    assert len(saved) == 2 and status == "completed"
    assert [entry[2] for entry in saved] == ["Aff-Lehrer", "Schueler-Aff-1"]


@pytest.mark.parametrize(
    ("code", "flags"),
    [
        ("AFF-LEHRER", {"is_aff_teacher": True}),
        ("Schueler_AFF_1", {"is_aff_student": True}),
    ],
)
def test_legacy_aff_write_is_rejected(load_app, code, flags):
    p = person(**flags)
    load = new_load(load_app)
    saved, status, flashes, _ = save_and_complete(
        load_app, load, [(1, p, code, 3000)]
    )
    assert saved == []
    assert any("kein offizieller Sprungstatus" in message for _category, message in flashes)


def test_extra_capacity(load_app, browser_results):
    p = person()
    load = new_load(load_app, seats=2)
    saved, status, _, _ = save_and_complete(load_app, load, [(6, p, "Gast", 3000)])
    assert browser_results["capacity"] == 2
    assert browser_results["capacityFallback"] == 4
    assert browser_results["extraSeats"] == 4
    assert saved[0][0] == 6 and status == "completed"


def test_seat_beyond_four_extras_is_ignored(load_app):
    p = person()
    load = new_load(load_app, seats=2)
    saved, status, _, _ = save_and_complete(load_app, load, [(7, p, "Gast", 3000)])
    assert saved == [] and status == "completed"


def test_duplicate_person_is_warning_not_save_block(load_app, browser_results):
    p = person()
    load = new_load(load_app)
    saved, status, _, _ = save_and_complete(load_app, load, [
        (1, p, "Gast", 3000), (2, p, "Gast", 3000)
    ])
    assert any("mehrfach eingetragen" in message for message in browser_results["duplicateWarnings"])
    assert len(saved) == 2 and status == "completed"


def test_payload_warning_does_not_block_save_or_completion(load_app, browser_results):
    p = person()
    load = new_load(load_app, max_payload_kg=50)
    saved, status, _, _ = save_and_complete(load_app, load, [(1, p, "Gast", 3000)])
    assert "Max. Nutzlast überschritten!" in browser_results["payloadWarnings"]
    assert load.payload_sum_kg == 95
    assert len(saved) == 1 and status == "completed"


def test_payload_display_thresholds_and_live_changes(browser_results):
    results = browser_results["payloadDisplay"]
    assert results["normal"] == ["Nutzlast: 800 kg / 1.200 kg", "fw-bold payload-green"]
    assert results["ninety"] == ["Nutzlast: 1.080 kg / 1.200 kg", "fw-bold payload-yellow"]
    assert "Nutzlast nahe am Limit (ab 90%)." in results["ninetyWarnings"]
    assert results["limit"][1] == "fw-bold payload-yellow"
    assert results["overload"] == ["Nutzlast: 1.250 kg / 1.200 kg", "fw-bold payload-red"]
    assert "Max. Nutzlast überschritten!" in results["overloadWarnings"]
    assert results["missingWeight"][1] == "fw-bold payload-neutral"
    assert "Gewicht nicht verfügbar" in results["missingWeight"][0]
    assert results["missingLimit"] == ["Nutzlast: 800 kg / Grenze nicht hinterlegt", "fw-bold payload-neutral"]
    assert results["extraSeat"] == ["Nutzlast: 890 kg / 1.200 kg", "fw-bold payload-green"]
    assert results["removedSeat"] == results["normal"]
    assert results["aircraftChanged"] == ["Nutzlast: 800 kg / 800 kg", "fw-bold payload-yellow"]
    assert results["refreshedWeight"] == ["Nutzlast: 915 kg / 800 kg", "fw-bold payload-red"]
    assert "Gewicht nicht verfügbar" in results["refreshFailure"][0]
    assert results["refreshFailure"][1] == "fw-bold payload-neutral"
    assert results["refreshRecovered"] == results["refreshedWeight"]
    assert results["race"] == results["refreshedWeight"]
    assert results["eightJumpers"] == results["normal"]
    assert results["twelveJumpers"] == results["ninety"]
    assert results["tenJumpers"] == results["overload"]
    assert results["archive"] == ["Archiv-Snapshot", "fw-bold payload-yellow", 0]


def test_paid_seat_is_not_overwritten(load_app):
    from app import db
    from app.models.load_entry import LoadEntry

    old, replacement = person(), person()
    load = new_load(load_app)
    db.session.add(LoadEntry(load_id=load.id, person_id=old.id, seat=1,
                             status_code="Gast", height_m=3000, paid=True))
    db.session.commit()
    client = load_app[0].test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    html = client.get(f"/loads/{load.id}/edit").get_data(as_text=True)
    paid_input = re.search(r'<input\b[^>]*name="seat_1_person_name"[^>]*>', html, re.DOTALL)
    assert paid_input and "disabled" not in paid_input.group()
    saved, status, _, _ = save_and_complete(load_app, load, [(1, replacement, "Gast", 3000)])
    assert saved[0][1] == old.id
    assert status == "completed"


def test_load_editor_uses_one_status_select_for_special_statuses(load_app):
    load = new_load(load_app)
    client = load_app[0].test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True

    html = client.get(f"/loads/{load.id}/edit").get_data(as_text=True)
    status_select = re.search(
        r'<select\b[^>]*id="seat_1_status_code"[^>]*>',
        html,
        re.DOTALL,
    )
    special_id_input = re.search(
        r'<input\b[^>]*name="seat_1_pricing_special_status_id"[^>]*>',
        html,
        re.DOTALL,
    )
    assert status_select and "status-select" in status_select.group()
    assert 'id="seat_1_pricing_special_status_select"' not in html
    assert special_id_input is not None


@pytest.mark.parametrize("special_name", ["Ju-52", "DC-3", "Lehrer"])
def test_saving_special_status_skips_person_status_rules(load_app, special_name):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import PricingSpecialStatus

    app, _, _ = load_app
    student = person(is_student=True)
    load = new_load(load_app)
    special = PricingSpecialStatus(name=special_name)
    db.session.add(special)
    db.session.commit()

    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    response = client.post(
        f"/loads/{load.id}/save",
        data={
            "height_m": "3000",
            "fuel_required": "0",
            "extra_seats_ui": "0",
            "seat_1_person": str(student.id),
            "seat_1_status_code": f"__pricing_special_status__:{special.id}",
            "seat_1_pricing_special_status_id": str(special.id),
            "seat_1_height_m": "3000",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    entry = LoadEntry.query.filter_by(load_id=load.id, seat=1).one()
    assert entry.status_code == special_name
    assert entry.pricing_special_status_id == special.id
    assert entry.pricing_special_status_name_snapshot == special_name


def test_special_statuses_are_preserved_but_excluded_from_rules_and_blocks():
    from app.services.load_rules import (
        LoadValidationState,
        RuleSeat,
        validate_complete_load,
    )
    from app.services.tandem_block_service import build_tandem_blocks

    names = [
        "Ju-52",
        "DC-3",
        "Lehrer",
        "Schüler",
        "Aff-Lehrer",
        "Schueler-Aff-1",
        "G-TD",
        "TD",
        "G-TD-Video",
        "Video",
    ]
    entries = [
        SimpleNamespace(
            id=index,
            seat=index,
            person_id=index,
            status_code=name,
            pricing_special_status_id=index,
        )
        for index, name in enumerate(names, start=1)
    ]
    rule_seats = [
        RuleSeat(
            entry.seat,
            entry.person_id,
            entry.status_code,
            is_special_status=True,
        )
        for entry in entries
    ]

    validation = validate_complete_load(
        rule_seats,
        base_capacity=len(entries),
        legacy=False,
    )
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))

    assert validation.state is LoadValidationState.VALID
    assert [entry.status for entry in validation.entries] == names
    assert all(block["type"] == "single" for block in blocks)


def test_paid_seat_requested_state_is_validated(load_app):
    from app import db
    from app.models.load_entry import LoadEntry

    old, teacher = person(), person(is_teacher=True)
    load = new_load(load_app)
    db.session.add(LoadEntry(load_id=load.id, person_id=old.id, seat=1,
                             status_code="Gast", height_m=3000, paid=True))
    db.session.commit()
    saved, status, flashes, _ = save_and_complete(load_app, load, [(1, teacher, "Lehrer", 3000)])
    assert any("Lehrer erfordert mindestens einen Schüler" in message for _, message in flashes)
    assert saved[0][1] == old.id
    assert status == "completed"


def test_aff_person_rules_browser_matches_server(browser_results):
    from app.services.load_rules import RuleSeat, assign_aff_blocks

    shared = [RuleSeat(1, 1, "Schueler-Aff-1"), RuleSeat(2, 9, "Aff-Lehrer"),
              RuleSeat(3, 2, "Schueler-Aff-1"), RuleSeat(4, 9, "Aff-Lehrer")]
    same2 = [RuleSeat(1, 1, "Schueler-Aff-2"), RuleSeat(2, 9, "Aff-Lehrer"),
             RuleSeat(3, 9, "Aff-Lehrer")]
    server_shared = sorted(tuple(sorted(e.seat for e in b)) for b in assign_aff_blocks(shared))
    server_same2 = sorted(tuple(sorted(e.seat for e in b)) for b in assign_aff_blocks(same2))
    browser_shared = sorted(tuple(sorted(b)) for b in browser_results["affSharedTeacher"])
    browser_same2 = sorted(tuple(sorted(b)) for b in browser_results["aff2SamePerson"])
    # Ein AFF-Lehrer (Person) darf nur einem AFF-Schüler zugeordnet sein.
    assert server_shared == [(1, 2)]
    assert browser_shared == server_shared
    # AFF-2 benötigt zwei unterschiedliche AFF-Lehrer-Personen.
    assert server_same2 == [(1, 2)]
    assert browser_same2 == server_same2
    assert browser_results["viewSharedAffColors"] == {
        "1": ["instruction-seat-1"],
        "2": ["instruction-seat-1"],
        "3": ["instruction-seat-1"],
        "4": [],
    }, (browser_results.get("viewErrors"), browser_results.get("viewScriptState"))
    assert browser_results["viewSpecialStatusColors"] == {
        "1": [],
        "2": [],
        "3": [],
        "4": [],
    }
