# C:\manifest_fallschirm\app\routes\load.py
from __future__ import annotations

from datetime import datetime, date, time as dtime, timedelta
from io import BytesIO
from typing import Optional
from types import SimpleNamespace
import base64
import os
import socket
import qrcode
import csv
from decimal import Decimal
from collections import defaultdict
from urllib.parse import urlencode

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
    jsonify,
    make_response,
    send_file,
    abort,
    current_app,
)

from sqlalchemy import and_, or_
from werkzeug.datastructures import MultiDict

from app import db, now_local
now_berlin = now_local  # Alias für Abwärtskompatibilität
from app.models.load import Load
from app.models.load_entry import LoadEntry
from app.models.aircraft import Aircraft
from app.models.person import Person
from app.models.flugplatz import Flugplatz
from app.models.status_definition import StatusDefinition
from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod, BillingOrgaRule
from app.models.invoice import Invoice
from app.models.invoice_item import InvoiceItem
from app.models.pricing_special_status import PricingSpecialStatus, PricingSpecialStatusPrice
from app.services.billing_service import BillingService, _image_to_data_uri, _invoice_payment_label
from app.services.display_service import generate_qr_png_buffer, build_display_qr_url
from app.services.pdf_service import generate_pdf_from_html
from app.services.payment_data_service import (
    _course_names_by_code,
    _manual_invoice_course_topic,
    compose_invoice_label,
    format_invoice_label,
    invoice_sort_value_from,
)
from app.services.block_color_palette import BLOCK_COLOR_PALETTES
from app.services.jump_balance import (
    AFF_STATUS_CODES,
    AFF_COURSE_CODE,
    _course_statuses,
    classic_status_course_map,
)
from app.services.pricing_service import _active_status_defs_canonical
from app.services.load_rules import (
    CompleteLoadValidationResult,
    LoadValidationState,
    MAX_EXTRA_SEATS_PER_LOAD,
    RuleSeat,
    validate_complete_load,
)
from app.services.load_service import (
    operation_date_from_times,
    operation_datetime_from_times,
    operation_datetime_range_filter,
    loads_query_for_operation_day,
    next_load_number_for_day,
    apply_follow_load_warnings,
    apply_follow_load_warning_single,
    ensure_pricing_model_available_for_load,
    archive_effective_datetime as _archive_effective_datetime,
    _status_text_parts,
    _is_student_specific_status,
    _is_teacher_specific_status,
    _is_aff_teacher_status,
    _aff_student_level,
    _is_aff_student_status,
    _is_cost_status,
    _is_gear_rental_forbidden_status,
    _truthy,
    _parse_date_ymd,
    _dt_range,
    _money,
)
from app.helpers.network_utils import get_wifi_qr_string
from app.helpers.status_code import (
    CANONICAL,
    OFFICIAL_STATUS_CODES,
    normalize_status_code,
    status_display_label,
)
from app.utils import parse_int, parse_bool
from app.constants import VALID_HEIGHTS, STUDENT_STATUSES, TANDEM_GUEST_STATUSES
from app.constants import TRAINING_STATUSES, TRAINING_STATUSES_ORDERED
from app.constants import FULL_COURSE_CODES, DEPOSIT_COURSE_CODES
from app.constants import get_valid_heights, get_valid_heights_desc
from app.constants import (
    INVOICE_PAYMENT_STATE_OPEN,
    INVOICE_PAYMENT_STATE_SEPA_PENDING,
    INVOICE_PAYMENT_STATE_SEPA_EXPORTED,
    INVOICE_PAYMENT_STATE_PAID,
    INVOICE_PAYMENT_STATE_SEPA_RETURNED,
    INVOICE_PAYMENT_STATES,
)

bp_load = Blueprint("load", __name__, url_prefix="/loads")
PRICING_SPECIAL_STATUS_VALUE_PREFIX = "__pricing_special_status__:"


# ============================================================
# Höhen-Auswahl (zentral + Aircraft-Filter)
# ============================================================
def _offered_heights_for_aircraft(aircraft) -> list[int]:
    """
    Liefert die im Load-Dropdown anzubietenden Höhen (absteigend).

    - Aircraft ohne Konfiguration ODER ohne zugewiesene Höhen -> alle gültigen Höhen.
    - Sonst: Schnittmenge aus Aircraft-Auswahl und zentraler Höhenquelle.
    """
    all_desc = get_valid_heights_desc()
    if aircraft is None:
        return all_desc

    configured = getattr(aircraft, "offered_heights_list", []) or []
    if not configured:
        return all_desc

    valid = set(get_valid_heights())
    filtered = [h for h in all_desc if h in configured and h in valid]
    return filtered or all_desc


def _editor_heights_for_load(load) -> list[int]:
    """
    Höhenliste für den Load-Editor (Load-Höhe + Sitz-Höhen), absteigend.

    Es werden IMMER die bereits gespeicherten Höhen des Loads mit aufgenommen,
    damit historische Einträge auch dann korrekt angezeigt/bearbeitet werden
    können, wenn das Aircraft diese Höhe aktuell nicht mehr anbietet.
    """
    base = set(_offered_heights_for_aircraft(getattr(load, "aircraft", None)))
    valid = set(get_valid_heights())

    if getattr(load, "height_m", None):
        base.add(int(load.height_m))
    for entry in (getattr(load, "entries", None) or []):
        entry_height = getattr(entry, "height_m", None)
        if entry_height:
            base.add(int(entry_height))

    result = sorted((h for h in base if h in valid), reverse=True)
    return result or get_valid_heights_desc()


def _aff_repeat_allowed_by_seat(load) -> dict[int, bool]:
    """Initiale Sichtbarkeit der AFF-Wiederholungs-Checkbox je Sitz.

    Regel: gültige AFF-Kursrechnung und mindestens ein gespeicherter regulärer
    AFF-Kurssprung. Eine bereits gespeicherte Wiederholung bleibt als Wert
    erhalten (Checkbox checked), wird aber ohne diese Voraussetzung nicht
    angeboten.
    """
    if load is None:
        return {}
    from app.services.jump_balance import get_aff_quota

    allowed: dict[int, bool] = {}
    quota_by_person: dict[int, object] = {}
    for entry in (getattr(load, "entries", None) or []):
        seat = getattr(entry, "seat", None)
        if seat is None:
            continue
        status = normalize_status_code(getattr(entry, "status_code", "") or "")
        if status not in ("Schueler-Aff-1", "Schueler-Aff-2"):
            allowed[int(seat)] = False
            continue
        person_id = int(getattr(entry, "person_id", 0) or 0)
        if person_id not in quota_by_person:
            quota_by_person[person_id] = get_aff_quota(person_id)
        allowed[int(seat)] = bool(quota_by_person[person_id].repeat_available)
    return allowed



# ============================================================
# Helpers (Admin / Locks)
# ============================================================
def is_admin() -> bool:
    return bool(session.get("is_admin"))


def lock_reason(load: Load) -> Optional[str]:
    """
    Nicht-Admin darf NICHT bearbeiten, wenn:
    - Load completed (durchgeführt)
    - oder billed (abgerechnet)
    - oder paid vorhanden
    Admin darf bearbeiten, außer:
    - paid-Entries sind immer gesperrt (teilweise Sperre).
    """
    if is_admin():
        return None
    if load.has_paid_entries:
        return "Load enthält bezahlte Einträge und kann nicht mehr bearbeitet werden."
    if load.has_billed_entries:
        return "Load wurde bereits abgerechnet. Änderungen sind nur im Admin-Bereich möglich."
    if load.status == "completed":
        return "Load schon durchgeführt. Änderungen sind nur im Admin-Bereich möglich."
    return None


# ------------------------------------------------------------
# ============================================================
# ✅ MINIMALE PREISMATRIX-ABSICHERUNG (Backend)
# Ziel:
# - Ein Load darf nur angelegt werden, wenn es für den Flugplatz am Load-Datum
#   mindestens eine gültige Preismatrix (Preisperiode) gibt, zu der Preise existieren.
# - Damit können keine Loads entstehen, die später "keine Preise finden".
# ============================================================
def ensure_pricematrix_available_for_load(airfield_id: int, on_date: date) -> None:
    """
    Prüft minimal:
      - Existiert mindestens eine BillingPricePeriod, die am on_date gültig ist
      - UND gibt es dafür mindestens einen BillingPrice für den airfield_id
    Wenn nicht: ValueError mit Nutzertext.
    """
    # gültige Perioden am Tag (valid_from <= date <= valid_to bzw. valid_to NULL)
    # und dazu mindestens ein Preis für diesen Flugplatz
    row = (
        db.session.query(BillingPricePeriod.id)
        .join(BillingPrice, BillingPrice.period_id == BillingPricePeriod.id)
        .filter(BillingPricePeriod.valid_from <= on_date)
        .filter(
            (BillingPricePeriod.valid_to.is_(None)) |
            (BillingPricePeriod.valid_to >= on_date)
        )
        .order_by(BillingPricePeriod.valid_from.desc())  # "neueste" gültige zuerst
        .limit(1)
        .first()
    )

    if not row:
        raise ValueError(
            "Für diesen Flugplatz gibt es am gewählten Datum keine gültige Preismatrix mit Preisen. "
            "Bitte unter „Preismatrix“ eine gültige Preismatrix auswählen oder eine neue aus Vorlage kopieren."
        )


# ============================================================
# ✅ PREISMODELL (Matrix) – AKTIVES MODELL & LOAD-BINDUNG
# Ziel:
# - Das Preismodell wird ausschließlich über /pricing/ gewählt.
# - Neue Loads übernehmen das aktuell aktive Preismodell.
# - Die Load-UI zeigt das Preismodell nur an (read-only).
# ============================================================

def get_active_pricing_model_id() -> Optional[int]:
    """
    Liefert das aktuell aktive Preismodell (BillingPricePeriod.id),
    das über /pricing/ gesetzt wurde.

    Quelle:
    - Session-Wert "active_pricing_model_id"
    """
    mid = session.get("active_pricing_model_id")
    try:
        return int(mid) if mid is not None else None
    except Exception:
        return None



def _parse_archive_period_args(args) -> dict:
    period = (args.get("period") or "all").strip().lower()
    if period not in {"all", "today", "week", "month", "year", "range"}:
        period = "all"

    from_str = (args.get("from") or "").strip()
    to_str = (args.get("to") or "").strip()

    today = date.today()
    start_date: Optional[date] = None
    end_date_exclusive: Optional[date] = None

    if period == "today":
        start_date = today
        end_date_exclusive = today + timedelta(days=1)
    elif period == "week":
        start_date = today - timedelta(days=today.weekday())
        end_date_exclusive = start_date + timedelta(days=7)
    elif period == "month":
        start_date = today.replace(day=1)
        if start_date.month == 12:
            end_date_exclusive = start_date.replace(year=start_date.year + 1, month=1)
        else:
            end_date_exclusive = start_date.replace(month=start_date.month + 1)
    elif period == "year":
        start_date = today.replace(month=1, day=1)
        end_date_exclusive = start_date.replace(year=start_date.year + 1)
    elif period == "range":
        try:
            if from_str:
                start_date = datetime.strptime(from_str, "%Y-%m-%d").date()
            if to_str:
                end_date_exclusive = datetime.strptime(to_str, "%Y-%m-%d").date() + timedelta(days=1)
            if start_date and end_date_exclusive and end_date_exclusive <= start_date:
                start_date = None
                end_date_exclusive = None
                period = "all"
        except Exception:
            start_date = None
            end_date_exclusive = None
            period = "all"

    start_dt = datetime.combine(start_date, dtime.min) if start_date else None
    end_dt = datetime.combine(end_date_exclusive, dtime.min) if end_date_exclusive else None

    period_labels = {
        "all": "Alle",
        "today": "Heute",
        "week": f"Woche (KW {today.isocalendar()[1]:02d})",
        "month": "Monat",
        "year": f"Jahr {today.year}",
        "range": "Zeitraum",
    }

    if period == "range" and (from_str or to_str):
        period_label = f"Zeitraum {from_str or '...'} bis {to_str or '...'}"
    else:
        period_label = period_labels.get(period, "Alle")

    return {
        "period": period,
        "from": from_str,
        "to": to_str,
        "start_dt": start_dt,
        "end_dt": end_dt,
        "label": period_label,
    }


def _apply_archive_period_filter(q, archive_period: dict):
    start_dt = archive_period.get("start_dt")
    end_dt = archive_period.get("end_dt")
    if start_dt is None and end_dt is None:
        return q

    return q.filter(operation_datetime_range_filter(start_dt, end_dt))


def _build_archive_load_query(args):
    archive_period = _parse_archive_period_args(args)
    q = (
        Load.query
        .filter(Load.status == "completed")
        .options(
            joinedload(Load.airfield),
            joinedload(Load.aircraft),
            selectinload(Load.entries).selectinload(LoadEntry.person),
        )
    )
    q = _apply_archive_period_filter(q, archive_period)
    q = q.order_by(Load.actual_time.desc().nullslast(), Load.created_at.desc())
    return q, archive_period


_TANDEM_EXPORT_COLORS = {
    index: (color["export_background"], color["export_border"])
    for index, color in enumerate(BLOCK_COLOR_PALETTES["tandem"]["blocks"], start=1)
}
_INSTRUCTION_EXPORT_COLORS = {
    index: (color["export_background"], color["export_border"])
    for index, color in enumerate(BLOCK_COLOR_PALETTES["instruction"]["blocks"], start=1)
}


def _archive_entry_css_class(load: Load, entry: LoadEntry) -> str:
    entry_id = getattr(entry, "id", None)
    if entry_id is None:
        return ""

    blocks = list(getattr(load, "blocks", None) or [])
    for b in blocks:
        if b.get("type") != "block":
            continue
        if entry_id in (b.get("entry_ids") or []):
            return (b.get("css_class") or "").strip()

    if getattr(entry, "pricing_special_status_id", None) is not None:
        return ""

    status = (getattr(entry, "status_code", "") or "").strip()
    if status in {
        "Schüler",
        "Schüler Ek 1",
        "Schüler Ek 2",
        "Schüler Ergänz 4",
        "Schüler GK 6",
        "SCHUELER-AFF-1",
        "SCHUELER-AFF-2",
        "Schueler-Aff-1",
        "Schueler-Aff-2",
    }:
        return "instruction-seat instruction-seat-1"

    return ""


def _archive_colors_from_css_class(css_class: str) -> tuple[Optional[str], Optional[str]]:
    css = (css_class or "").strip()
    if not css:
        return (None, None)

    classes = set(css.split())
    tandem_idx = next(
        (
            int(c.replace("tandem-seat-", ""))
            for c in classes
            if c.startswith("tandem-seat-") and c.replace("tandem-seat-", "").isdigit()
        ),
        None,
    )
    instruction_idx = next(
        (
            int(c.replace("instruction-seat-", ""))
            for c in classes
            if c.startswith("instruction-seat-") and c.replace("instruction-seat-", "").isdigit()
        ),
        None,
    )

    if "tandem-seat" in classes:
        idx = tandem_idx or 1
        return _TANDEM_EXPORT_COLORS.get(idx, _TANDEM_EXPORT_COLORS[1])

    if "instruction-seat" in classes:
        idx = instruction_idx or 1
        return _INSTRUCTION_EXPORT_COLORS.get(idx, _INSTRUCTION_EXPORT_COLORS[1])

    return (None, None)


def _attach_archive_export_status_style(load: Load, entry: LoadEntry) -> None:
    css_class = _archive_entry_css_class(load, entry)
    bg, border = _archive_colors_from_css_class(css_class)
    setattr(entry, "archive_status_css_class", css_class)
    setattr(entry, "archive_status_bg", bg)
    setattr(entry, "archive_status_border", border)


def _build_archive_entry_rows(loads: list[Load]) -> list[dict]:
    rows: list[dict] = []
    for l in loads:
        eff_dt = _archive_effective_datetime(l)
        sorted_entries = sorted(
            list(getattr(l, "entries", None) or []),
            key=lambda e: ((getattr(e, "seat", None) is None), getattr(e, "seat", 0), getattr(e, "id", 0)),
        )
        for e in sorted_entries:
            person = getattr(e, "person", None)
            css_class = _archive_entry_css_class(l, e)
            status_bg, status_border = _archive_colors_from_css_class(css_class)
            rows.append({
                "load_id": getattr(l, "id", None),
                "load_number": getattr(l, "load_number", ""),
                "load_date": eff_dt.strftime("%d.%m.%Y") if eff_dt else "",
                "load_time": eff_dt.strftime("%H:%M") if eff_dt else "",
                "airfield": getattr(getattr(l, "airfield", None), "name", ""),
                "aircraft": f"{getattr(getattr(l, 'aircraft', None), 'type', '')} {getattr(getattr(l, 'aircraft', None), 'registration', '')}".strip(),
                "entry_id": getattr(e, "id", None),
                "seat": getattr(e, "seat", None),
                "person": getattr(person, "full_name", ""),
                "person_id": getattr(e, "person_id", None),
                "status": (getattr(e, "status_code", "") or "").strip(),
                "height_m": getattr(e, "height_m", None),
                "gear_rental": bool(getattr(e, "gear_rental", False)),
                "billed": bool(getattr(e, "billed", False)),
                "paid": bool(getattr(e, "paid", False)),
                "status_css_class": css_class,
                "status_bg": status_bg,
                "status_border": status_border,
            })
    return rows


# ============================================================
# BLOCK 1 — LOAD-LISTE MIT FILTERN + ARCHIV
# ============================================================
@bp_load.route("/")
def list_loads():
    # ✅ Wenn explizit gewünscht (Archiv / Filter / Admin-Navigation):
    if request.args:
        # normale Listenansicht
        q = Load.query
        show = request.args.get("show", "active")
        archive_period = _parse_archive_period_args(request.args)
        if show == "archive":
            q = q.filter(Load.status == "completed")
            q = _apply_archive_period_filter(q, archive_period)
        else:
            q = q.filter(Load.status != "completed")
        loads = q.order_by(Load.created_at.desc()).all()
        apply_follow_load_warnings(loads)

        # ✅ NUR aktive (nicht archivierte) Flugplätze für Dropdown/Filter anzeigen
        airfields = (
            Flugplatz.query
            .filter(Flugplatz.deleted_at.is_(None))
            .filter(Flugplatz.active.is_(True))
            .order_by(Flugplatz.name.asc())
            .all()
        )
        aircrafts = Aircraft.query.order_by(Aircraft.type.asc()).all()
        return render_template(
            "load/list.html",
            loads=loads,
            airfields=airfields,
            aircrafts=aircrafts,
            show=show,
            archive_period=archive_period["period"],
            archive_from=archive_period["from"],
            archive_to=archive_period["to"],
        )

    # ✅ Default-Einstieg: Split-View / active
    return redirect(url_for("load.split_view", show="active"))


# ============================================================
# BLOCK 1a split — View (ROBUST, mit korrekten Defaults)
# ============================================================
@bp_load.route("/split")
def split_view():
    show = request.args.get("show", "active")
    archive_period = _parse_archive_period_args(request.args)

    # -------------------------------
    # Rechter Editor (optional)
    # ✅ MINIMAL-FIX: edit_id früh lesen, damit wir new=1 entfernen können,
    # wenn edit gesetzt ist (sonst bleibt man im new-Formular hängen).
    # -------------------------------
    edit_id = request.args.get("edit")
    if edit_id and request.args.get("new") == "1":
        target = url_for("load.split_view", edit=edit_id, show=show, period=archive_period["period"])
        bounds = [(key, request.args[key]) for key in ("from", "to") if request.args.get(key)]
        return redirect(f"{target}&{urlencode(bounds)}" if bounds else target)

    # -------------------------------
    # Linke Liste (gefiltert)
    # -------------------------------
    q = Load.query
    if show == "archive":
        q = q.filter(Load.status == "completed")
        q = _apply_archive_period_filter(q, archive_period)
    else:
        q = q.filter(Load.status != "completed")
    loads = q.order_by(Load.created_at.desc()).all()
    apply_follow_load_warnings(loads)

    # -------------------------------
    # Rechter Editor (optional)
    # -------------------------------
    edit_id_int = request.args.get("edit", type=int)
    load = db.session.get(Load, edit_id_int) if edit_id_int else None

    # -------------------------------
    # ✅ Aktive Flugplätze
    # -------------------------------
    airfields = (
        Flugplatz.query
        .filter(Flugplatz.deleted_at.is_(None))
        .filter(Flugplatz.active.is_(True))
        .order_by(Flugplatz.name.asc())
        .all()
    )

    # -------------------------------
    # ✅ Aktive Flugzeuge
    # -------------------------------
    aircrafts = (
        Aircraft.query
        .filter(Aircraft.active.is_(True))
        .order_by(Aircraft.type.asc(), Aircraft.registration.asc())
        .all()
    )

    # -------------------------------
    # ✅ Default‑Flugplatz bestimmen
    # Reihenfolge:
    # 1) Session
    # 2) Heimatflugplatz
    # 3) erster aktiver
    # -------------------------------
    session_airfield_id = session.get("current_airfield_id")
    home_airfield = next(
        (af for af in airfields if getattr(af, "is_home_airfield", False)),
        None
    )

    if session_airfield_id and any(af.id == session_airfield_id for af in airfields):
        default_airfield_id = session_airfield_id
    elif home_airfield:
        default_airfield_id = home_airfield.id
    else:
        default_airfield_id = airfields[0].id if airfields else None

    # -------------------------------
    # ✅ Default‑Flugzeug bestimmen
    # (erstes aktives)
    # -------------------------------
    default_aircraft_id = aircrafts[0].id if aircrafts else None
    default_aircraft = next(
        (ac for ac in aircrafts if ac.id == default_aircraft_id),
        None,
    )
    default_aircraft_height = int(
        getattr(default_aircraft, "default_height", 3000) or 3000
    )
    if default_aircraft_height not in VALID_HEIGHTS:
        default_aircraft_height = 3000

    # Höhenliste für Dropdowns:
    # - bestehender Load: Aircraft-Filter + bereits gespeicherte Höhen (History-Schutz)
    # - Neu-Anlage: nur die vom (Default-)Aircraft angebotenen Höhen
    if load is not None:
        heights = _editor_heights_for_load(load)
        aircraft_heights = _offered_heights_for_aircraft(load.aircraft)
    else:
        heights = _offered_heights_for_aircraft(default_aircraft)
        aircraft_heights = list(heights)
        if heights and default_aircraft_height not in heights:
            default_aircraft_height = heights[0]

    return render_template(
        "load/split.html",
        loads=loads,
        load=load,
        airfields=airfields,
        aircrafts=aircrafts,
        default_airfield_id=default_airfield_id,
        default_aircraft_id=default_aircraft_id,
        default_aircraft_height=default_aircraft_height,
        heights=heights,
        aircraft_heights=aircraft_heights,
        show=show,
        archive_period=archive_period["period"],
        archive_from=archive_period["from"],
        archive_to=archive_period["to"],
        edit=edit_id,  # ✅ wichtig für Editor
        is_split_view=True,
        aff_repeat_allowed=_aff_repeat_allowed_by_seat(load),
    )


@bp_load.route("/archive/export.csv", endpoint="archive_export_csv")
def archive_export_csv():
    q, archive_period = _build_archive_load_query(request.args)
    loads = q.all()
    rows = _build_archive_entry_rows(loads)

    from io import StringIO

    text_buffer = StringIO()
    text_buffer.write("\ufeff")

    columns = [
        "load_id", "load_number", "load_date", "load_time",
        "airfield", "aircraft",
        "entry_id", "seat", "person_id", "person", "status", "height_m",
        "gear_rental", "billed", "paid",
    ]

    writer = csv.DictWriter(
        text_buffer,
        fieldnames=columns,
        delimiter=";",
        lineterminator="\n",
        extrasaction="ignore",
    )

    writer.writerow({
        "load_id": "Load-ID",
        "load_number": "Load",
        "load_date": "Datum",
        "load_time": "Zeit",
        "airfield": "Flugplatz",
        "aircraft": "Flugzeug",
        "entry_id": "Entry-ID",
        "seat": "Sitz",
        "person_id": "Person-ID",
        "person": "Person",
        "status": "Status",
        "height_m": "Sprunghöhe (m)",
        "gear_rental": "Schirmmiete",
        "billed": "Abgerechnet",
        "paid": "Bezahlt",
    })

    for row in rows:
        out = dict(row)
        out["gear_rental"] = "Ja" if row.get("gear_rental") else "Nein"
        out["billed"] = "Ja" if row.get("billed") else "Nein"
        out["paid"] = "Ja" if row.get("paid") else "Nein"
        writer.writerow(out)

    output = BytesIO(text_buffer.getvalue().encode("utf-8"))
    output.seek(0)
    filename = f"loads_archiv_status_{archive_period['period']}.csv"
    return send_file(
        output,
        mimetype="text/csv; charset=utf-8",
        as_attachment=True,
        download_name=filename,
    )


@bp_load.route("/archive/export.xlsx", endpoint="archive_export_xlsx")
def archive_export_xlsx():
    q, archive_period = _build_archive_load_query(request.args)
    loads = q.all()
    rows = _build_archive_entry_rows(loads)

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
        from openpyxl.utils import get_column_letter
    except Exception:
        return redirect(url_for("load.archive_export_csv", **request.args))

    wb = Workbook()
    ws = wb.active
    ws.title = "Loads Archiv"

    columns = [
        "load_id", "load_number", "load_date", "load_time",
        "airfield", "aircraft",
        "entry_id", "seat", "person_id", "person", "status", "height_m",
        "gear_rental", "billed", "paid",
    ]
    headers = {
        "load_id": "Load-ID",
        "load_number": "Load",
        "load_date": "Datum",
        "load_time": "Zeit",
        "airfield": "Flugplatz",
        "aircraft": "Flugzeug",
        "entry_id": "Entry-ID",
        "seat": "Sitz",
        "person_id": "Person-ID",
        "person": "Person",
        "status": "Status",
        "height_m": "Sprunghöhe (m)",
        "gear_rental": "Schirmmiete",
        "billed": "Abgerechnet",
        "paid": "Bezahlt",
    }

    ws.append([headers.get(c, c) for c in columns])
    header_fill = PatternFill("solid", fgColor="D9E1F2")
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for row in rows:
        ws.append([
            row.get("load_id"),
            row.get("load_number"),
            row.get("load_date"),
            row.get("load_time"),
            row.get("airfield"),
            row.get("aircraft"),
            row.get("entry_id"),
            row.get("seat"),
            row.get("person_id"),
            row.get("person"),
            row.get("status"),
            row.get("height_m"),
            "Ja" if row.get("gear_rental") else "Nein",
            "Ja" if row.get("billed") else "Nein",
            "Ja" if row.get("paid") else "Nein",
        ])

        current_row = ws.max_row
        status_bg = row.get("status_bg")
        status_border = row.get("status_border")
        if status_bg:
            ws.cell(row=current_row, column=11).fill = PatternFill(
                "solid",
                fgColor=status_bg.replace("#", "").upper(),
            )
        if status_border:
            left_border = Border(
                left=Side(style="thick", color=status_border.replace("#", "").upper())
            )
            ws.cell(row=current_row, column=10).border = left_border
            ws.cell(row=current_row, column=11).border = left_border

    col_widths = {
        "A": 9, "B": 8, "C": 12, "D": 8,
        "E": 22, "F": 22,
        "G": 9, "H": 7, "I": 9, "J": 28, "K": 16, "L": 14,
        "M": 12, "N": 12, "O": 10,
    }
    for col, width in col_widths.items():
        ws.column_dimensions[col].width = width

    for row_cells in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for idx, cell in enumerate(row_cells, start=1):
            if idx in {1, 2, 7, 8, 9, 12}:
                cell.alignment = Alignment(horizontal="right")

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    filename = f"loads_archiv_status_{archive_period['period']}.xlsx"
    return send_file(
        bio,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )


@bp_load.route("/archive/export.pdf", endpoint="archive_export_pdf")
def archive_export_pdf():
    q, archive_period = _build_archive_load_query(request.args)
    loads = q.all()

    for l in loads:
        entries = sorted(
            list(getattr(l, "entries", None) or []),
            key=lambda e: ((getattr(e, "seat", None) is None), getattr(e, "seat", 0), getattr(e, "id", 0)),
        )
        for e in entries:
            _attach_archive_export_status_style(l, e)
        setattr(l, "entries_sorted", entries)

    total_entries = sum(len(getattr(l, "entries", None) or []) for l in loads)
    generated_at = now_berlin().replace(tzinfo=None)

    html = render_template(
        "load/archive_export_pdf.html",
        loads=loads,
        archive_period_label=archive_period["label"],
        archive_from=archive_period["from"],
        archive_to=archive_period["to"],
        total_loads=len(loads),
        total_entries=total_entries,
        generated_at=generated_at,
        archive_effective_datetime=_archive_effective_datetime,
    )

    pdf_bytes, pdf_error = generate_pdf_from_html(html)
    if pdf_error:
        flash(pdf_error, "danger")
        return redirect(request.referrer or url_for("load.list_loads", show="archive"))

    filename = f"loads_archiv_status_{generated_at.strftime('%Y_%m_%d_%H_%M')}.pdf"
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        download_name=filename,
        as_attachment=False,
    )


# ============================================================
# QR PNG (OFFLINE)
# ============================================================
@bp_load.route("/qr.png")
def qr_png():
    """
    Offline-QR-Code für Display / Mobile
    Nutzt display_service.generate_qr_png_buffer() für PNG-Generierung.
    """
    data = request.args.get("data", "", type=str).strip()
    if not data:
        abort(400)

    size = request.args.get("size", 150, type=int)
    
    buf = generate_qr_png_buffer(data, size)
    resp = make_response(send_file(buf, mimetype="image/png"))
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


# ============================================================
# DISPLAY-HELPER: Startzeit eines Loads ermitteln
# ============================================================
def _load_start_dt(load: Load) -> Optional[datetime]:
    """
    Bestimmt die Startzeit eines Loads.
    Primär: actual_time; Fallback: scheduled_time (Legacy).
    Wandelt time → datetime via created_at.
    """
    t = getattr(load, "actual_time", None)
    if t is None:
        t = getattr(load, "scheduled_time", None)
    if t is None:
        return None
    if isinstance(t, datetime):
        return t
    if isinstance(t, dtime):
        created = getattr(load, "created_at", None)
        if created is None:
            return None
        return datetime.combine(created.date(), t)
    return None


# ============================================================
# DISPLAY VIEW (READ-ONLY)
# ============================================================
@bp_load.route("/display")
def display_view():
    loads = (
        Load.query
        .filter(Load.status != "completed")
        .order_by(Load.created_at.desc())
        .all()
    )
    apply_follow_load_warnings(loads)
    now = now_local().replace(tzinfo=None)

    timed: list[tuple[datetime, Load]] = []
    unknown: list[Load] = []

    for l in loads:
        sd = _load_start_dt(l)
        if sd is None:
            unknown.append(l)
        else:
            timed.append((sd, l))

    # ============================================================
    # QR-URL (LOCK): kommt NUR aus veröffentlichter URL
    # ============================================================
    qr_available, qr_url = build_display_qr_url()
    wifi_qr_available, wifi_qr_data = get_wifi_qr_string()

    if not timed:
        return render_template(
            "load/display.html",
            loads=unknown,
            qr_url=qr_url,
            qr_available=qr_available,
            wifi_qr_available=wifi_qr_available,
            wifi_qr_data=wifi_qr_data,
        )

    past = [(sd, l) for (sd, l) in timed if sd <= now]
    future = [(sd, l) for (sd, l) in timed if sd > now]

    # -----------------------------
    # AKTUELL: nur wenn Startzeit <= 35 Minuten zurückliegt
    # -----------------------------
    current_pair = max(past, key=lambda x: x[0]) if past else None
    current_sd, current_load = current_pair if current_pair else (None, None)

    if current_sd is not None and (now - current_sd) > timedelta(minutes=35):
        current_sd, current_load = (None, None)

    # NÄCHSTER LOAD: nächster Start in der Zukunft
    next_pair = min(future, key=lambda x: x[0]) if future else None
    next_sd, next_load = next_pair if next_pair else (None, None)

    # Reihenfolge wie bisher: unknown, future(desc), current, past(desc)
    future_sorted_desc = sorted(future, key=lambda x: x[0], reverse=True)
    past_rest = [(sd, l) for (sd, l) in past if (current_load is None or l is not current_load)]
    past_sorted_desc = sorted(past_rest, key=lambda x: x[0], reverse=True)

    ordered: list[Load] = []
    ordered.extend(unknown)
    ordered.extend([l for _, l in future_sorted_desc])
    if current_load is not None:
        ordered.append(current_load)
    ordered.extend([l for _, l in past_sorted_desc])

    return render_template(
        "load/display.html",
        loads=ordered,
        current_load_id=current_load.id if current_load else None,
        next_load_id=next_load.id if next_load else None,
        next_start_iso=next_sd.isoformat() if next_sd else None,
        server_now_iso=now.isoformat(),
        qr_url=qr_url,
        qr_available=qr_available,
        wifi_qr_available=wifi_qr_available,
        wifi_qr_data=wifi_qr_data,
    )
            
# ============================================================
# DISPLAY-QUER VIEW (READ-ONLY)
# ============================================================
@bp_load.route("/display-quer")
def display_quer_view():
    loads = (
        Load.query
        .filter(Load.status != "completed")
        .order_by(Load.created_at.desc())
        .all()
    )
    apply_follow_load_warnings(loads)
    now = now_local().replace(tzinfo=None)

    timed: list[tuple[datetime, Load]] = []
    unknown: list[Load] = []

    for l in loads:
        sd = _load_start_dt(l)
        if sd is None:
            unknown.append(l)
        else:
            timed.append((sd, l))

    qr_available, qr_url = build_display_qr_url()
    wifi_qr_available, wifi_qr_data = get_wifi_qr_string()

    # Wenn keine gültigen Startzeiten vorhanden sind, zeigen wir unknown (stabil)
    if not timed:
        return render_template(
            "load/display-quer.html",
            loads=unknown,
            qr_url=qr_url,
            qr_available=qr_available,
            wifi_qr_available=wifi_qr_available,
            wifi_qr_data=wifi_qr_data,
        )

    # Marker (aktueller / nächster) – wie in display_view
    past = [(sd, l) for (sd, l) in timed if sd <= now]
    future = [(sd, l) for (sd, l) in timed if sd > now]

    current_pair = max(past, key=lambda x: x[0]) if past else None
    current_sd, current_load = current_pair if current_pair else (None, None)

    if current_sd is not None and (now - current_sd) > timedelta(minutes=35):
        current_sd, current_load = (None, None)

    next_pair = min(future, key=lambda x: x[0]) if future else None
    next_sd, next_load = next_pair if next_pair else (None, None)

    # ✅ DISPLAY-QUER SORTIERUNG:
    # Ältester (Vergangenheit/aktuell) links, Zukunft weiter rechts -> Startzeit AUFSTEIGEND
    timed_sorted_asc = sorted(timed, key=lambda x: x[0])  # ASC
    ordered: list[Load] = [l for _, l in timed_sorted_asc]

    # Loads ohne Startzeit ganz links davor (falls vorhanden)
    ordered = unknown + ordered

    return render_template(
        "load/display-quer.html",
        loads=ordered,
        current_load_id=current_load.id if current_load else None,
        next_load_id=next_load.id if next_load else None,
        next_start_iso=next_sd.isoformat() if next_sd else None,
        server_now_iso=now.isoformat(),
        qr_url=qr_url,
        qr_available=qr_available,
        wifi_qr_available=wifi_qr_available,
        wifi_qr_data=wifi_qr_data,
    )


    # ============================================================
    # QR-URL (LOCK): kommt NUR aus veröffentlichter URL
    # ============================================================
    qr_available, qr_url = build_display_qr_url()

    if not timed:
        return render_template(
            "load/display.html",
            loads=unknown,
            qr_url=qr_url,
            qr_available=qr_available,
        )

    past = [(sd, l) for (sd, l) in timed if sd <= now]
    future = [(sd, l) for (sd, l) in timed if sd > now]

    # -----------------------------
    # AKTUELL: nur wenn Startzeit <= 35 Minuten zurückliegt
    # -----------------------------
    current_pair = max(past, key=lambda x: x[0]) if past else None
    current_sd, current_load = current_pair if current_pair else (None, None)

    if current_sd is not None:
        if (now - current_sd) > timedelta(minutes=35):
            # zu alt -> kein aktueller Load mehr
            current_sd, current_load = (None, None)

    # NÄCHSTER LOAD: nächster Start in der Zukunft
    next_pair = min(future, key=lambda x: x[0]) if future else None
    next_sd, next_load = next_pair if next_pair else (None, None)

    future_sorted_desc = sorted(future, key=lambda x: x[0], reverse=True)
    past_rest = [
        (sd, l)
        for (sd, l) in past
        if current_load is None or l is not current_load
    ]
    past_sorted_desc = sorted(past_rest, key=lambda x: x[0], reverse=True)

    ordered: list[Load] = []
    ordered.extend(unknown)
    ordered.extend([l for _, l in future_sorted_desc])
    if current_load is not None:
        ordered.append(current_load)
    ordered.extend([l for _, l in past_sorted_desc])

    return render_template(
        "load/display.html",
        loads=ordered,
        current_load_id=current_load.id if current_load else None,
        next_load_id=next_load.id if next_load else None,
        next_start_iso=next_sd.isoformat() if next_sd else None,
        server_now_iso=now.isoformat(),
        qr_url=qr_url,
        qr_available=qr_available,
    )


# ============================================================
# BLOCK 2 — API: PERSONENSUCHE (Autocomplete)
# ============================================================
@bp_load.route("/api/person/search")
def api_person_search():
    q = request.args.get("q", "").strip()
    requested_status = normalize_status_code(request.args.get("status_code"))
    height_m = request.args.get("height_m", type=int)
    pricing_model_id = request.args.get("pricing_model_id", type=int)
    base_query = Person.query.filter(Person.deleted_at.is_(None))

    if q:
        base_query = base_query.filter(or_(
            Person.first_name.ilike(f"%{q}%"),
            Person.last_name.ilike(f"%{q}%"),
            Person.phone.ilike(f"%{q}%"),
            Person.email.ilike(f"%{q}%"),
        ))

    classic_statuses = {
        normalize_status_code(status) for status in TRAINING_STATUSES_ORDERED
    }
    filter_classic_course = requested_status in classic_statuses
    if not filter_classic_course:
        # Normaler Schüler, AFF, Lehrer und die bisherige Suche ohne Status
        # behalten ausdrücklich ihr bisheriges Verhalten.
        persons = (
            base_query
            .order_by(Person.last_name.asc(), Person.first_name.asc())
            .limit(200)
            .all()
        )
    else:
        from app.services.jump_balance import (
            classic_status_course_map,
            classic_status_is_available,
            get_course_quotas,
        )

        status_course_map = classic_status_course_map()
        course_code = status_course_map.get(requested_status)
        filtered_persons = []
        if course_code is not None:
            period_id = pricing_model_id
            if height_m is not None and period_id is None:
                period_id = session.get("active_pricing_model_id")

            # Die Höhenfreigabe ist für alle Personen identisch und wird daher
            # nur einmal pro Anfrage ausgewertet. Erst danach wird begrenzt.
            height_allowed = True
            if height_m is not None:
                # Ohne auflösbare Preisperiode keine ungeprüfte Höhenfreigabe.
                height_allowed = period_id is not None and _matrix_status_height_allowed(
                    period_id, requested_status, height_m
                ) is True

            # Erst Kursberechtigung und Höhe prüfen, danach begrenzen. Die
            # bisherigen Rollen-/Enthaftungsfilter bleiben im Editor aktiv.
            for person in base_query.order_by(
                Person.last_name.asc(), Person.first_name.asc()
            ).all():
                quotas = get_course_quotas(person.id)
                if not classic_status_is_available(
                    quotas, requested_status, status_course_map
                ):
                    continue
                if not height_allowed:
                    continue
                filtered_persons.append(person)
        persons = filtered_persons[:200]

    # ✅ NEU: teacher_license_* und liability_waiver_year für Editor/Filter
    return jsonify([
        {
            "id": p.id,
            "name": p.full_name,
            "email": p.email,
            "street_and_number": p.street_and_number,
            "zip_code": p.zip_code,
            "city": p.city,
            "is_member": p.is_member,
            "is_partner_verein": getattr(p, "is_partner_verein", False),
            "is_tandem_guest": p.is_tandem_guest,
            "is_tandemmaster": getattr(p, "is_tandemmaster", False),
            "is_student": getattr(p, "is_student", False),
            "is_video": getattr(p, "is_video", False),
            "is_aff_student": getattr(p, "is_aff_student", False),
            "is_teacher": p.is_teacher,
            "is_aff_teacher": getattr(p, "is_aff_teacher", False),
            "weight_kg": p.weight_kg,

            "liability_waiver_valid": getattr(p, "liability_waiver_valid", False),
            "liability_waiver_year": getattr(p, "liability_waiver_year", None),

            "teacher_license_valid": getattr(p, "teacher_license_valid", False),
            "teacher_license_status": getattr(p, "teacher_license_status", "none"),
            "teacher_license_expires": (
                p.teacher_license_expires.isoformat()
                if getattr(p, "teacher_license_expires", None)
                else None
            ),

            "deleted_at": p.deleted_at.isoformat() if getattr(p, "deleted_at", None) else None,
        }
        for p in persons
    ])


@bp_load.route("/api/<int:id>/rule-validation", methods=["POST"])
def api_load_rule_validation(id: int):
    load = Load.query.get_or_404(id)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        abort(400, description="A JSON object with an entries list is required.")

    rule_seats = []
    for item in payload["entries"]:
        if not isinstance(item, dict) or not isinstance(item.get("status"), str):
            abort(400, description="Each entry requires a status, seat, and person_id.")
        try:
            seat = int(item["seat"])
            person_id = int(item["person_id"])
        except (KeyError, TypeError, ValueError):
            abort(400, description="Each entry requires a valid seat and person_id.")
        if seat < 1 or person_id < 1:
            abort(400, description="Seat and person_id values must be positive.")
        special_status_id = item.get("pricing_special_status_id")
        special_status = None
        if special_status_id is not None:
            try:
                special_status = PricingSpecialStatus.query.get(int(special_status_id))
            except (TypeError, ValueError):
                abort(400, description="Invalid pricing_special_status_id.")
            if special_status is None or special_status.name != item["status"]:
                abort(400, description="Status does not match pricing_special_status_id.")
        rule_seats.append(
            RuleSeat(
                seat,
                person_id,
                item["status"],
                is_special_status=special_status is not None,
            )
        )

    legacy = payload.get("legacy") is True
    validation_result = validate_complete_load(
        rule_seats,
        int(load.aircraft.seats or 0),
        legacy=legacy,
    )
    if legacy and validation_result.state is LoadValidationState.INVALID:
        validation_result = validate_complete_load(
            rule_seats,
            int(load.aircraft.seats or 0),
            legacy=False,
        )
    return jsonify({
        "state": validation_result.state.value,
        "violations": _serialize_load_rule_violations(validation_result),
    })


# ============================================================
# BLOCK 2b — API: PERSON BY ID
# ============================================================
@bp_load.route("/api/person/weights")
def api_person_weights():
    raw_ids = request.args.getlist("id")
    if len(raw_ids) > 500 or any(
        not value.isdecimal() or len(value) > 19 or not 0 < int(value) <= 9223372036854775807
        for value in raw_ids
    ):
        return jsonify({"error": "Ungültige Personen-IDs."}), 400
    ids = {int(value) for value in raw_ids}
    persons = Person.query.filter(Person.id.in_(ids), Person.deleted_at.is_(None)).all() if ids else []
    response = jsonify([{"id": person.id, "weight_kg": person.weight_kg} for person in persons])
    response.headers["Cache-Control"] = "no-store"
    return response


@bp_load.route("/api/person/<int:person_id>")
def api_person_by_id(person_id: int):
    p = Person.query.get_or_404(person_id)
    if getattr(p, "deleted_at", None):
        return jsonify({"error": "Person deleted"}), 404

    # ✅ NEU: teacher_license_* und liability_waiver_year für Editor/Filter
    return jsonify({
        "id": p.id,
        "name": p.full_name,
        "is_member": p.is_member,
        "is_partner_verein": getattr(p, "is_partner_verein", False),
        "is_tandem_guest": p.is_tandem_guest,
        "is_tandemmaster": getattr(p, "is_tandemmaster", False),
        "is_student": getattr(p, "is_student", False),
        "is_video": getattr(p, "is_video", False),
        "is_aff_student": getattr(p, "is_aff_student", False),
        "is_teacher": p.is_teacher,
        "is_aff_teacher": getattr(p, "is_aff_teacher", False),
        "weight_kg": p.weight_kg,

        "liability_waiver_valid": getattr(p, "liability_waiver_valid", False),
        "liability_waiver_year": getattr(p, "liability_waiver_year", None),

        "teacher_license_valid": getattr(p, "teacher_license_valid", False),
        "teacher_license_status": getattr(p, "teacher_license_status", "none"),
        "teacher_license_expires": (
            p.teacher_license_expires.isoformat()
            if getattr(p, "teacher_license_expires", None)
            else None
        ),

        "deleted_at": None,
    })

def _slot_for_person(person: Optional[Person]) -> str:
    if not person:
        return ""
    if bool(getattr(person, "is_teacher", False)) or bool(getattr(person, "is_aff_teacher", False)):
        return "teacher"
    if bool(getattr(person, "is_student", False)) or bool(getattr(person, "is_aff_student", False)):
        return "student"
    return ""


def _status_allowed_for_person_and_slot(code: str, label: str, person: Optional[Person], slot: str) -> bool:
    slot_norm = (slot or "").strip().lower()

    is_aff_teacher = bool(person and getattr(person, "is_aff_teacher", False))
    is_aff_student = bool(person and getattr(person, "is_aff_student", False))
    is_student = bool(person and getattr(person, "is_student", False))
    is_teacher = bool(person and getattr(person, "is_teacher", False))
    student_allowed = is_student or is_aff_student
    teacher_allowed = is_teacher or is_aff_teacher
    is_student_specific = _is_student_specific_status(code, label)
    is_teacher_specific = _is_teacher_specific_status(code, label)
    is_general = not is_student_specific and not is_teacher_specific

    # AFF-Status zählen zu den Kostenstatus, sind aber für die passende AFF-Rolle
    # zulässig (Phase 7). Ohne Person bleibt die bisherige Slot-Filterung erhalten.
    if _is_cost_status(code, label) and not (
        _is_aff_student_status(code) or _is_aff_teacher_status(code)
    ):
        return False

    if not person:
        if slot_norm == "student":
            return is_general or is_student_specific
        if slot_norm == "teacher":
            return is_general or is_teacher_specific
        # Ohne Person UND ohne Slot-Kontext keine künstliche Ausblendung:
        # Schüler-/Lehrer-Status müssen wählbar sein, damit zuerst der Status
        # (und danach Person/Höhe) gesetzt werden kann. Kosten-Status sind
        # bereits oben ausgeschlossen; die Person-/Höhen-Validierung greift
        # weiterhin beim Speichern und bei der Personenauswahl.
        return True

    if _is_aff_teacher_status(code) and not is_aff_teacher:
        return False

    if _is_aff_student_status(code) and not is_aff_student:
        return False

    # AFF-Status sind für die passende Rolle ohne weitere Slot-Filterung zulässig.
    if _is_aff_student_status(code):
        return is_aff_student
    if _is_aff_teacher_status(code):
        return is_aff_teacher

    if slot_norm == "teacher" and is_student_specific:
        return False
    if slot_norm == "student" and is_teacher_specific:
        return False

    if student_allowed and not teacher_allowed:
        return is_student_specific

    if teacher_allowed and not student_allowed:
        if is_student_specific:
            return False
        return is_general or is_teacher_specific

    if student_allowed and teacher_allowed:
        if slot_norm == "student":
            return is_student_specific
        if slot_norm == "teacher":
            return is_general or is_teacher_specific
        return is_general or is_teacher_specific or is_student_specific

    return is_general


def _entry_height_matrix_check(
    load, status_code: str, height_m: int, special_status_id=None
) -> tuple[bool, str]:
    """Prüft die Absprunghöhe gegen die dem Load zugeordnete Preismatrix.

    Liefert (zulässig, Begründung). ``nz`` (keine Zeile für die Höhe) ist
    unzulässig; ein Preis von 0 € ist zulässig. Fehlt die Konfiguration für den
    Status vollständig, wird dies ausdrücklich gemeldet statt still erlaubt.
    """
    dt = (
        getattr(load, "actual_time", None)
        or getattr(load, "scheduled_time", None)
        or getattr(load, "created_at", None)
    )
    if dt is None:
        return True, ""
    day = dt.date() if hasattr(dt, "date") else dt
    period = None
    model_id = getattr(load, "pricing_model_id", None)
    if model_id:
        period = db.session.get(BillingPricePeriod, int(model_id))
    if period is None:
        period = BillingService.get_active_price_period(day=day)
    if period is None:
        return True, ""
    if special_status_id is not None:
        rows = PricingSpecialStatusPrice.query.filter_by(
            period_id=period.id, special_status_id=int(special_status_id)
        ).all()
        if not rows:
            # Legacy-Sonderstatus ohne Periodenpreise bleibt wie bisher zulässig.
            return True, ""
        if not any(int(row.height_m) == int(height_m) for row in rows):
            return (
                False,
                f"Sonderstatus: Absprunghöhe {int(height_m)} m ist laut "
                "Preismatrix nicht zulässig.",
            )
        return True, ""

    code = normalize_status_code(status_code)
    label = status_display_label(code) or code
    rows = BillingPrice.query.filter_by(period_id=period.id).all()
    matching_rows = [
        row for row in rows if normalize_status_code(row.status_code) == code
    ]
    if not matching_rows:
        if code not in OFFICIAL_STATUS_CODES:
            # Unbekannter historischer Status ohne Matrixzeilen bleibt zulässig.
            return True, ""
        return (
            False,
            f"Für {label} fehlt in der zugeordneten Preismatrix die "
            "Höhenkonfiguration.",
        )
    if not any(int(row.height_m) == int(height_m) for row in matching_rows):
        return (
            False,
            f"{label}: Absprunghöhe {int(height_m)} m ist laut Preismatrix "
            "nicht zulässig.",
        )
    return True, ""


def _matrix_status_height_allowed(
    period_id: int | None, status_code: str, height_m: int | None
) -> bool | None:
    """Höhenzulässigkeit eines Status in einer konkreten Preisperiode.

    ``None`` = keine Höhe/Periode oder keine Matrixzeilen für den Status.
    """
    if not period_id or height_m is None:
        return None
    period = db.session.get(BillingPricePeriod, int(period_id))
    if period is None:
        return None
    code = normalize_status_code(status_code)
    rows = BillingPrice.query.filter_by(period_id=period.id).all()
    matching = [row for row in rows if normalize_status_code(row.status_code) == code]
    if not matching:
        return None
    return any(int(row.height_m) == int(height_m) for row in matching)


def _entry_height_allowed_by_matrix(
    load, status_code: str, height_m: int, special_status_id=None
) -> bool:
    allowed, _reason = _entry_height_matrix_check(
        load, status_code, height_m, special_status_id
    )
    return allowed


# ============================================================
# BLOCK 3 — API: STATUS-LISTE
# ============================================================
@bp_load.route("/api/status/list")



def api_status_list():
    """
    Kontext- und personenabhängige Statusauswahl für das Load-Dropdown.
    Query-Parameter:
      - slot=teacher|student (Pflicht für Block-Kontext)
      - person_id (optional, aber empfohlen)
      - saved_status (optional: bereits gespeicherter Sitzstatus, bleibt wählbar)
    """
    slot = request.args.get("slot", "").strip().lower()
    person_id = request.args.get("person_id", type=int)
    height_m = request.args.get("height_m", type=int)
    saved_status = normalize_status_code(
        (request.args.get("saved_status") or "").strip()
    )

    # Höhenabhängiger Filter: Nur Status, für die in der Preismatrix eine
    # BillingPrice-Zeile für diese Höhe existiert ("zulässig").
    # height_m ist optional; ohne Parameter bleibt das Verhalten unverändert.
    allowed_codes_for_height = None
    if height_m is not None:
        period_id = request.args.get("pricing_model_id", type=int)
        if period_id is None:
            try:
                mid = session.get("active_pricing_model_id")
                period_id = int(mid) if mid is not None else None
            except Exception:
                period_id = None
        if period_id is not None:
            rows = (
                db.session.query(BillingPrice.status_code)
                .filter_by(period_id=period_id, height_m=int(height_m))
                .distinct()
                .all()
            )
            allowed_codes_for_height = {
                normalize_status_code(row[0]) for row in rows if row and row[0]
            }

    # Auffüller-Status (werden ggf. ergänzt)
    AUFFUELLER = [
        {"code": "Auffüller Verein", "label": "Auffüller Verein", "sort_order": 999},
        {"code": "Auffüller Gast", "label": "Auffüller Gast", "sort_order": 999},
        {"code": "Auffüller Partner-Verein", "label": "Auffüller Partner-Verein", "sort_order": 999},
    ]

    # Query-Basis: nur aktive Status
    q = StatusDefinition.query.filter(StatusDefinition.is_active.is_(True))
    statuses = q.order_by(StatusDefinition.sort_order.asc(), StatusDefinition.code.asc()).all()

    # Fehlende offizielle Ausbildungsstatus (z. B. in Alt-Datenbanken nicht
    # angelegtes "Schüler Ergänz 4") für Auswahl und Pflege anbieten.
    existing_status_codes = {
        normalize_status_code(row.code) for row in StatusDefinition.query.all()
    }
    for offset, status_code in enumerate(TRAINING_STATUSES_ORDERED, start=1):
        canon_status = normalize_status_code(status_code)
        if not canon_status or canon_status in existing_status_codes:
            continue
        statuses.append(type("FakeStatus", (), {
            "code": canon_status,
            "label": status_display_label(canon_status),
            "sort_order": 200 + offset,
        })())

    # Person laden (wenn vorhanden)
    p = None
    if person_id:
        p = Person.query.get(person_id)

    # Klassische Kurskontingente einmal pro Request (Phase-6-Logik).
    classic_quotas = None
    classic_course_map = None
    if p is not None:
        from app.services.jump_balance import (
            classic_status_course_map,
            classic_status_is_available,
            get_course_quotas,
        )

        classic_quotas = get_course_quotas(p.id)
        classic_course_map = classic_status_course_map()

    filtered = []
    for s in statuses:
        code = (s.code or "").strip()
        label = (s.label or "").strip()
        canon_code = normalize_status_code(code)
        if not _status_allowed_for_person_and_slot(code, label, p, slot):
            continue
        saved_bypass = bool(saved_status) and canon_code == saved_status
        if not saved_bypass and allowed_codes_for_height is not None:
            if canon_code not in allowed_codes_for_height:
                continue
        if (
            classic_quotas is not None
            and not saved_bypass
            and not classic_status_is_available(
                classic_quotas, canon_code, classic_course_map
            )
        ):
            continue
        filtered.append(s)

    def _height_allows(code: str) -> bool:
        if allowed_codes_for_height is None:
            return True
        return normalize_status_code(code) in allowed_codes_for_height

    # "SCHUELER-AFF-1/2" ggf. ergänzen, wenn sie nicht in der DB sind, aber gebraucht werden
    if slot == "student" and p and getattr(p, "is_aff_student", False):
        for code in ("SCHUELER-AFF-1", "SCHUELER-AFF-2"):
            if not _height_allows(code):
                continue
            if not any((s.code or "").strip() == code for s in filtered):
                filtered.append(type("FakeStatus", (), {"code": code, "label": code, "sort_order": 200})())

    # Auffüller-Status am Ende ergänzen, falls nicht vorhanden UND für diese Höhe zulässig.
    # Ohne Höhenkontext (allowed_codes_for_height is None) bleibt das alte Verhalten.
    existing_codes = set((s.code or "") for s in filtered)
    for auff in AUFFUELLER:
        if auff["code"] in existing_codes:
            continue
        if not _height_allows(auff["code"]):
            continue
        filtered.append(type("FakeStatus", (), auff)())

    return jsonify([
        {
            "code": normalize_status_code(s.code),
            "label": status_display_label(s.code),
            "sort_order": getattr(s, "sort_order", 100),
        }
        for s in filtered
    ])


@bp_load.route("/api/aff/quota")
def api_aff_quota():
    """Lesezugriff auf das AFF-Kontingent einer Person (für Editor-Warnhinweise)."""
    from app.services.jump_balance import (
        AFF_WARNING_COMPLETED,
        AFF_WARNING_NO_COURSE,
        get_aff_quota,
    )

    person_id = request.args.get("person_id", type=int)
    if not person_id:
        return jsonify({
            "has_invoice": False,
            "regular_completed": False,
            "next_regular_status": None,
            "phase2_remaining": 0,
            "phase1_remaining": 0,
            "warning_no_course": AFF_WARNING_NO_COURSE,
            "warning_completed": AFF_WARNING_COMPLETED,
        })
    quota = get_aff_quota(person_id)
    return jsonify({
        "has_invoice": quota.has_invoice,
        "entitlement": quota.entitlement,
        "regular_2": quota.regular_2,
        "regular_1": quota.regular_1,
        "repeat_2": quota.repeat_2,
        "repeat_1": quota.repeat_1,
        "single_2": quota.single_2,
        "single_1": quota.single_1,
        "total_remaining": quota.total_remaining,
        "regular_completed": quota.regular_completed,
        "next_regular_status": quota.next_regular_status,
        "phase2_remaining": quota.phase2_remaining,
        "phase1_remaining": quota.phase1_remaining,
        "phase2_capacity": quota.phase2_capacity,
        "phase1_capacity": quota.phase1_capacity,
        "repeat_allowed": quota.repeat_available,
        "warning_no_course": AFF_WARNING_NO_COURSE,
        "warning_completed": AFF_WARNING_COMPLETED,
    })


@bp_load.route("/api/course/quota")
def api_course_quota():
    """Lesezugriff auf klassische Ausbildungskurs-Kontingente einer Person."""
    from app.services.jump_balance import (
        CLASSIC_WARNING_NO_COURSE,
        classic_preselection_candidates,
        classic_status_course_map,
        get_course_quotas,
    )

    person_id = request.args.get("person_id", type=int)
    height_m = request.args.get("height_m", type=int)
    pricing_model_id = request.args.get("pricing_model_id", type=int)
    quotas = get_course_quotas(person_id) if person_id else {}
    status_course_map = classic_status_course_map()
    status_by_course = {
        course_code: status_code
        for status_code, course_code in status_course_map.items()
    }
    items = []
    for quota in quotas.values():
        status_code = status_by_course.get(quota.course_code)
        items.append({
            "code": quota.course_code,
            "name": quota.course_name,
            "entitlement": quota.entitlement,
            "consumed": quota.consumed,
            "remaining": quota.remaining,
            "has_invoice": int(quota.entitlement) > 0,
            "status_code": status_code,
            "status_label": status_display_label(status_code) if status_code else "",
            "height_allowed": (
                _matrix_status_height_allowed(
                    pricing_model_id, status_code, height_m
                )
                if status_code
                else None
            ),
        })
    booked = [quota for quota in quotas.values() if int(quota.entitlement) > 0]
    return jsonify({
        "has_any_course": bool(booked),
        "all_exhausted": bool(booked) and all(
            int(quota.remaining) <= 0 for quota in booked
        ),
        "open_codes": [
            quota.course_code for quota in quotas.values() if int(quota.remaining) > 0
        ],
        "preselection_candidates": (
            classic_preselection_candidates(quotas, status_course_map)
            if person_id
            else []
        ),
        "quotas": items,
        "warning_no_course": CLASSIC_WARNING_NO_COURSE,
    })


@bp_load.route("/api/height/list")
def api_height_list():
    """
    Liefert die laut Preismatrix zulässigen Höhen für einen Status (Umkehrlogik).

    Query-Parameter:
      - status_code        (normaler Status; wird wie in der Matrix normalisiert)
      - special_status_id  (optional; für Sonderstatus-Overrides)
      - pricing_model_id   (optional; sonst session["active_pricing_model_id"])

    Rückgabe: aufsteigende Liste von Höhen (int). Eine Höhe ist nur zulässig,
    wenn eine passende BillingPrice-Zeile (bzw. Sonderpreis-Zeile) existiert.
    """
    status_raw = (request.args.get("status_code") or "").strip()
    special_status_id = request.args.get("special_status_id", type=int)
    pricing_model_id = request.args.get("pricing_model_id", type=int)

    period_id = pricing_model_id
    if period_id is None:
        try:
            mid = session.get("active_pricing_model_id")
            period_id = int(mid) if mid is not None else None
        except Exception:
            period_id = None
    if period_id is None:
        return jsonify([])

    heights = set()
    if special_status_id:
        rows = PricingSpecialStatusPrice.query.filter_by(
            period_id=period_id, special_status_id=int(special_status_id)
        ).all()
        heights = {int(r.height_m) for r in rows if r.height_m is not None}
    elif status_raw:
        code = normalize_status_code(status_raw)
        # Legacy-tolerant: alle Zeilen der Periode laden und per Normalisierung zuordnen,
        # damit historische Schreibweisen (z. B. "Schueler_Ek1") ebenfalls greifen.
        rows = BillingPrice.query.filter_by(period_id=period_id).all()
        heights = {
            int(r.height_m)
            for r in rows
            if r.height_m is not None and normalize_status_code(r.status_code) == code
        }

    return jsonify(sorted(heights))


@bp_load.route("/api/pricing-special-statuses")
def api_pricing_special_statuses():
    statuses = (
        PricingSpecialStatus.query
        .filter(
            PricingSpecialStatus.is_active.is_(True),
        )
        .order_by(PricingSpecialStatus.name.asc())
        .all()
    )
    return jsonify([
        {
            "id": status.id,
            "name": status.name,
            "description": status.description or "",
        }
        for status in statuses
    ])


# ============================================================
# BLOCK 4 — NEUEN LOAD ANLEGEN (Auto + manuell)
# Fachregel: ES GIBT NUR EIN ZEITFELD -> actual_time
# - Zukunft  => geplante Startzeit
# - Jetzt    => aktuelle Startzeit
# - Vergangenheit => vergangene Startzeit
# Nummerierung/Betriebstag basiert NUR auf actual_time.date()
# ============================================================
@bp_load.route("/new", methods=["GET", "POST"])
def new_load():
    def redirect_to_split(load_id, args):
        target = url_for(
            "load.split_view", edit=load_id,
            show=args.get("show", "active"), period=args.get("period", "all"),
        )
        bounds = [(key, args[key]) for key in ("from", "to") if args.get(key)]
        return redirect(f"{target}&{urlencode(bounds)}" if bounds else target)

    # ✅ NUR aktive (nicht archivierte) Flugplätze für die Neuanlage anbieten
    airfields = (
        Flugplatz.query
        .filter(Flugplatz.deleted_at.is_(None))
        .filter(Flugplatz.active.is_(True))
        .order_by(Flugplatz.name.asc())
        .all()
    )
    aircrafts = (
        Aircraft.query
        .filter(Aircraft.active.is_(True))
        .order_by(Aircraft.type.asc(), Aircraft.registration.asc())
        .all()
    )

    # Schutz: ohne Stammdaten keine Neuanlage
    if not airfields or not aircrafts:
        flash("Kein Flugplatz oder Flugzeug verfügbar – bitte zuerst anlegen.", "danger")
        return redirect(url_for("load.list_loads"))

    # ✅ Heimatflugplatz nur verwenden, wenn er ebenfalls aktiv & nicht archiviert ist
    home_airfield = (
        Flugplatz.query
        .filter(Flugplatz.is_home_airfield.is_(True))
        .filter(Flugplatz.deleted_at.is_(None))
        .filter(Flugplatz.active.is_(True))
        .first()
    )
    session_airfield_id = session.get("current_airfield_id")

    # ✅ Default-Flugplatz bestimmen (robust gegen inaktive/archivierte Session-Werte)
    if session_airfield_id and any(af.id == session_airfield_id for af in airfields):
        default_airfield_id = session_airfield_id
    elif home_airfield:
        default_airfield_id = home_airfield.id
    else:
        default_airfield_id = airfields[0].id

    default_aircraft_id = aircrafts[0].id

    # ✅ UX: Default-Zeit = jetzt + 20 Minuten
    fallback_dt = now_local().replace(tzinfo=None) + timedelta(minutes=20)
    default_planned_date = fallback_dt.strftime("%Y-%m-%d")
    default_planned_start_time = fallback_dt.strftime("%H:%M")

    # ------------------------------------------------------------
    # AUTO-MODUS (GET): erzeugt sofort einen Load (wie vorher)
    # ------------------------------------------------------------
    if request.method == "GET" and request.args.get("manual") != "1":
        session["current_airfield_id"] = default_airfield_id
        ac = Aircraft.query.get(default_aircraft_id)
        default_height_m = int(getattr(ac, "default_height", 3000) or 3000)

        planned_date_raw = (request.args.get("planned_date") or "").strip()
        planned_start_time_raw = (request.args.get("planned_start_time") or "").strip()

        # Datum
        try:
            op_date = datetime.strptime(planned_date_raw, "%Y-%m-%d").date() if planned_date_raw else fallback_dt.date()
        except Exception:
            op_date = fallback_dt.date()

        # Uhrzeit
        time_raw = planned_start_time_raw or fallback_dt.strftime("%H:%M")
        try:
            hour, minute = map(int, time_raw.split(":"))
            planned_dt = datetime(op_date.year, op_date.month, op_date.day, hour, minute)
        except Exception:
            planned_dt = datetime(op_date.year, op_date.month, op_date.day, fallback_dt.hour, fallback_dt.minute)

        # ------------------------------------------------------------
        # ✅ PREISMATRIX-ABSICHERUNG (AUTO) – bleibt erhalten
        # ------------------------------------------------------------
        try:
            ensure_pricematrix_available_for_load(default_airfield_id, planned_dt.date())
        except ValueError as e:
            flash(str(e), "danger")
            # Direkt zur Preismatrix-Seite für diesen Flugplatz springen
            return redirect(url_for("pricing.pricing_matrix"))

        # ------------------------------------------------------------
        # ✅ D.1: PREISMODELL-FREEZE pro Load
        # - Preismodell wird über /pricing/ gesetzt: session["active_pricing_model_id"]
        # - Fallback (Alt/Robust): wenn nicht gesetzt oder nicht passend, nehmen wir das
        #   "beste" gültige Modell am Tag für den Flugplatz (wie bisherige Logik).
        # ------------------------------------------------------------
        pricing_model_id = None

        # 1) Primär: explizit gesetztes aktives Preismodell aus /pricing/
        try:
            mid = session.get("active_pricing_model_id")
            pricing_model_id = int(mid) if mid is not None else None
        except Exception:
            pricing_model_id = None

        # 2) Validierung: existieren Preise für dieses Modell?
        if pricing_model_id is not None:
            exists_price = (
                db.session.query(BillingPrice.id)
                .filter(BillingPrice.period_id == pricing_model_id)
                .limit(1)
                .first()
            )
            if not exists_price:
                # Fallback: Session-Modell hat keine Preise -> wir wählen automatisch ein gültiges
                pricing_model_id = None

        # 3) Fallback: bestes gültiges Modell am Datum ermitteln
        if pricing_model_id is None:
            row = (
                db.session.query(BillingPricePeriod.id)
                .join(BillingPrice, BillingPrice.period_id == BillingPricePeriod.id)
                .filter(BillingPricePeriod.valid_from <= planned_dt.date())
                .filter(
                    (BillingPricePeriod.valid_to.is_(None)) |
                    (BillingPricePeriod.valid_to >= planned_dt.date())
                )
                .order_by(BillingPricePeriod.valid_from.desc())
                .limit(1)
                .first()
            )
            if row:
                pricing_model_id = int(row[0])
                session["active_pricing_model_id"] = pricing_model_id

        # Wenn wir trotz Absicherung nichts gefunden haben: sicher abbrechen
        if pricing_model_id is None:
            flash(
                "Kein Preismodell gefunden/gesetzt. Bitte unter „Preismatrix“ ein Preismodell aktiv setzen.",
                "danger"
            )
            return redirect(url_for("pricing.pricing_matrix"))

        # ✅ Nummerierung NUR nach Flugplatz + actual_time.date()
        next_number = next_load_number_for_day(
            default_airfield_id,
            planned_dt.date()
        )

        load = Load(
            airfield_id=default_airfield_id,
            aircraft_id=default_aircraft_id,
            load_number=next_number,
            height_m=default_height_m,
            actual_time=planned_dt,  # ✅ EIN Zeitfeld
            status="open",
            pricing_model_id=pricing_model_id,  # ✅ NEU: Freeze Preismodell
        )
        db.session.add(load)
        db.session.commit()

        flash(f"Neuer Load {load.load_number} angelegt.", "success")
        if request.args.get("return_to") == "split":
            return redirect_to_split(load.id, request.args)
        return redirect(url_for("load.edit_load", id=load.id))

    # ------------------------------------------------------------
    # MANUELL: POST
    # ------------------------------------------------------------
    if request.method == "POST":
        try:
            airfield_id = int(request.form["airfield_id"])
            aircraft_id = int(request.form["aircraft_id"])
        except Exception:
            flash("Flugplatz oder Flugzeug ungültig.", "danger")
            return redirect(url_for("load.new_load"))

        session["current_airfield_id"] = airfield_id

        ac = Aircraft.query.get(aircraft_id)

        # Höhe
        height_m_raw = (request.form.get("height_m") or "").strip()
        height_m = None
        if height_m_raw:
            try:
                height_m = int(height_m_raw)
            except Exception:
                height_m = None
        if height_m is None:
            height_m = int(getattr(ac, "default_height", 3000) or 3000)
        if height_m not in VALID_HEIGHTS:
            height_m = int(getattr(ac, "default_height", 3000) or 3000)

        planned_date_raw = (request.form.get("planned_date") or "").strip()
        planned_start_time_raw = (request.form.get("planned_start_time") or "").strip()

        # Datum
        try:
            op_date = datetime.strptime(planned_date_raw, "%Y-%m-%d").date() if planned_date_raw else fallback_dt.date()
        except Exception:
            op_date = fallback_dt.date()

        # Uhrzeit
        time_raw = planned_start_time_raw or fallback_dt.strftime("%H:%M")
        try:
            hour, minute = map(int, time_raw.split(":"))
            planned_dt = datetime(op_date.year, op_date.month, op_date.day, hour, minute)
        except Exception:
            planned_dt = datetime(op_date.year, op_date.month, op_date.day, fallback_dt.hour, fallback_dt.minute)

        # ------------------------------------------------------------
        # ✅ PREISMATRIX-ABSICHERUNG (MANUELL)
        # ------------------------------------------------------------
        try:
            ensure_pricematrix_available_for_load(airfield_id, planned_dt.date())
        except ValueError as e:
            flash(str(e), "danger")
            return redirect(url_for("pricing.pricing_matrix"))

        # ✅ Nummerierung NUR nach Flugplatz + actual_time.date()
        next_number = next_load_number_for_day(
            airfield_id,
            planned_dt.date()
        )

        # ------------------------------------------------------------
        # ✅ D.2: PREISMODELL-FREEZE pro Load (MANUELL)
        # ------------------------------------------------------------
        pricing_model_id = None
        try:
            mid = session.get("active_pricing_model_id")
            pricing_model_id = int(mid) if mid is not None else None
        except Exception:
            pricing_model_id = None

        # Validierung: existieren Preise für dieses Session-Modell?
        if pricing_model_id is not None:
            exists_price = (
                db.session.query(BillingPrice.id)
                .filter(BillingPrice.period_id == pricing_model_id)
                .limit(1)
                .first()
            )
            if not exists_price:
                pricing_model_id = None

        # Fallback: bestes gültiges Modell am Datum ermitteln
        if pricing_model_id is None:
            row = (
                db.session.query(BillingPricePeriod.id)
                .join(BillingPrice, BillingPrice.period_id == BillingPricePeriod.id)
                .filter(BillingPricePeriod.valid_from <= planned_dt.date())
                .filter(
                    (BillingPricePeriod.valid_to.is_(None)) |
                    (BillingPricePeriod.valid_to >= planned_dt.date())
                )
                .order_by(BillingPricePeriod.valid_from.desc())
                .limit(1)
                .first()
            )
            if row:
                pricing_model_id = int(row[0])
                session["active_pricing_model_id"] = pricing_model_id

        if pricing_model_id is None:
            flash(
                "Kein aktives Preismodell gesetzt. Bitte zuerst unter „Preismatrix“ ein Preismodell aktiv setzen.",
                "danger"
            )
            return redirect(url_for("pricing.pricing_matrix"))

        load = Load(
            airfield_id=airfield_id,
            aircraft_id=aircraft_id,
            load_number=next_number,
            height_m=height_m,
            actual_time=planned_dt,          # ✅ EIN Zeitfeld
            status="open",
            pricing_model_id=pricing_model_id,   # ✅ NEU: Freeze Preismodell
        )
        db.session.add(load)
        db.session.commit()

        flash(f"Neuer Load {load.load_number} angelegt.", "success")

        if request.form.get("return_to") == "split":
            return redirect_to_split(load.id, request.form)
        return redirect(url_for("load.edit_load", id=load.id))

    # ------------------------------------------------------------
    # GET (manual=1): Formular anzeigen (KEIN Auto-Create!)
    # ------------------------------------------------------------
    # Vorschau für "nächste Nummer" (rein informativ)
    try:
        preview_next = next_load_number_for_day(default_airfield_id, fallback_dt.date())
    except Exception:
        preview_next = 1

    return render_template(
        "load/new.html",
        airfields=airfields,
        aircrafts=aircrafts,
        default_airfield_id=default_airfield_id,
        default_aircraft_id=default_aircraft_id,
        default_planned_date=default_planned_date,
        default_planned_start_time=default_planned_start_time,
        next_number=preview_next,
    )


# ============================================================
# REINDEX-HELPER — Load-Nummern für einen Betriebstag neu vergeben
# MUSS VOR den Route-Definitionen stehen
#
# Fachregel: EIN Zeitfeld -> actual_time
# - Tageszuordnung basiert auf actual_time (Fallback: created_at)
# - scheduled_time wird NICHT berücksichtigt
# ============================================================

def resequence_load_numbers_for_day(airfield_id: int, op_date: date) -> None:
    """
    Nummeriert veränderbare Loads nach lokaler Zeit; geschützte Nummern bleiben bestehen.
    """
    loads = loads_query_for_operation_day(airfield_id, op_date).all()
    if not loads:
        return

    loads_sorted = sorted(
        loads,
        key=lambda load: (operation_datetime_from_times(load.actual_time, load.created_at), load.id),
    )
    protected = {
        load.id for load in loads_sorted
        if load.status == "completed" or load.has_paid_entries or load.has_billed_entries
        or load.has_linked_invoice_items
    }
    reserved_numbers = {load.load_number for load in loads_sorted if load.id in protected}
    changes = []
    number = 1
    for load in loads_sorted:
        if load.id in protected:
            continue
        while number in reserved_numbers:
            number += 1
        if load.load_number != number:
            changes.append((load, number))
        number += 1

    if not changes:
        return
    tmp_base = max(load.load_number for load in loads_sorted) + len(loads_sorted)
    for i, (load, _) in enumerate(changes, start=1):
        load.load_number = tmp_base + i
    db.session.flush()

    for load, new_number in changes:
        load.load_number = new_number
        
# ============================================================
# BLOCK 5 — LOAD EDITOR
# ============================================================
@bp_load.route("/<int:id>/edit", methods=["GET", "POST"])
def edit_load(id):
    load = Load.query.get_or_404(id)
    apply_follow_load_warning_single(load)

    reason = lock_reason(load)
    if reason:
        flash(reason, "danger")
        show = "archive" if load.status == "completed" else "active"
        return redirect(url_for("load.split_view", edit=load.id, show=show))

    if request.method == "POST":
        return redirect(url_for("load.save_load", id=id))

    airfields = (
        Flugplatz.query
        .filter(
            or_(
                (Flugplatz.deleted_at.is_(None) & Flugplatz.active.is_(True)),
                Flugplatz.id == load.airfield_id
            )
        )
        .order_by(Flugplatz.name.asc())
        .all()
    )

    aircrafts = (
        Aircraft.query
        .filter(or_(Aircraft.active.is_(True), Aircraft.id == load.aircraft_id))
        .order_by(Aircraft.type.asc(), Aircraft.registration.asc())
        .all()
    )

    return render_template(
        "load/editor.html",
        load=load,
        airfields=airfields,
        aircrafts=aircrafts,
        heights=_editor_heights_for_load(load),
        aircraft_heights=_offered_heights_for_aircraft(load.aircraft),
        aff_repeat_allowed=_aff_repeat_allowed_by_seat(load),
    )

# ============================================================
# BLOCK 5a — STARTZEIT = JETZT (✈️ aus Liste / Split-View)
# ============================================================
@bp_load.route("/<int:id>/time_now", methods=["POST"], endpoint="time_now_action")
def time_now_action(id: int):
    load = Load.query.get_or_404(id)

    reason = lock_reason(load)
    if reason:
        flash(reason, "danger")
        return redirect(url_for("load.edit_load", id=id))

    now = now_local().replace(tzinfo=None)

    # Alter Tag (NUR actual_time, Fallback created_at)
    old_day = operation_date_from_times(load.actual_time, load.scheduled_time, load.created_at)

    try:
        load.actual_time = now
        new_day = now.date()

        if new_day != old_day:
            if load.has_paid_entries or load.has_billed_entries or load.status == "completed":
                flash(
                    "Startzeit geändert, aber Load ist gesperrt "
                    "(bezahlt/abgerechnet/abgeschlossen). "
                    "Nummer bleibt unverändert.",
                    "warning"
                )
            else:
                # vor Reindex flushen, damit Queries den Load korrekt sehen
                db.session.flush()

                load.load_number = next_load_number_for_day(
                    load.airfield_id,
                    new_day,
                    exclude_load_id=load.id
                )

                resequence_load_numbers_for_day(load.airfield_id, old_day)
                resequence_load_numbers_for_day(load.airfield_id, new_day)

                flash(
                    f"Startzeit gesetzt. Load-Nummer angepasst: {load.load_number} "
                    f"(Betriebstag {new_day.strftime('%d.%m.%Y')}).",
                    "info"
                )
        else:
            flash(
                f"Startzeit für Load {load.load_number} auf {now.strftime('%H:%M')} gesetzt.",
                "success"
            )

        db.session.commit()

    except Exception as e:
        db.session.rollback()
        flash(f"Fehler beim Setzen der Startzeit: {e}", "danger")
        return redirect(url_for("load.edit_load", id=id))

    if request.form.get("return_to") == "split":
        show = request.form.get("show", "active")
        period = request.form.get("period", "all")
        from_ = request.form.get("from", "")
        to_ = request.form.get("to", "")
        return redirect(url_for("load.split_view", edit=load.id, show=show, period=period, **({"from": from_} if from_ else {}), **({"to": to_} if to_ else {})))

    return redirect(url_for("load.edit_load", id=id))


# ============================================================
# BLOCK 5b — LOAD DURCHGEFÜHRT (Phase 2)
# ============================================================
@bp_load.route("/<int:id>/complete", methods=["POST"], endpoint="complete_load")
def complete_load(id: int):
    load = Load.query.get_or_404(id)

    show = request.form.get("show", "active")
    period = request.form.get("period", "all")
    from_ = request.form.get("from", "")
    to_ = request.form.get("to", "")

    def _range_params():
        p = {}
        if from_:
            p["from"] = from_
        if to_:
            p["to"] = to_
        return p

    reason = lock_reason(load)
    if reason:
        flash(reason, "danger")
        return redirect(url_for("load.split_view", edit=load.id, show=show, period=period, **_range_params()))

    if load.status == "completed":
        flash("Load ist bereits durchgeführt.", "info")
    else:
        validation_entries = [
            (
                int(getattr(e, "seat", 0) or 0),
                (getattr(e, "status_code", "") or "").strip(),
                int(getattr(e, "height_m", 0) or 0),
                getattr(e, "pricing_special_status_id", None) is not None,
            )
            for e in (load.entries or [])
            if getattr(e, "person_id", None)
        ]
        rule_seats = [
            RuleSeat(
                int(e.seat or 0),
                int(e.person_id),
                e.status_code or "",
                is_special_status=e.pricing_special_status_id is not None,
            )
            for e in (load.entries or []) if e.person_id
        ]
        validation_result = validate_complete_load(
            [
                RuleSeat(seat, None, status, is_special_status=is_special_status)
                for seat, status, _, is_special_status in validation_entries
            ],
            int(load.aircraft.seats or 0),
        )
        ok_rules = validation_result.state is LoadValidationState.VALID
        rule_errors = _format_load_rule_violations(validation_result)
        if not ok_rules:
            validation_result = validate_complete_load(
                rule_seats,
                int(load.aircraft.seats or 0),
                legacy=False,
            )
            ok_rules = validation_result.state is LoadValidationState.VALID
            rule_errors = _format_load_rule_violations(validation_result)
        if not ok_rules:
            deduped = []
            seen = set()
            for msg in rule_errors:
                key = (msg or "").strip()
                if not key or key in seen:
                    continue
                seen.add(key)
                deduped.append(key)
            flash(" | ".join(deduped), "danger")
            return redirect(url_for("load.split_view", edit=load.id, show=show, period=period, **_range_params()))

        for entry in load.entries or []:
            if entry.pricing_special_status_id is None:
                continue
            entry.pricing_special_status_price_snapshot_eur = (
                BillingService.calculate_price_for_entry(entry)
            )
            special_status = entry.pricing_special_status
            if special_status and (
                not entry.pricing_special_status_name_snapshot
                or special_status.is_active
            ):
                entry.pricing_special_status_name_snapshot = special_status.name

        try:
            load.max_payload_kg = load.aircraft.max_payload_kg
            load.status = "completed"
            db.session.commit()
            flash("Load als durchgeführt markiert.", "success")
        except Exception as e:
            db.session.rollback()
            flash(f"Fehler beim Abschließen: {e}", "danger")
            return redirect(url_for("load.split_view", edit=load.id, show=show, period=period, **_range_params()))

    # Bei aktivem Filter ist der Load nach Abschluss im Archiv und soll rechts nicht offen bleiben.
    if show != "archive":
        return redirect(url_for("load.split_view", show=show, period=period, **_range_params()))

    return redirect(url_for("load.split_view", edit=load.id, show=show, period=period, **_range_params()))


# ============================================================
# BLOCK 5c — LOAD LÖSCHEN (Phase 3)
# ============================================================
@bp_load.route("/<int:id>/delete", methods=["POST"], endpoint="delete_load")
def delete_load(id: int):
    load = Load.query.get_or_404(id)
    show = request.args.get("show") or request.form.get("show") or "active"
    period = request.args.get("period") or request.form.get("period") or "all"
    from_ = request.args.get("from") or request.form.get("from") or ""
    to_ = request.args.get("to") or request.form.get("to") or ""

    def redirect_back():
        p = {}
        if from_:
            p["from"] = from_
        if to_:
            p["to"] = to_
        return redirect(url_for("load.split_view", show=show, period=period, **p))

    if load.has_paid_entries:
        flash("Dieser Load enthält bezahlte Einträge und darf nicht gelöscht werden.", "danger")
        return redirect_back()

    if load.has_linked_invoice_items:
        flash("Zu diesem Load existieren bereits Rechnungen. Bitte zuerst die Rechnungen löschen und danach den Load.", "danger")
        return redirect_back()

    if not is_admin():
        if load.status == "completed" or load.has_billed_entries:
            flash("Dieser Load darf nur vom Admin gelöscht werden.", "warning")
            return redirect_back()

    op_day = operation_date_from_times(load.actual_time, load.scheduled_time, load.created_at)
    airfield_id = load.airfield_id

    try:
        for e in list(load.entries or []):
            db.session.delete(e)

        db.session.delete(load)
        db.session.flush()
        resequence_load_numbers_for_day(airfield_id, op_day)
        db.session.commit()

        flash("Load gelöscht.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Fehler beim Löschen: {e}", "danger")
        return redirect_back()

    return redirect_back()

# ============================================================
# BLOCK 6 — BUSINESS-REGELN
# ============================================================
def _format_load_rule_violations(
    validation_result: CompleteLoadValidationResult,
) -> list[str]:
    errors = []
    invalid_filler_status = next(
        (
            violation for violation in validation_result.violations
            if violation.code == "invalid_filler_status"
        ),
        None,
    )
    if invalid_filler_status is not None:
        errors.append(
            "Ungültiger Auffüller-Status: "
            + dict(invalid_filler_status.details)["statuses"]
            + ". Erlaubt sind nur Auffüller Verein, Auffüller Gast, Auffüller Partner-Verein."
        )

    capacity_violation = next(
        (
            violation for violation in validation_result.violations
            if violation.code == "capacity_exceeded"
        ),
        None,
    )
    if capacity_violation is not None:
        details = dict(capacity_violation.details)
        errors.append(
            "Sitz außerhalb der erlaubten Kapazität: "
            + details["invalid_seats"]
            + f". Erlaubt sind maximal {details['capacity']} Sitze für diesen Load."
        )

    # --------------------------------------------------------
    # Tandem-Regeln
    # --------------------------------------------------------
    for violation in validation_result.violations:
        if violation.code == "tandem_pilot_without_guest":
            errors.append("TD/TD-Vereins-Schirm ohne Tandemgast ist nicht erlaubt.")
        elif violation.code == "tandem_count_mismatch":
            details = dict(violation.details)
            errors.append(
                f"Anzahl TD ({details['td_count']}) entspricht nicht Anzahl "
                f"Tandemgäste ({details['guest_count']})."
            )
        elif violation.code == "tandem_video_count_mismatch":
            details = dict(violation.details)
            errors.append(
                f"Für {details['g_td_video_count']} G-TD-Video müssen genau "
                f"{details['g_td_video_count']} Video-Springer vorhanden sein."
            )
        elif violation.code == "video_without_video_guest":
            errors.append(
                "Status Video ist nur zusammen mit mindestens einem G-TD-Video erlaubt."
            )
        elif violation.code == "video_without_tandem_pilot":
            errors.append(
                "Status Video ist nur zusammen mit mindestens einem TD/TD-Vereins-Schirm erlaubt."
            )
        elif violation.code == "tandem_people_not_distinct":
            errors.append("Tandemrollen müssen innerhalb jedes Blocks unterschiedliche Personen sein.")

    # --------------------------------------------------------
    # Lehrer / Schüler (Grundregel)
    # --------------------------------------------------------
    if any(
        violation.code == "teacher_without_student"
        for violation in validation_result.violations
    ):
        errors.append("Ein Lehrer erfordert mindestens einen Schüler.")
    if any(
        violation.code == "teacher_student_ratio_exceeded"
        for violation in validation_result.violations
    ):
        errors.append("Pro Schüler sind höchstens zwei Lehrer erlaubt.")

    # --------------------------------------------------------
    # AFF-Lehrer / AFF-Schueler
    # - SCHUELER-AFF-1 braucht 1 AFF-Lehrer
    # - SCHUELER-AFF-2 braucht 2 AFF-Lehrer
    # --------------------------------------------------------
    for violation in validation_result.violations:
        if violation.code == "aff_teacher_without_aff_student":
            errors.append(
                "AFF-Lehrer erfordert mindestens einen AFF-Schüler "
                "(Schüler-AFF-1/2)."
            )
        elif violation.code == "aff2_missing_teachers":
            errors.append("Schüler-AFF-2-Lehrer erfordert zwei AFF-Lehrer.")
        elif violation.code == "aff_teachers_insufficient":
            details = dict(violation.details)
            errors.append(
                "Zu wenige AFF-Lehrer: "
                f"benötigt {details['required']}, vorhanden {details['actual']}."
            )
        elif violation.code == "aff1_extra_teacher":
            errors.append("Schüler-AFF-1-Lehrer erfordert genau einen AFF-Lehrer.")
        elif violation.code == "aff_teachers_excess":
            details = dict(violation.details)
            errors.append(
                "Zu viele AFF-Lehrer: "
                f"benötigt {details['required']}, vorhanden {details['actual']}."
            )
        elif violation.code == "aff_assignment_invalid":
            errors.append(
                "AFF-Lehrer müssen eindeutig Schülern mit der passenden Lehrerzahl zugeordnet sein."
            )

    # --------------------------------------------------------
    # Auffüller-Regeln
    # --------------------------------------------------------
    filler_messages = {
        "filler_count_exceeded": "Es darf maximal ein Auffüller im Load sein.",
        "filler_on_extra_seat": "Auffüller darf keinen Extrasitz belegen.",
        "filler_requires_block": (
            "Auffüller ist nur erlaubt, wenn bereits ein Tandemblock "
            "und/oder ein Schüler/Lehrer-Block im Load vorhanden ist."
        ),
        "filler_not_full_legacy": (
            "Auffüller ist nur als letzter freier Platz erlaubt "
            "(mit Auffüller muss der Load voll sein)."
        ),
        "filler_not_full_strict": (
            "Auffüller ist nur erlaubt, wenn alle regulären Sitzplätze belegt sind."
        ),
        "filler_teacher_without_student": (
            "Auffüller erfordert für jeden Lehrer einen Schüler."
        ),
    }
    for violation in validation_result.violations:
        if violation.code in filler_messages:
            errors.append(filler_messages[violation.code])
        elif violation.code == "filler_incompatible_legacy":
            statuses = dict(violation.details)["statuses"]
            errors.append(
                "Mit Auffüller sind nur Tandem- und/oder Schüler/Lehrer-Blöcke erlaubt. "
                "Nicht erlaubt mit Auffüller: " + statuses + "."
            )
        elif violation.code == "filler_incompatible_strict":
            statuses = dict(violation.details)["statuses"]
            errors.append("Nicht erlaubt mit Auffüller: " + statuses + ".")

    for violation in validation_result.violations:
        if violation.code == "teacher_student_distance_exceeded":
            details = dict(violation.details)
            errors.append(
                f"Lehrer auf Sitz {details['teacher_seat']} hat keinen Schüler in Reichweite "
                f"(max. {details['max_distance']} Sitze Abstand)."
            )

    return errors


def _serialize_load_rule_violations(
    validation_result: CompleteLoadValidationResult,
) -> list[dict[str, object]]:
    serialized = []
    for violation in validation_result.violations:
        single_result = CompleteLoadValidationResult(
            state=validation_result.state,
            violations=(violation,),
            entries=validation_result.entries,
            base_capacity=validation_result.base_capacity,
            capacity_override=validation_result.capacity_override,
            has_tandem_block=validation_result.has_tandem_block,
            has_aff_instruction_block=validation_result.has_aff_instruction_block,
        )
        messages = _format_load_rule_violations(single_result)
        if len(messages) != 1:
            raise RuntimeError(
                f"Expected one message for load rule violation {violation.code!r}."
            )
        serialized.append({
            "code": violation.code,
            "message": messages[0],
            "severity": violation.severity,
            "seat_numbers": list(violation.seat_numbers),
            "person_ids": list(violation.person_ids),
            "block_ids": list(violation.block_ids),
        })
    return serialized


def validate_load_business_rules(
    load, entries, capacity_override: Optional[int] = None, *,
    legacy: bool = True, rule_seats: Optional[list[RuleSeat]] = None,
):
    if not legacy and rule_seats is None:
        raise ValueError("Für neue Load-Regeln werden Personen und Sitzplätze benötigt.")
    validation_entries = (
        rule_seats
        if not legacy
        else [
            RuleSeat(int(seat or 0), None, status or "")
            for seat, status, _ in entries
        ]
    )
    validation_result = validate_complete_load(
        validation_entries,
        int(load.aircraft.seats or 0),
        capacity_override=capacity_override,
        legacy=legacy,
    )
    errors = _format_load_rule_violations(validation_result)
    return validation_result.state is LoadValidationState.VALID, errors

# ============================================================
# BLOCK 7 — LOAD SPEICHERN (ROBUST, KEIN DATENVERLUST, KEIN begin())
# Fachregel: ES GIBT NUR EIN ZEITFELD -> actual_time
# Nummerierung/Betriebstag basiert NUR auf actual_time.date()
# (Fallback: created_at in lokaler Zeit, nur wenn actual_time None)
# ============================================================
@bp_load.route("/<int:id>/save", methods=["POST"])
def save_load(id):
    load = Load.query.get_or_404(id)
    original_metadata = (load.height_m, load.actual_time, bool(load.fuel_required))

    is_split_view = request.form.get("return_to") == "split"
    show = request.form.get("show", "active")
    period = request.form.get("period", "all")
    from_ = request.form.get("from", "")
    to_ = request.form.get("to", "")

    def redirect_back():
        """Zur passenden Ansicht zurück (Split rechts oder Vollbild)."""
        if is_split_view:
            p = {}
            if from_:
                p["from"] = from_
            if to_:
                p["to"] = to_
            return redirect(url_for("load.split_view", edit=load.id, show=show, period=period, **p))
        return redirect(url_for("load.edit_load", id=load.id))

    reason = lock_reason(load)
    if reason:
        flash(reason, "danger")
        return redirect_back()

    def fail(msg: str, category: str = "danger"):
        db.session.rollback()
        flash(msg, category)
        return redirect_back()

    # --------------------------------------------------------
    # Prospektive Grunddaten (noch nicht final committen)
    # --------------------------------------------------------
    new_airfield_id = load.airfield_id
    new_aircraft_id = load.aircraft_id
    new_aircraft = load.aircraft
    if "aircraft_id" in request.form:
        requested_aircraft_id = parse_int(request.form.get("aircraft_id"))
        if requested_aircraft_id is None:
            return fail("Flugzeug ist ungültig.")
        new_aircraft = db.session.get(Aircraft, requested_aircraft_id)
        if not new_aircraft or (requested_aircraft_id != load.aircraft_id and (
            not new_aircraft.active or new_aircraft.deleted_at is not None
        )):
            return fail("Flugzeug ist ungültig oder nicht aktiv.")
        new_aircraft_id = new_aircraft.id
        if new_aircraft_id != load.aircraft_id and (
            load.status == "completed" or load.has_paid_entries
            or load.has_billed_entries or load.has_linked_invoice_items
        ):
            return fail("Das Flugzeug eines abgeschlossenen, bezahlten oder abgerechneten Loads kann nicht geändert werden.")

    requested_load_height = parse_int(request.form.get("height_m"))
    if requested_load_height is None:
        requested_load_height = int(load.height_m or 3000)
    if requested_load_height not in VALID_HEIGHTS:
        return fail("Absprunghöhe (Load) ist ungültig.", "danger")


    # --------------------------------------------------------
    # ✅ Tankpause / Tanken erforderlich (reine Information)
    # --------------------------------------------------------
    # Formular sendet "0/1" (oder "on"); parse_bool ist robust.
    # Speichert nur den Zustand am Load. Keine weitere Logik.
    requested_fuel_required = parse_bool(request.form.get("fuel_required"))

    # ------------------------------------------------------------
    # STARTZEIT / BETRIEBSTAG (NUR actual_time)
    # ------------------------------------------------------------
    time_str = (request.form.get("actual_time_hm") or "").strip()
    date_str = (request.form.get("actual_date") or "").strip()

    old_day = operation_date_from_times(load.actual_time, load.scheduled_time, load.created_at)
    old_airfield_id = int(load.airfield_id)

    new_actual_time = load.actual_time

    if date_str or time_str:
        try:
            base_dt = operation_datetime_from_times(load.actual_time, load.created_at)

            d = (
                datetime.strptime(date_str, "%Y-%m-%d").date()
                if date_str else base_dt.date()
            )
            t = (
                datetime.strptime(time_str, "%H:%M").time()
                if time_str else base_dt.time()
            )

            new_actual_time = datetime(d.year, d.month, d.day, t.hour, t.minute)
        except Exception:
            return fail("Datum/Uhrzeit im Editor ist ungültig.", "danger")

    new_day = operation_date_from_times(new_actual_time, load.scheduled_time, load.created_at)
    day_or_airfield_changed = (
        new_day != old_day or int(new_airfield_id) != old_airfield_id
    )

    # ------------------------------------------------------------
    # Nummerierung bei Tages-/Flugplatzwechsel
    # ------------------------------------------------------------
    if day_or_airfield_changed:
        if load.has_paid_entries or load.has_billed_entries or load.status == "completed":
            flash(
                "Betriebstag oder Flugplatz geändert, aber Load ist gesperrt "
                "(bezahlt/abgerechnet/abgeschlossen). Nummer bleibt unverändert.",
                "warning",
            )
        else:
            load.airfield_id = new_airfield_id
            load.actual_time = new_actual_time
            db.session.flush()

            load.load_number = next_load_number_for_day(
                int(new_airfield_id),
                new_day,
                exclude_load_id=load.id,
            )

            resequence_load_numbers_for_day(old_airfield_id, old_day)
            resequence_load_numbers_for_day(int(new_airfield_id), new_day)

            flash(
                f"Load-Nummer wurde angepasst: {load.load_number} "
                f"(Betriebstag {new_day.strftime('%d.%m.%Y')}).",
                "info",
            )
    else:
        load.actual_time = new_actual_time

    # --------------------------------------------------------
    # Sitze & Einträge
    # --------------------------------------------------------
    existing_by_seat = {e.seat: e for e in load.entries if e.seat is not None}
    paid_seats = {e.seat for e in load.entries if e.seat is not None and getattr(e, "paid", False)}

    status_label_by_code = {
        (s.code or "").strip(): (s.label or s.code or "").strip()
        for s in StatusDefinition.query.filter(StatusDefinition.is_active.is_(True)).all()
    }
    for fallback_code in ("Auffüller Verein", "Auffüller Gast", "Auffüller Partner-Verein"):
        status_label_by_code.setdefault(fallback_code, fallback_code)

    desired = {}

    old_seat_limit = int(load.aircraft.seats or 0) + MAX_EXTRA_SEATS_PER_LOAD
    new_seat_limit = int(new_aircraft.seats or 0) + MAX_EXTRA_SEATS_PER_LOAD
    if new_aircraft_id != load.aircraft_id:
        old_seat_limit = max(old_seat_limit, max(existing_by_seat, default=0))
        for seat, entry in existing_by_seat.items():
            if seat > new_seat_limit and (
                seat in paid_seats or request.form.get(f"seat_{seat}_person", str(entry.person_id))
            ):
                return fail(f"Sitz {seat} passt nicht in das gewählte Flugzeug. Bitte den Sitz vor dem Wechsel freimachen.")

    for seat in range(1, max(old_seat_limit, new_seat_limit) + 1):
        person_id = request.form.get(f"seat_{seat}_person")
        if seat > new_seat_limit and person_id:
            return fail(f"Sitz {seat} passt nicht in das gewählte Flugzeug. Bitte den Sitz vor dem Wechsel freimachen.")
        status_code = (request.form.get(f"seat_{seat}_status_code") or "").strip()
        special_status_id = request.form.get(
            f"seat_{seat}_pricing_special_status_id",
            type=int,
        )
        height_raw = (request.form.get(f"seat_{seat}_height_m") or "").strip()
        height_attempted_raw = (
            request.form.get(f"seat_{seat}_height_attempted") or ""
        ).strip()

        gear_rental = parse_bool(
            request.form.get(f"seat_{seat}_gear_rental")
            or request.form.get(f"seat_{seat}_schirmmiete")
            or request.form.get(f"seat_{seat}_rental")
        )

        if not person_id:
            desired[seat] = None
            continue

        person = Person.query.get(int(person_id))
        if not person:
            return fail(f"Sitz {seat}: Ungültige Person.", "danger")

        if not status_code:
            return fail(f"Sitz {seat}: Status fehlt.", "danger")

        special_status = None
        special_status_name_snapshot = None
        if special_status_id:
            special_status = PricingSpecialStatus.query.get(special_status_id)
            if special_status is None:
                return fail(f"Sitz {seat}: Unbekannter Sonderstatus.", "danger")

            old_entry = existing_by_seat.get(seat)
            unchanged_existing_special = bool(
                old_entry
                and int(old_entry.person_id) == int(person.id)
                and old_entry.pricing_special_status_id == special_status.id
            )
            if not special_status.is_active:
                if not unchanged_existing_special:
                    return fail(
                        f"Sitz {seat}: Nur aktive Sonderstatus können neu ausgewählt werden.",
                        "danger",
                    )
                special_status_name_snapshot = (
                    old_entry.pricing_special_status_name_snapshot
                    or special_status.name
                )
            else:
                special_status_name_snapshot = special_status.name

        is_special_status_selection = bool(
            special_status
            and status_code
            == f"{PRICING_SPECIAL_STATUS_VALUE_PREFIX}{special_status.id}"
        )
        if special_status_id and not is_special_status_selection:
            return fail(f"Sitz {seat}: Status und Sonderstatus stimmen nicht überein.", "danger")
        if is_special_status_selection:
            status_code = special_status.name
        else:
            # Serverseitig hart absichern: Für Schüler/AFF-Schüler/Tandemgast
            # darf niemals Schirmmiete gesetzt bleiben.
            if _is_gear_rental_forbidden_status(status_code):
                gear_rental = False

            status_label = status_label_by_code.get(status_code, status_code)
            slot_for_person = _slot_for_person(person)
            if not _status_allowed_for_person_and_slot(
                status_code, status_label, person, slot_for_person
            ):
                return fail(f"Sitz {seat}: Status passt nicht zur Person.", "danger")

        if not height_raw:
            if height_attempted_raw:
                try:
                    attempted_height = int(height_attempted_raw)
                except Exception:
                    attempted_height = None
                if attempted_height is not None:
                    status_label = status_display_label(
                        normalize_status_code(status_code)
                    ) or status_code
                    return fail(
                        f"Sitz {seat}: {status_label}: Absprunghöhe "
                        f"{attempted_height} m ist laut Preismatrix nicht zulässig.",
                        "danger",
                    )
                return fail(f"Sitz {seat}: Absprunghöhe nicht zulässig.", "danger")
            return fail(f"Sitz {seat}: Absprunghöhe fehlt.", "danger")
        try:
            height_m = int(height_raw)
        except Exception:
            return fail(f"Sitz {seat}: Absprunghöhe ungültig.", "danger")
        if height_m not in VALID_HEIGHTS:
            return fail(f"Sitz {seat}: Unbekannte Absprunghöhe {height_m}.", "danger")

        existing_entry_for_height = existing_by_seat.get(seat)
        height_or_status_changed = (
            existing_entry_for_height is None
            or int(existing_entry_for_height.height_m) != height_m
            or normalize_status_code(existing_entry_for_height.status_code)
            != normalize_status_code(status_code)
            or existing_entry_for_height.pricing_special_status_id
            != (special_status.id if special_status else None)
        )
        if height_or_status_changed:
            height_ok, height_reason = _entry_height_matrix_check(
                load, status_code, height_m, special_status_id
            )
            if not height_ok:
                return fail(f"Sitz {seat}: {height_reason}", "danger")

        is_aff_status = normalize_status_code(status_code) in (
            "Schueler-Aff-1",
            "Schueler-Aff-2",
        )
        aff_repeat = (
            bool(parse_bool(request.form.get(f"seat_{seat}_is_aff_repeat")))
            if is_aff_status
            else False
        )
        old_entry_for_aff = existing_by_seat.get(seat)
        # Gespeicherte Sprungart erhalten: ein bestehender Einzelsprung bleibt
        # Einzelsprung, auch wenn inzwischen eine AFF-Kursrechnung existiert.
        aff_single = None
        if is_aff_status:
            aff_single = bool(
                old_entry_for_aff is not None
                and int(old_entry_for_aff.person_id) == int(person.id)
                and normalize_status_code(old_entry_for_aff.status_code)
                == normalize_status_code(status_code)
                and bool(old_entry_for_aff.is_aff_single)
                and not aff_repeat
            )
        desired[seat] = {
            "person": person,
            "status": status_code,
            "is_aff_repeat": aff_repeat,
            "is_aff_single": aff_single,
            "is_pricing_special_status_selection": is_special_status_selection,
            "pricing_special_status": special_status,
            "pricing_special_status_name_snapshot": special_status_name_snapshot,
            "height": height_m,
            "gear_rental": gear_rental,
        }

    # --------------------------------------------------------
    # AFF ohne Kursrechnung: nach bewusster Bestätigung als einzelnen
    # kostenpflichtigen Sprung (is_aff_single=True, keine Wiederholung)
    # übernehmen. Bestehende Sprungarten bleiben erhalten.
    # --------------------------------------------------------
    from app.services.jump_balance import (
        AFF_WARNING_NO_COURSE,
        get_aff_entitlement,
    )

    aff_status_codes = ("Schueler-Aff-1", "Schueler-Aff-2")
    for aff_seat, aff_data in list(desired.items()):
        if aff_data is None:
            continue
        if normalize_status_code(aff_data["status"]) not in aff_status_codes:
            continue
        old_aff = existing_by_seat.get(aff_seat)
        unchanged_aff = bool(
            old_aff
            and int(old_aff.person_id) == int(aff_data["person"].id)
            and normalize_status_code(old_aff.status_code)
            == normalize_status_code(aff_data["status"])
            and bool(old_aff.is_aff_repeat) == bool(aff_data["is_aff_repeat"])
            and bool(old_aff.is_aff_single) == bool(aff_data["is_aff_single"])
        )
        if unchanged_aff:
            continue
        if get_aff_entitlement(aff_data["person"].id) > 0:
            # Mit Kurs: regulärer Kurssprung oder Wiederholung (nie Einzelsprung).
            aff_data["is_aff_single"] = False
            continue
        # Ohne Kurs: Wiederholung ist nicht möglich, nur einzelner Sprung.
        aff_data["is_aff_repeat"] = False
        if parse_bool(request.form.get(f"seat_{aff_seat}_aff_confirm")):
            aff_data["is_aff_single"] = True
        else:
            return fail(AFF_WARNING_NO_COURSE, "warning")

    # Niemals beide Kennzeichnungen gleichzeitig setzen.
    for aff_data in desired.values():
        if aff_data is not None and aff_data["is_aff_repeat"]:
            aff_data["is_aff_single"] = False

    # --------------------------------------------------------
    # Normaler Schülersprung ohne vollständige klassische Kursrechnung:
    # bewusste Bestätigung erforderlich (bestehendes Warnmuster).
    # --------------------------------------------------------
    from app.services.jump_balance import (
        CLASSIC_STUDENT_STATUS,
        CLASSIC_WARNING_NO_COURSE,
        get_course_quotas,
    )

    classic_quotas_cache: dict[int, dict] = {}
    for student_seat, student_data in desired.items():
        if student_data is None:
            continue
        if normalize_status_code(student_data["status"]) != CLASSIC_STUDENT_STATUS:
            continue
        old_student = existing_by_seat.get(student_seat)
        unchanged_student = bool(
            old_student
            and int(old_student.person_id) == int(student_data["person"].id)
            and normalize_status_code(old_student.status_code)
            == CLASSIC_STUDENT_STATUS
        )
        if unchanged_student:
            continue
        if parse_bool(request.form.get(f"seat_{student_seat}_student_confirm")):
            continue
        person_id = int(student_data["person"].id)
        quotas = classic_quotas_cache.get(person_id)
        if quotas is None:
            quotas = get_course_quotas(person_id)
            classic_quotas_cache[person_id] = quotas
        if any(int(quota.entitlement) > 0 for quota in quotas.values()):
            continue
        return fail(CLASSIC_WARNING_NO_COURSE, "warning")

    # --------------------------------------------------------
    # Geschäftsregeln vor dem Speichern prüfen
    # --------------------------------------------------------
    requested_extra_seats = max(0, min(MAX_EXTRA_SEATS_PER_LOAD, parse_int(request.form.get("extra_seats_ui")) or 0))

    validation_entries = [
        (seat, data["status"], data["height"])
        for seat, data in desired.items()
        if data is not None
    ]
    base_capacity = int(new_aircraft.seats or 0)
    highest_desired_seat = max((seat for seat, _, _ in validation_entries), default=0)
    desired_extra_seats = max(0, min(MAX_EXTRA_SEATS_PER_LOAD, highest_desired_seat - base_capacity))
    effective_capacity = base_capacity + max(requested_extra_seats, desired_extra_seats)

    existing_state = {
        int(entry.seat): (int(entry.person_id), normalize_status_code(entry.status_code),
                          int(entry.height_m), bool(entry.gear_rental),
                          bool(entry.is_aff_repeat), bool(entry.is_aff_single),
                          entry.pricing_special_status_id)
        for entry in load.entries if entry.seat is not None and entry.person_id
    }
    desired_state = {
        seat: (int(data["person"].id), normalize_status_code(data["status"]),
               int(data["height"]), bool(data["gear_rental"]),
               bool(data["is_aff_repeat"]), bool(data["is_aff_single"]),
               data["pricing_special_status"].id
               if data["pricing_special_status"] else None)
        for seat, data in desired.items() if data is not None
    }
    changed = (
        existing_state != desired_state
        or original_metadata != (requested_load_height, new_actual_time, bool(requested_fuel_required))
        or new_aircraft_id != load.aircraft_id
    )
    rule_seats = [
        RuleSeat(
            seat,
            int(data["person"].id),
            data["status"],
            is_special_status=data["is_pricing_special_status_selection"],
        )
        for seat, data in desired.items() if data is not None
    ]
    legacy_rule_seats = [
        RuleSeat(
            int(seat or 0),
            None,
            data["status"],
            is_special_status=data["is_pricing_special_status_selection"],
        )
        for seat, data in desired.items() if data is not None
    ]
    validation_result = validate_complete_load(
        legacy_rule_seats if not changed else rule_seats,
        base_capacity,
        capacity_override=effective_capacity,
        legacy=not changed,
    )
    ok_rules = validation_result.state is LoadValidationState.VALID
    rule_errors = _format_load_rule_violations(validation_result)
    if not changed and not ok_rules:
        validation_result = validate_complete_load(
            rule_seats,
            base_capacity,
            capacity_override=effective_capacity,
            legacy=False,
        )
        ok_rules = validation_result.state is LoadValidationState.VALID
        rule_errors = _format_load_rule_violations(validation_result)
    if changed and ok_rules and paid_seats:
        effective_entries = [
            (seat, data["status"], data["height"])
            for seat, data in desired.items() if data is not None and seat not in paid_seats
        ]
        effective_rule_seats = [
            RuleSeat(
                seat,
                int(data["person"].id),
                data["status"],
                is_special_status=data["is_pricing_special_status_selection"],
            )
            for seat, data in desired.items() if data is not None and seat not in paid_seats
        ]
        for seat in paid_seats:
            entry = existing_by_seat[seat]
            effective_entries.append((int(seat), entry.status_code, int(entry.height_m)))
            effective_rule_seats.append(
                RuleSeat(
                    int(seat),
                    int(entry.person_id),
                    entry.status_code,
                    is_special_status=entry.pricing_special_status_id is not None,
                )
            )
        validation_result = validate_complete_load(
            effective_rule_seats,
            base_capacity,
            capacity_override=effective_capacity,
            legacy=False,
        )
        ok_rules = validation_result.state is LoadValidationState.VALID
        rule_errors = _format_load_rule_violations(validation_result)
    if not ok_rules:
        # Doppelte Meldungen vermeiden, Reihenfolge beibehalten.
        deduped = []
        seen = set()
        for msg in rule_errors:
            key = (msg or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            deduped.append(key)
        return fail(" | ".join(deduped), "danger")

    # --------------------------------------------------------
    # Kurskontingent (Phase 6): serverseitige Prüfung VOR dem Schreiben.
    # Bezahlte Sitze sind unverändert und werden nicht erneut geprüft.
    # --------------------------------------------------------
    from app.services.jump_balance import validate_course_quota_for_save

    quota_existing = [
        (seat, entry.person_id, entry.status_code)
        for seat, entry in existing_by_seat.items()
        if seat not in paid_seats
    ]
    quota_desired = [
        (seat, data["person"].id, data["status"])
        for seat, data in desired.items()
        if data is not None and seat not in paid_seats
    ]
    quota_error = validate_course_quota_for_save(quota_existing, quota_desired)
    if quota_error:
        return fail(quota_error)

    # AFF-Kontingent (Phase 7): reguläre Sprünge + Wiederholungen (phasengebunden).
    from app.services.jump_balance import validate_aff_quota_for_save

    aff_existing = [
        (
            seat,
            entry.person_id,
            entry.status_code,
            bool(entry.is_aff_repeat),
            bool(entry.is_aff_single),
        )
        for seat, entry in existing_by_seat.items()
        if seat not in paid_seats
    ]
    aff_desired = [
        (
            seat,
            data["person"].id,
            data["status"],
            bool(data["is_aff_repeat"]),
            bool(data["is_aff_single"]),
        )
        for seat, data in desired.items()
        if data is not None and seat not in paid_seats
    ]
    aff_error = validate_aff_quota_for_save(aff_existing, aff_desired)
    if aff_error:
        return fail(aff_error)

    # Warnhinweise für kostenpflichtige AFF-Sprünge (bewusste Bestätigung nötig).
    from app.services.jump_balance import get_aff_repeat_warning_for_save

    aff_confirmed_seats = {
        int(seat)
        for seat, *_rest in aff_desired
        if parse_bool(request.form.get(f"seat_{seat}_aff_confirm"))
    }
    aff_warning = get_aff_repeat_warning_for_save(
        aff_existing, aff_desired, aff_confirmed_seats
    )
    if aff_warning:
        return fail(aff_warning, "warning")

    # --------------------------------------------------------
    # Jetzt schreiben wir wirklich
    # --------------------------------------------------------
    try:
        load.height_m = requested_load_height
        load.aircraft_id = new_aircraft_id
        
        # ✅ Tankpause speichern (reine Information)
        load.fuel_required = bool(requested_fuel_required)

        for seat, new in desired.items():
            old = existing_by_seat.get(seat)

            if new is None:
                if old and seat not in paid_seats:
                    db.session.delete(old)
                continue

            if old:
                if seat in paid_seats:
                    continue
                old.person_id = new["person"].id
                old.status_code = new["status"]
                if new["is_pricing_special_status_selection"]:
                    old.status_definition = None
                old.height_m = new["height"]
                if hasattr(old, "gear_rental"):
                    old.gear_rental = new["gear_rental"]
                old.is_aff_repeat = bool(new["is_aff_repeat"])
                old.is_aff_single = new["is_aff_single"]
                previous_special_status_id = old.pricing_special_status_id
                old.pricing_special_status = new["pricing_special_status"]
                old.pricing_special_status_name_snapshot = (
                    new["pricing_special_status_name_snapshot"]
                )
                if previous_special_status_id != (
                    new["pricing_special_status"].id
                    if new["pricing_special_status"]
                    else None
                ):
                    old.pricing_special_status_price_snapshot_eur = None
            else:
                entry = LoadEntry(
                    load_id=load.id,
                    person_id=new["person"].id,
                    seat=seat,
                    status_code=new["status"],
                    height_m=new["height"],
                    pricing_special_status=new["pricing_special_status"],
                    pricing_special_status_name_snapshot=(
                        new["pricing_special_status_name_snapshot"]
                    ),
                    is_aff_repeat=bool(new["is_aff_repeat"]),
                    is_aff_single=new["is_aff_single"],
                )
                if hasattr(entry, "gear_rental"):
                    entry.gear_rental = new["gear_rental"]
                db.session.add(entry)

        db.session.commit()
        flash("Load gespeichert.", "success")
        return redirect_back()

    except Exception as e:
        db.session.rollback()
        flash(f"Fehler beim Speichern des Loads: {e}", "danger")
        return redirect_back()


# ============================================================
# BLOCK 10 — DEBUG / DIAGNOSE
# ============================================================
@bp_load.route("/debug")
def debug_loads():
    persons = Person.query.order_by(Person.first_name.asc(), Person.last_name.asc()).all()
    loads = Load.query.order_by(Load.id.desc()).all()
    aircrafts = Aircraft.query.order_by(Aircraft.registration.asc()).all()
    airfields = Flugplatz.query.order_by(Flugplatz.name.asc()).all()
    status_defs = StatusDefinition.query.order_by(StatusDefinition.sort_order.asc()).all()
    return render_template(
        "load/debug.html",
        persons=persons,
        loads=loads,
        aircrafts=aircrafts,
        airfields=airfields,
        status_defs=status_defs,
    )

# ============================================================
# BLOCK 11 — STATISTIK (nur durchgeführte Loads)
# - Filterbar: Zeitraum, Flugplatz, Flugzeug, Person, Status, Schirmmiete, Orga, Tanken
# - Datenbasis: durchgeführte Loads (Load.status == "completed")
# - Sprungpreise: BillingService (rechnungsunabhängig)
# - Orga/Schirmmiete: getrennte Blöcke, aus Loads/Entries abgeleitet
#   (mit Tages-Cap-Logik für Schirmmiete, wenn max_count gesetzt ist)
# - Export: CSV + Excel (Pivot-fähig, Flat-Table mit row_type/item_type)
# ============================================================

from datetime import datetime, date, time as dtime
from decimal import Decimal
from io import BytesIO
import csv
from typing import Optional

from sqlalchemy.orm import joinedload, selectinload


STATISTICS_TRAINING_GROUPS = {
    "__training_classic__": {
        "label": "Klassische Ausbildung Kurs gesamt",
        "codes": TRAINING_STATUSES,
        "aff_kind": None,
        "visible": True,
    },
    "__training_aff__": {
        "label": "AFF-Ausbildung gesamt",
        "codes": frozenset(AFF_STATUS_CODES),
        "aff_kind": None,
        "visible": True,
    },
    "__training_student_plain__": {
        "label": "Normale Schülersprünge ohne Kurs",
        "codes": frozenset({"Schüler"}),
        "aff_kind": None,
        "visible": True,
    },
    "__training_all__": {
        "label": "Alle Ausbildungssprünge",
        "codes": frozenset(STUDENT_STATUSES),
        "aff_kind": None,
        "visible": True,
    },
    # Legacy-Parameter bleiben auswertbar, werden aber nicht mehr angeboten.
    "__training_aff_repeat__": {
        "label": "AFF-Wiederholungen",
        "codes": frozenset(AFF_STATUS_CODES),
        "aff_kind": "repeat",
        "visible": False,
    },
    "__training_aff_single__": {
        "label": "AFF-Einzelsprünge",
        "codes": frozenset(AFF_STATUS_CODES),
        "aff_kind": "single",
        "visible": False,
    },
}

STATISTICS_TRAINING_STATUS_LABELS = {
    "Schüler": "Normale Schülersprünge ohne Kurs",
    "Schüler Ek 1": "EK1",
    "Schüler Ek 2": "EK2",
    "Schüler Ergänz 4": "Ergänz4",
    "Schüler GK 6": "GK6",
    "Schueler-Aff-1": "AFF-1",
    "Schueler-Aff-2": "AFF-2",
}


def _statistics_status_selections(args) -> list[tuple[frozenset[str], str | None]]:
    """Zentrale, von SQL und Python-Matcher gemeinsam genutzte Statusauswahl."""
    if hasattr(args, "getlist"):
        raw_values = args.getlist("status_code")
    else:
        single = args.get("status_code")
        raw_values = [single] if single else []

    selections: list[tuple[frozenset[str], str | None]] = []
    seen = set()
    for raw in raw_values:
        token = (raw or "").strip()
        if not token:
            continue
        group = STATISTICS_TRAINING_GROUPS.get(token)
        if group is None:
            selection = (frozenset({normalize_status_code(token)}), None)
        else:
            selection = (group["codes"], group["aff_kind"])
        if selection not in seen:
            seen.add(selection)
            selections.append(selection)
    return selections


def _training_statistics_filter_active(args) -> bool:
    """True für Gruppen- und Einzelstatus des Ausbildungsstatistikmodus."""
    if hasattr(args, "getlist"):
        raw_values = args.getlist("status_code")
    else:
        single = args.get("status_code")
        raw_values = [single] if single else []
    for raw in raw_values:
        token = (raw or "").strip()
        if not token:
            continue
        if token in STATISTICS_TRAINING_GROUPS:
            return True
        if normalize_status_code(token) in STUDENT_STATUSES:
            return True
    return False


def _statistics_status_code_variants(codes: frozenset[str]) -> set[str]:
    """Kanonische Codes und bereits vorhandene Aliasse für die SQL-Vorfilterung."""
    variants = set(codes)
    for alias, canonical in CANONICAL.items():
        if canonical in codes:
            variants.add(alias)
    return variants


def _statistics_status_sql_condition(selections):
    conditions = []
    for codes, aff_kind in selections:
        condition = LoadEntry.status_code.in_(_statistics_status_code_variants(codes))
        if aff_kind == "repeat":
            condition = and_(condition, LoadEntry.is_aff_repeat.is_(True))
        elif aff_kind == "single":
            condition = and_(
                condition,
                or_(
                    LoadEntry.is_aff_repeat.is_(False),
                    LoadEntry.is_aff_repeat.is_(None),
                ),
                LoadEntry.is_aff_single.is_(True),
            )
        conditions.append(condition)
    return or_(*conditions) if conditions else None


def _statistics_id_selection(args, name: str) -> tuple[int, ...]:
    """Liest eine ID-Mehrfachauswahl zentral, validiert und dedupliziert sie."""
    if hasattr(args, "getlist"):
        raw_values = args.getlist(name)
    else:
        single = args.get(name)
        raw_values = [single] if single is not None else []

    selected: set[int] = set()
    for raw in raw_values:
        token = str(raw or "").strip()
        if not token:
            continue
        try:
            value = int(token)
        except (TypeError, ValueError):
            abort(400, description=f"Ungültige ID für {name}: {token}")
        if value <= 0:
            abort(400, description=f"Ungültige ID für {name}: {token}")
        selected.add(value)
    return tuple(sorted(selected))


STATISTICS_COLLAPSIBLE_BLOCK_IDS = (
    "loads",
    "ranking",
    "positions",
    "invoices",
    "rental",
    "orga",
)


def _statistics_collapsed_block_ids(args) -> list[str]:
    """Liest ausschließlich bekannte Darstellungs-IDs, ohne Statistikfilter zu verändern."""
    requested = {
        str(value or "").strip()
        for value in args.getlist("collapsed")
    }
    return [
        block_id
        for block_id in STATISTICS_COLLAPSIBLE_BLOCK_IDS
        if block_id in requested
    ]


def _statistics_url_with_args(endpoint: str, args) -> str:
    """Erzeugt eine URL ohne Verlust wiederholter Query-Parameter."""
    pairs = []
    for key in args.keys():
        values = args.getlist(key) if hasattr(args, "getlist") else [args.get(key)]
        pairs.extend((key, value) for value in values if value is not None)
    query = urlencode(pairs)
    return url_for(endpoint) + (f"?{query}" if query else "")


def _build_stats_query(args):
    """
    Query für completed Loads + optionale Filter.
    WICHTIG:
    - Entry-Filter werden per Join angewendet, aber Datenbasis bleibt Load.
    - Kein InvoiceItem Join in der Basis-Query (Statistik rechnungsunabhängig).
    """
    q = (
        Load.query
        .filter(Load.status == "completed")
        .options(
            joinedload(Load.airfield),
            joinedload(Load.aircraft),
            # entries + person in einem Rutsch (verhindert N+1)
            selectinload(Load.entries).selectinload(LoadEntry.person),
        )
    )

    # Zeitraum (effective time = actual_time else created_at)
    from_d = _parse_date_ymd(args.get("from"))
    to_d = _parse_date_ymd(args.get("to"))
    dt_from, dt_to = _dt_range(from_d, to_d)

    if dt_from or dt_to:
        eff = db.func.coalesce(Load.actual_time, Load.created_at)
        if dt_from:
            q = q.filter(eff >= dt_from)
        if dt_to:
            q = q.filter(eff <= dt_to)

    # Flugplatz / Flugzeug: OR innerhalb der Dimension, AND zwischen beiden.
    airfield_ids = _statistics_id_selection(args, "airfield_id")
    if airfield_ids:
        q = q.filter(Load.airfield_id.in_(airfield_ids))

    aircraft_ids = _statistics_id_selection(args, "aircraft_id")
    if aircraft_ids:
        q = q.filter(Load.aircraft_id.in_(aircraft_ids))

    # Tanken
    tank = (args.get("tanken") or "").strip().lower()
    if tank in ("1", "true", "on", "ja", "yes"):
        q = q.filter(Load.fuel_required.is_(True))
    elif tank in ("0", "false", "off", "nein", "no"):
        q = q.filter(Load.fuel_required.is_(False))

    # Entry-basierte Filter (join nur wenn gebraucht)
    person_ids = _statistics_id_selection(args, "person_id")

    status_selections = _statistics_status_selections(args)

    gear_raw = (args.get("gear_rental") or "").strip().lower()
    gear_filter_active = bool(gear_raw)
    want_gear = gear_raw in ("1", "true", "on", "ja", "yes")

    if person_ids or status_selections or gear_filter_active:
        q = q.join(LoadEntry, LoadEntry.load_id == Load.id)
        if person_ids:
            q = q.filter(LoadEntry.person_id.in_(person_ids))
        if status_selections:
            q = q.filter(_statistics_status_sql_condition(status_selections))
        if gear_filter_active:
            q = q.filter(LoadEntry.gear_rental.is_(True if want_gear else False))

    # Orga-Filter: als Load-Filter (berechnete Orga) wird später angewendet,
    # damit wir keine Rechnungs-Abhängigkeit in die Basis-Query bringen.

    q = q.distinct().order_by(Load.actual_time.desc().nullslast(), Load.created_at.desc())
    return q


def _make_entry_matcher(args):
    """Predicate: nur Entries, die den aktuellen Entry-Filtern entsprechen."""
    person_ids = _statistics_id_selection(args, "person_id")

    status_selections = _statistics_status_selections(args)

    gear_raw = (args.get("gear_rental") or "").strip().lower()
    gear_filter_active = bool(gear_raw)
    want_gear = gear_raw in ("1", "true", "on", "ja", "yes")

    def entry_matches(e: LoadEntry) -> bool:
        if person_ids and int(getattr(e, "person_id", 0) or 0) not in person_ids:
            return False
        if status_selections:
            status_code = normalize_status_code(getattr(e, "status_code", ""))
            is_repeat = bool(getattr(e, "is_aff_repeat", False))
            is_single = bool(getattr(e, "is_aff_single", False)) and not is_repeat
            if not any(
                status_code in codes
                and (
                    aff_kind is None
                    or (aff_kind == "repeat" and is_repeat)
                    or (aff_kind == "single" and is_single)
                )
                for codes, aff_kind in status_selections
            ):
                return False
        if gear_filter_active:
            if bool(getattr(e, "gear_rental", False)) != bool(want_gear):
                return False
        return True

    return entry_matches


def _compute_extras_from_completed_loads(
    loads: list[Load],
    args,
    *,
    restrict_person_ids: set[int] | None = None,
):
    """
    Berechnet Zusatzpositionen getrennt:
      - Schirmmiete (mit Tages-Cap, wenn max_count gesetzt) → PRO PERSON
      - Orga (optional pro Tag, wenn BillingService 'mode' dies so signalisiert) → PRO PERSON
    Datenquelle: Loads/Entries (Statistik bleibt rechnungsunabhängig).
    
    WICHTIG: Schirmmiete-Cap wird pro Person angewendet, nicht global über alle Personen.
    Dies matched die Abrechnung-Logik (billing.py Zeile 2176-2200).

    Rückgabe:
      (filtered_loads, rental_items, orga_items,
       rental_sum_net, rental_sum_vat, rental_sum_gross,
       orga_sum_net, orga_sum_vat, orga_sum_gross)

    restrict_person_ids:
      Optionale Statistik-Filtermenge (person_id-Set) für den Zusatzpositions-
      filter (`extra_type`, Pass 2). Wird zusätzlich zu den bestehenden
      Entry-Filtern (`_make_entry_matcher`) angewendet.
    """
    entry_matches = _make_entry_matcher(args)
    if restrict_person_ids is not None:
        _base_entry_matches = entry_matches

        def entry_matches(e: LoadEntry) -> bool:
            return (
                _base_entry_matches(e)
                and int(getattr(e, "person_id", 0) or 0) in restrict_person_ids
            )

    # Deterministische Reihenfolge für Loads (MUSS VOR DER ENTRY-SAMMLUNG SEIN)
    loads_sorted = sorted(
        loads,
        key=lambda l: (getattr(l, "actual_time", None) or getattr(l, "created_at", None) or datetime.min)
    )

    # Sammle alle Entries und gruppiere nach Person
    all_entries: list[LoadEntry] = []
    by_person = defaultdict(list)
    
    for l in loads_sorted:
        for e in (getattr(l, "entries", None) or []):
            all_entries.append(e)
            by_person[e.person_id].append(e)

    # Berechne Zusatzpositionen PRO PERSON (wie Abrechnung)
    all_rental_items = []
    all_orga_items = []
    total_rental_sum_net = Decimal("0.00")
    total_rental_sum_vat = Decimal("0.00")
    total_rental_sum_gross = Decimal("0.00")
    total_orga_sum_net = Decimal("0.00")
    total_orga_sum_vat = Decimal("0.00")
    total_orga_sum_gross = Decimal("0.00")
    
    for person_id, person_entries in by_person.items():
        if not person_entries:
            continue
        
        # Filtere person_entries durch entry_matches
        filtered_entries = [e for e in person_entries if entry_matches(e)]
        
        if not filtered_entries:
            continue
        
        # Rufe compute_extras_for_entries PRO PERSON auf (Schirmmiete-Cap wird pro Person angewendet)
        extras = BillingService.compute_extras_for_entries(
            filtered_entries,
            entry_matches=None,  # Bereits gefiltert oben
            include_rental_items=True,
            include_orga_items=True,
        )
        
        # Aggregiere die Results
        all_rental_items.extend(extras["rental_items"])
        all_orga_items.extend(extras["orga_items"])
        total_rental_sum_net += Decimal(str(extras.get("rental_sum_net") or "0.00"))
        total_rental_sum_vat += Decimal(str(extras.get("rental_sum_vat") or "0.00"))
        total_rental_sum_gross += Decimal(str(extras.get("rental_sum_gross") or "0.00"))
        total_orga_sum_net += Decimal(str(extras.get("orga_sum_net") or "0.00"))
        total_orga_sum_vat += Decimal(str(extras.get("orga_sum_vat") or "0.00"))
        total_orga_sum_gross += Decimal(str(extras.get("orga_sum_gross") or "0.00"))
    
    rental_items = all_rental_items
    orga_items = all_orga_items
    rental_sum_net = total_rental_sum_net
    rental_sum_vat = total_rental_sum_vat
    rental_sum_gross = total_rental_sum_gross
    orga_sum_net = total_orga_sum_net
    orga_sum_vat = total_orga_sum_vat
    orga_sum_gross = total_orga_sum_gross

    return (
        loads_sorted,
        rental_items, orga_items,
        rental_sum_net, rental_sum_vat, rental_sum_gross,
        orga_sum_net, orga_sum_vat, orga_sum_gross
    )


def _invoice_payment_state_code(
    is_paid: bool | None,
    payment_method: str | None,
    payment_state: str | None,
) -> str:
    if bool(is_paid):
        return INVOICE_PAYMENT_STATE_PAID

    raw_state = (payment_state or "").strip().lower()
    if raw_state in INVOICE_PAYMENT_STATES:
        if raw_state == INVOICE_PAYMENT_STATE_PAID:
            return INVOICE_PAYMENT_STATE_OPEN
        return raw_state

    if (payment_method or "").strip().lower() == "sepa":
        return INVOICE_PAYMENT_STATE_SEPA_PENDING
    return INVOICE_PAYMENT_STATE_OPEN


def _invoice_status_label(
    is_paid: bool | None,
    payment_method: str | None,
    payment_state: str | None,
) -> str:
    state = _invoice_payment_state_code(is_paid, payment_method, payment_state)
    mapping = {
        INVOICE_PAYMENT_STATE_OPEN: "offen",
        INVOICE_PAYMENT_STATE_SEPA_PENDING: "sepa vorgemerkt",
        INVOICE_PAYMENT_STATE_SEPA_EXPORTED: "sepa exportiert",
        INVOICE_PAYMENT_STATE_PAID: "bezahlt",
        INVOICE_PAYMENT_STATE_SEPA_RETURNED: "ruecklastschrift",
    }
    return mapping.get(state, "offen")


def _invoice_number_missing_label() -> str:
    return "noch nicht abgerechnet"


def _format_statistics_invoice_label(invoice) -> str:
    """Zentrale Billing-Bezeichnung mit dem bisherigen Statistik-Fallback."""
    try:
        seq_number = getattr(invoice, "seq_number", None)
        if seq_number is None or int(seq_number) <= 0:
            return _invoice_number_missing_label()
        year = getattr(invoice, "invoice_year", None)
        if not year:
            year = getattr(getattr(invoice, "created_at", None), "year", None)
        if not year:
            return _invoice_number_missing_label()
        return format_invoice_label(invoice)
    except Exception:
        return _invoice_number_missing_label()


def _invoice_number_label(
    invoice_year,
    seq_number,
    created_at=None,
    document_type=None,
    membership_year=None,
    is_manual: bool = False,
) -> str:
    """Sichtbare Rechnungsnummer aus Rechnungsjahr + Nummer (nie aus Invoice.id).

    Ohne Nummer (z. B. nicht abgerechnet) erscheint der Platzhalter.
    """
    try:
        if seq_number is None or int(seq_number) <= 0:
            return _invoice_number_missing_label()
        year = invoice_year or (created_at.year if created_at else None)
        if not year:
            return _invoice_number_missing_label()
        return compose_invoice_label(
            int(year), int(seq_number), document_type, membership_year, bool(is_manual)
        )
    except Exception:
        return _invoice_number_missing_label()


def _invoice_payment_split_label(payment_method: str | None, prepaid_voucher_amount) -> str:
    onsite_label = _invoice_payment_label(payment_method) if payment_method else ""
    try:
        prepaid = Decimal(str(prepaid_voucher_amount or "0"))
    except Exception:
        prepaid = Decimal("0.00")
    if prepaid > 0:
        if onsite_label:
            return f"{onsite_label} + Vorkasse / Gutschein"
        return "Vorkasse / Gutschein"
    return onsite_label or "—"


def _manual_status_codes_for_person(person: Person | None) -> set[str]:
    codes: set[str] = set()
    if not person:
        return codes

    if bool(getattr(person, "is_member", False)):
        codes.add("Verein")
    elif bool(getattr(person, "is_partner_verein", False)):
        codes.add("Partner-Verein")
    elif bool(getattr(person, "is_tandem_guest", False)):
        codes.add("G-TD")
    else:
        codes.add("Gast")

    if bool(getattr(person, "is_student", False)):
        codes.add("Schüler")
    if bool(getattr(person, "is_aff_student", False)):
        codes.add("Schueler-Aff-1")
        codes.add("Schüler")
    if bool(getattr(person, "is_teacher", False)):
        codes.add("Lehrer")
    if bool(getattr(person, "is_aff_teacher", False)):
        codes.add("Aff-Lehrer")
    if bool(getattr(person, "is_video", False)):
        codes.add("Video")
    if bool(getattr(person, "is_tandemmaster", False)):
        codes.add("TD")

    return codes


def _manual_invoice_number_label(invoice: Invoice) -> str:
    return _format_statistics_invoice_label(invoice)


def _statistics_manual_category(invoice, item) -> str:
    """Fachkategorie einer bereits gefilterten manuellen Rechnungsposition."""
    code = (getattr(item, "manual_position_code", "") or "").strip()
    source = (getattr(item, "item_source", "") or "").strip().lower()
    document_type = (getattr(invoice, "document_type", "") or "").strip().lower()
    items = list(getattr(invoice, "items", None) or [item])
    invoice_codes = {
        (getattr(other, "manual_position_code", "") or "").strip()
        for other in items
    }
    course_codes = FULL_COURSE_CODES | DEPOSIT_COURSE_CODES
    has_course = bool(invoice_codes.intersection(course_codes))
    has_membership = document_type == "membership" or "membership" in invoice_codes

    if (
        getattr(item, "load_entry_id", None) is not None
        or getattr(item, "load_entry", None) is not None
        or source != "manual"
        or document_type not in {"", "invoice", "membership"}
        or (has_course and has_membership)
    ):
        return "review"
    if code in DEPOSIT_COURSE_CODES:
        return "deposits"
    if code in FULL_COURSE_CODES:
        # Ein fehlender pricing_period_id ändert einen gültigen Kurscode nicht.
        return "courses"
    if code == "membership":
        return "membership"
    if code == "manual":
        # Wie in der zentralen Rechnungsart ist eine Periode bei einer reinen
        # manuellen Rechnung unklar; zusätzliche Positionen neben Kurs/Beitrag
        # bleiben dagegen eigenständig generische manuelle Positionen.
        if getattr(invoice, "pricing_period_id", None) is not None and not (
            has_course or has_membership
        ):
            return "review"
        return "manual"
    return "review"


def _build_manual_invoice_item_rows(args) -> list[dict]:
    from_d = _parse_date_ymd(args.get("from"))
    to_d = _parse_date_ymd(args.get("to"))
    dt_from, dt_to = _dt_range(from_d, to_d)

    person_ids = _statistics_id_selection(args, "person_id")
    airfield_ids = _statistics_id_selection(args, "airfield_id")
    aircraft_ids = _statistics_id_selection(args, "aircraft_id")
    if (airfield_ids or aircraft_ids) and not person_ids:
        return []

    if hasattr(args, "getlist"):
        status_filters = {
            (s or "").strip()
            for s in args.getlist("status_code")
            if (s or "").strip()
        }
    else:
        single_status = (args.get("status_code") or "").strip()
        status_filters = {single_status} if single_status else set()

    # Neue Ausbildungsgruppen betreffen ausschließlich LoadEntries. Für manuelle
    # Finanzpositionen bleiben die bisherige Personen-/Datumslogik und Finanzzeilen
    # erhalten; die Gruppen-Tokens sind keine manuellen Statuscodes.
    status_filters = {
        code for code in status_filters
        if code not in STATISTICS_TRAINING_GROUPS
    }

    # Nur Positionen ohne LoadEntry-Bezug sind flugplatzunabhängig. Bei einem
    # Flugplatz-/Flugzeugfilter ohne Personenauswahl wurde oben bereits
    # zurückgegeben; mit Personenauswahl bleibt deren Finanzscope erhalten.
    q = (
        Invoice.query
        .options(
            joinedload(Invoice.person),
            selectinload(Invoice.items).selectinload(InvoiceItem.load_entry),
        )
        .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .filter(
            Invoice.is_deleted.is_(False),
            Invoice.stage == "final",
            InvoiceItem.load_entry_id.is_(None),
        )
        .distinct()
    )

    rows: list[dict] = []
    for inv in q.all():
        person = getattr(inv, "person", None)
        if person_ids and int(getattr(inv, "person_id", 0) or 0) not in person_ids:
            continue

        status_codes = _manual_status_codes_for_person(person)
        if status_filters and not any(code in status_filters for code in status_codes):
            continue

        eff_dt = getattr(inv, "created_at", None)
        if getattr(inv, "service_date", None):
            eff_dt = datetime.combine(inv.service_date, dtime.min)

        if dt_from and (not eff_dt or eff_dt < dt_from):
            continue
        if dt_to and (not eff_dt or eff_dt > dt_to):
            continue

        invoice_status = _invoice_status_label(
            getattr(inv, "is_paid", False),
            getattr(inv, "payment_method", None),
            getattr(inv, "payment_state", None),
        )
        payment_label = _invoice_payment_split_label(
            getattr(inv, "payment_method", None),
            getattr(inv, "prepaid_voucher_amount", None),
        )
        invoice_label = _manual_invoice_number_label(inv)
        person_name = getattr(person, "full_name", "") if person else ""
        status_label = ", ".join(sorted(status_codes))

        for item in list(getattr(inv, "items", []) or []):
            if getattr(item, "load_entry_id", None) is not None:
                continue

            gross = Decimal(str(getattr(item, "amount", 0) or "0.00"))
            net = Decimal(str(getattr(item, "net_amount", 0) or "0.00"))
            vat = Decimal(str(getattr(item, "vat_amount", 0) or "0.00"))
            vat_rate = Decimal(str(getattr(item, "vat_rate", 0) or "0.00"))
            quantity = Decimal(str(getattr(item, "quantity", 1) or "1.00"))
            unit_price_gross = Decimal(str(getattr(item, "unit_price_gross", 0) or "0.00"))
            manual_unit = (getattr(item, "manual_unit", "") or "").strip()

            rows.append({
                "invoice_id": getattr(inv, "id", None),
                "row_type": "manual_invoice",
                "manual_category": _statistics_manual_category(inv, item),
                "item_type": "Flugplatzunabhängige Rechnungsposition",
                "item_desc": (getattr(item, "description", "") or getattr(inv, "manual_title", "") or "Manuelle Position").strip(),
                "invoice_title": (getattr(inv, "manual_title", "") or "Manuelle Positionen").strip(),
                "load_id": "",
                "load_number": invoice_label,
                "load_date": eff_dt.strftime("%d.%m.%Y") if eff_dt else "",
                "load_time": eff_dt.strftime("%H:%M") if eff_dt else "",
                "airfield": "flugplatzunabhängig",
                "aircraft": "",
                "height_m": "",
                "fuel_required": "",
                "entry_id": "",
                "person_id": getattr(inv, "person_id", "") or "",
                "person_name": person_name,
                "status_code": status_label,
                "status_codes": sorted(status_codes),
                "effective_dt": eff_dt,
                "entry_height_m": "",
                "gear_rental": "",
                "invoice_status": invoice_status,
                "payment_method": payment_label,
                "invoice_number": invoice_label,
                "invoice_year": getattr(inv, "invoice_year", None) or "",
                "invoice_seq": getattr(inv, "seq_number", None) if getattr(inv, "seq_number", None) is not None else "",
                "invoice_sort": invoice_sort_value_from(
                    getattr(inv, "invoice_year", None), getattr(inv, "seq_number", None)
                ),
                "gross": str(gross),
                "net": str(net),
                "vat": str(vat),
                "vat_rate": str(vat_rate),
                "quantity": str(quantity),
                "manual_unit": manual_unit,
                "unit_price_gross": str(unit_price_gross),
                "status_css_class": "",
                "status_bg": "",
                "status_border": "",
            })

    return rows


def _fmt_money_de(value, decimals: int = 2) -> str:
    """Formatiert Zahlenwerte als deutschen Geld-String (z.B. 1.234,56)."""
    try:
        d = Decimal(str(value or "0"))
    except Exception:
        d = Decimal("0.00")
    s = f"{d:,.{decimals}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _statistics_filtered_invoice_ids(context) -> set[int]:
    """Eindeutige Rechnungs-IDs aus den bereits gefilterten Statistikzeilen."""
    entry_ids = sorted({
        int(row.get("entry_id"))
        for row in (context.get("matched_entries") or [])
        if row.get("entry_id")
    })
    invoice_ids: set[int] = {
        int(row.get("invoice_id"))
        for key in (
            "manual_invoice_rows",
            "related_invoice_rows",
            "ambiguous_invoice_rows",
        )
        for row in (context.get(key) or [])
        if row.get("invoice_id")
    }

    if entry_ids:
        entry_invoice_rows = (
            db.session.query(InvoiceItem.invoice_id)
            .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
            .filter(
                InvoiceItem.load_entry_id.in_(entry_ids),
                Invoice.is_deleted.is_(False),
                Invoice.stage == "final",
            )
            .distinct()
            .all()
        )
        invoice_ids.update(int(row[0]) for row in entry_invoice_rows if row and row[0])

    return invoice_ids


def _statistics_filtered_invoice_kpis(context) -> dict:
    """
    Rechnungs-Kennzahlen auf derselben Datenbasis wie die aktuelle Statistik.

    Berücksichtigt werden finale, nicht stornierte Rechnungen, die
    - mindestens einen LoadEntry der gefilterten Statistikpositionen
      (`matched_entries`) enthalten, oder
    - zu den manuellen Rechnungen der gefilterten Statistik gehören
      (`manual_invoice_rows`; im Zusatzpositionsmodus leer).

    Definitionen wie im Billing-Report:
      sum_billable      = Summe aller relevanten Rechnungsbeträge (total_amount)
      sum_open_invoices = Summe der offenen Anteile (offene Posten)
      delta             = sum_billable - sum_open_invoices (bereits bezahlt)
    """
    from app.routes.billing import _invoice_open_amount_for_kpi

    invoice_ids = context.get("filtered_invoice_ids")
    if invoice_ids is None:
        invoice_ids = _statistics_filtered_invoice_ids(context)
    else:
        invoice_ids = set(invoice_ids)

    invoices = []
    if invoice_ids:
        invoices = (
            Invoice.query.filter(
                Invoice.id.in_(sorted(invoice_ids)),
                Invoice.is_deleted.is_(False),
                Invoice.stage == "final",
            ).all()
        )

    sum_billable = sum(
        (Decimal(str(inv.total_amount or "0.00")) for inv in invoices),
        Decimal("0.00"),
    )
    sum_open_invoices = sum(
        (_invoice_open_amount_for_kpi(inv) for inv in invoices),
        Decimal("0.00"),
    )
    return {
        "sum_billable": sum_billable,
        "sum_open_invoices": sum_open_invoices,
        "delta": sum_billable - sum_open_invoices,
    }


def _build_general_invoice_overview_rows(invoice_ids, matched_entries, manual_invoice_rows):
    """Präsentationszeilen aus bereits gefilterten Rechnungs-IDs, ohne neue Filterlogik."""
    from app.routes.billing import _invoice_totals

    if not invoice_ids:
        return []

    matched_entry_ids = {
        int(row.get("entry_id"))
        for row in matched_entries
        if row.get("entry_id")
    }
    manual_by_invoice = defaultdict(list)
    for row in manual_invoice_rows:
        if row.get("invoice_id"):
            manual_by_invoice[int(row["invoice_id"])].append(row)

    invoices = (
        Invoice.query
        .filter(
            Invoice.id.in_(sorted(invoice_ids)),
            Invoice.is_deleted.is_(False),
            Invoice.stage == "final",
        )
        .options(
            joinedload(Invoice.person),
            selectinload(Invoice.items).selectinload(InvoiceItem.load_entry),
        )
        .all()
    )

    rows = []
    for invoice in invoices:
        invoice_id = int(invoice.id)
        items = list(getattr(invoice, "items", []) or [])
        manual_rows = manual_by_invoice.get(invoice_id, [])
        linked_entry_ids = sorted({
            int(item.load_entry_id)
            for item in items
            if item.load_entry_id in matched_entry_ids
        })
        has_any_load_reference = any(
            item.load_entry_id is not None for item in items
        )

        descriptions = []
        for item in items:
            include = (
                item.load_entry_id in matched_entry_ids
                or (item.load_entry_id is None and bool(manual_rows))
            )
            if not include:
                continue
            text = (getattr(item, "description", "") or "").strip()
            if text and text not in descriptions:
                descriptions.append(text)
        for row in manual_rows:
            text = (row.get("item_desc") or "").strip()
            if text and text not in descriptions:
                descriptions.append(text)

        if linked_entry_ids:
            invoice_kind = "Rechnung mit LoadEntry-Bezug"
            assignment_note = "Direkte LoadEntry-Verknüpfung im aktuellen Filter"
            if manual_rows:
                invoice_kind += " + flugplatzunabhängige Positionen"
        elif has_any_load_reference:
            invoice_kind = "Rechnung mit Load-Bezug außerhalb des Filters"
            assignment_note = (
                "Flugplatzunabhängige Position(en); übriger Load-Bezug "
                "liegt außerhalb des aktuellen Filters"
            )
        else:
            invoice_kind = "Flugplatzunabhängige Rechnung"
            assignment_note = "Position(en) ohne LoadEntry-Bezug"

        has_outside_positions = any(
            item.load_entry_id is not None
            and item.load_entry_id not in matched_entry_ids
            for item in items
        ) or any(
            item.load_entry_id is None and not manual_rows
            for item in items
        )
        created_at = getattr(invoice, "created_at", None)
        service_date = getattr(invoice, "service_date", None)
        net, vat, gross = _invoice_totals(invoice)
        rows.append({
            "row_type": "invoice_overview",
            "invoice_id": invoice_id,
            "invoice_number": format_invoice_label(invoice),
            "invoice_sort": invoice_sort_value_from(
                getattr(invoice, "invoice_year", None),
                getattr(invoice, "seq_number", None),
            ),
            "invoice_date_label": created_at.strftime("%d.%m.%Y") if created_at else "",
            "invoice_time_label": created_at.strftime("%H:%M") if created_at else "",
            "service_date_label": service_date.strftime("%d.%m.%Y") if service_date else "",
            "person_name": getattr(getattr(invoice, "person", None), "full_name", ""),
            "invoice_title": getattr(invoice, "manual_title", "") or "Manuelle Positionen",
            "invoice_kind": invoice_kind,
            "item_desc": "; ".join(descriptions),
            "manual_positions": manual_rows,
            "net": net,
            "vat": vat,
            "gross": gross,
            "invoice_status": _invoice_status_label(
                getattr(invoice, "is_paid", False),
                getattr(invoice, "payment_method", None),
                getattr(invoice, "payment_state", None),
            ),
            "payment_method": _invoice_payment_split_label(
                getattr(invoice, "payment_method", None),
                getattr(invoice, "prepaid_voucher_amount", None),
            ),
            "assignment_status": "unique",
            "assignment_note": assignment_note,
            "coverage_note": (
                "Enthält weitere Positionen außerhalb des aktuellen Filters."
                if has_outside_positions else ""
            ),
            "entry_ids_csv": ",".join(str(entry_id) for entry_id in linked_entry_ids),
        })

    rows.sort(key=lambda row: (row["invoice_sort"] or 0, row["invoice_id"]))
    return rows


def _build_invoice_info_by_entry(entry_ids: list[int]) -> dict[int, dict[str, object]]:
    """Liefert je LoadEntry die zuletzt erstellte, nicht stornierte Rechnung inkl. Snapshot-Betraege."""
    invoice_info_by_entry: dict[int, dict[str, object]] = {}
    invoice_ids_by_entry: dict[int, int] = {}
    if not entry_ids:
        return invoice_info_by_entry

    invoice_rows = (
        db.session.query(
            InvoiceItem.load_entry_id,
            InvoiceItem.amount,
            InvoiceItem.net_amount,
            InvoiceItem.vat_amount,
            InvoiceItem.vat_rate,
            Invoice.is_paid,
            Invoice.payment_method,
            Invoice.payment_state,
            Invoice.prepaid_voucher_amount,
            Invoice.created_at,
            Invoice.id,
            Invoice.invoice_year,
            Invoice.seq_number,
            Invoice.document_type,
            Invoice.membership_year,
        )
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            InvoiceItem.load_entry_id.in_(entry_ids),
            Invoice.is_deleted.is_(False),
            Invoice.stage == "final",
        )
        .order_by(
            InvoiceItem.load_entry_id.asc(),
            Invoice.created_at.desc(),
            Invoice.id.desc(),
        )
        .all()
    )

    for (
        load_entry_id,
        item_gross,
        item_net,
        item_vat,
        item_vat_rate,
        is_paid,
        payment_method,
        payment_state,
        prepaid_voucher_amount,
        created_at,
        invoice_id,
        invoice_year,
        seq_number,
        document_type,
        membership_year,
    ) in invoice_rows:
        le_id = int(load_entry_id or 0)
        if le_id <= 0 or le_id in invoice_info_by_entry:
            continue
        invoice_ids_by_entry[le_id] = int(invoice_id or 0)
        invoice_info_by_entry[le_id] = {
            "invoice_status": _invoice_status_label(is_paid, payment_method, payment_state),
            "payment_method": _invoice_payment_split_label(payment_method, prepaid_voucher_amount),
            # Position mit Load-Eintrag: Beleg enthaelt Sprungpositionen (nie "nur manuell").
            "invoice_number": _invoice_number_label(
                invoice_year, seq_number, created_at, document_type, membership_year
            ),
            "invoice_year": invoice_year if seq_number is not None else "",
            "invoice_seq": seq_number if seq_number is not None else "",
            "invoice_sort": invoice_sort_value_from(invoice_year, seq_number),
            "gross": Decimal(str(item_gross or "0.00")),
            "net": Decimal(str(item_net or "0.00")),
            "vat": Decimal(str(item_vat or "0.00")),
            "vat_rate": Decimal(str(item_vat_rate or "0.00")),
        }

    invoice_ids = sorted({
        invoice_id for invoice_id in invoice_ids_by_entry.values() if invoice_id > 0
    })
    if invoice_ids:
        invoices = (
            Invoice.query
            .filter(Invoice.id.in_(invoice_ids))
            .options(joinedload(Invoice.items).joinedload(InvoiceItem.load_entry))
            .all()
        )
        invoices_by_id = {int(invoice.id): invoice for invoice in invoices}
        for entry_id, invoice_id in invoice_ids_by_entry.items():
            invoice = invoices_by_id.get(invoice_id)
            if invoice is not None:
                invoice_info_by_entry[entry_id]["invoice_number"] = (
                    _format_statistics_invoice_label(invoice)
                )

    return invoice_info_by_entry


def _build_invoice_info_by_person(person_ids: list[int]) -> dict[int, dict[str, str]]:
    """Liefert je Person die neueste abgeschlossene, nicht stornierte Rechnung."""
    invoice_info: dict[int, dict[str, str]] = {}
    invoice_ids_by_person: dict[int, int] = {}
    if not person_ids:
        return invoice_info

    rows = (
        db.session.query(
            Invoice.person_id,
            Invoice.is_paid,
            Invoice.payment_method,
            Invoice.payment_state,
            Invoice.prepaid_voucher_amount,
            Invoice.created_at,
            Invoice.id,
            Invoice.invoice_year,
            Invoice.seq_number,
            Invoice.document_type,
            Invoice.membership_year,
        )
        .filter(
            Invoice.person_id.in_(person_ids),
            Invoice.is_deleted.is_(False),
            Invoice.seq_number.isnot(None),
        )
        .order_by(
            Invoice.person_id.asc(),
            Invoice.created_at.desc(),
            Invoice.id.desc(),
        )
        .all()
    )

    for (
        person_id,
        is_paid,
        payment_method,
        payment_state,
        prepaid_voucher_amount,
        created_at,
        invoice_id,
        invoice_year,
        seq_number,
        document_type,
        membership_year,
    ) in rows:
        pid = int(person_id or 0)
        if pid <= 0 or pid in invoice_info:
            continue
        invoice_ids_by_person[pid] = int(invoice_id or 0)
        invoice_info[pid] = {
            "invoice_status": _invoice_status_label(is_paid, payment_method, payment_state),
            "payment_method": _invoice_payment_split_label(payment_method, prepaid_voucher_amount),
            "invoice_number": _invoice_number_label(
                invoice_year, seq_number, created_at, document_type, membership_year
            ),
            "invoice_year": invoice_year if seq_number is not None else "",
            "invoice_seq": seq_number if seq_number is not None else "",
            "invoice_sort": invoice_sort_value_from(invoice_year, seq_number),
        }

    invoice_ids = sorted({
        invoice_id for invoice_id in invoice_ids_by_person.values() if invoice_id > 0
    })
    if invoice_ids:
        invoices = (
            Invoice.query
            .filter(Invoice.id.in_(invoice_ids))
            .options(joinedload(Invoice.items).joinedload(InvoiceItem.load_entry))
            .all()
        )
        invoices_by_id = {int(invoice.id): invoice for invoice in invoices}
        for person_id, invoice_id in invoice_ids_by_person.items():
            invoice = invoices_by_id.get(invoice_id)
            if invoice is not None:
                invoice_info[person_id]["invoice_number"] = (
                    _format_statistics_invoice_label(invoice)
                )

    return invoice_info


def _training_entry_export_row(row, entry_models):
    entry_id = int(row.get("entry_id") or 0)
    load, entry = entry_models.get(entry_id, (None, None))
    eff_dt = row.get("date")
    return {
        "row_type": "entry",
        "item_type": "Sprung",
        "item_desc": "Sprung",
        "load_id": row.get("load_id", ""),
        "load_number": row.get("load_number", ""),
        "load_date": eff_dt.strftime("%d.%m.%Y") if eff_dt else "",
        "load_time": row.get("time", ""),
        "airfield": row.get("airfield", ""),
        "aircraft": row.get("aircraft", ""),
        "height_m": getattr(load, "height_m", row.get("height_m", "")),
        "fuel_required": 1 if bool(getattr(load, "fuel_required", False)) else 0,
        "entry_id": entry_id,
        "person_id": row.get("person_id", ""),
        "person_name": row.get("person", ""),
        "status_code": row.get("status", ""),
        "entry_height_m": row.get("height_m", ""),
        "gear_rental": 1 if bool(getattr(entry, "gear_rental", False)) else 0,
        "invoice_status": row.get("invoice_status", "offen"),
        "payment_method": row.get("payment_method", ""),
        "invoice_number": row.get("invoice_number", ""),
        "invoice_year": row.get("invoice_year", ""),
        "invoice_seq": row.get("invoice_seq", ""),
        "gross": str(row.get("price_gross", Decimal("0.00"))),
        "net": str(row.get("price_net", Decimal("0.00"))),
        "vat": str(row.get("price_vat", Decimal("0.00"))),
        "vat_rate": str(row.get("vat_rate", Decimal("0.00"))),
        "status_css_class": row.get("status_css_class", ""),
        "status_bg": row.get("status_bg", ""),
        "status_border": row.get("status_border", ""),
    }


def _training_extra_export_row(item):
    eff_dt = item.get("date")
    return {
        "row_type": "extra",
        "item_type": item.get("item_type", ""),
        "item_desc": item.get("desc", ""),
        "load_id": item.get("load_id", ""),
        "load_number": item.get("load_number", ""),
        "load_date": eff_dt.strftime("%d.%m.%Y") if eff_dt else "",
        "load_time": item.get("time", ""),
        "airfield": item.get("airfield", ""),
        "aircraft": "",
        "height_m": "",
        "fuel_required": "",
        "entry_id": "",
        "person_id": item.get("person_id", ""),
        "person_name": item.get("person_name", ""),
        "status_code": "",
        "entry_height_m": "",
        "gear_rental": "",
        "invoice_status": "",
        "payment_method": "",
        "invoice_number": "",
        "invoice_year": "",
        "invoice_seq": "",
        "gross": str(item.get("gross", Decimal("0.00"))),
        "net": str(item.get("net", Decimal("0.00"))),
        "vat": str(item.get("vat", Decimal("0.00"))),
        "vat_rate": str(item.get("vat_rate", Decimal("0.00"))),
    }


def _iter_training_export_rows(context):
    entry_models = {
        int(getattr(e, "id", 0) or 0): (load, e)
        for load in context.get("loads", [])
        for e in (getattr(load, "entries", None) or [])
        if int(getattr(e, "id", 0) or 0) > 0
    }
    for row in context.get("matched_entries", []):
        yield _training_entry_export_row(row, entry_models)
    for row in context.get("related_invoice_rows", []):
        yield row
    for row in context.get("ambiguous_invoice_rows", []):
        yield row
    for item in list(context.get("extra_rental_items", [])) + list(context.get("extra_orga_items", [])):
        yield _training_extra_export_row(item)


def _iter_export_rows(loads: list[Load], args, context=None):
    if context and context.get("training_mode"):
        yield from _iter_training_export_rows(context)
        return
    """
    Pivot-fähige Flat-Table:
    - 1 Zeile pro MATCHING Entry (item_type="Sprung", row_type="entry")
    - plus Extra-Zeilen:
        item_type="Schirmmiete" / "Orga", row_type="extra"
    """
    entry_matches = _make_entry_matcher(args)

    (
        loads2,
        rental_items, orga_items,
        rental_sum_net, rental_sum_vat, rental_sum_gross,
        orga_sum_net, orga_sum_vat, orga_sum_gross
    ) = _compute_extras_from_completed_loads(loads, args)

    # Zusatzpositionsfilter (`extra_type`) als echter Statistikfilter:
    # Pass 1 → qualifizierende Personen + relevante Loads; Pass 2 → reduzieren.
    selected_extra_types = _selected_statistics_extra_types(args)
    if selected_extra_types:
        _base_entry_matches = entry_matches
        _qualifying_person_ids, _keep_load_ids = _extra_position_filter_person_and_load_ids(
            loads2,
            selected_extra_types,
            orga_items,
            rental_items,
            _base_entry_matches,
        )

        if not _qualifying_person_ids or not _keep_load_ids:
            loads2 = []
            rental_items = []
            orga_items = []
            rental_sum_net = rental_sum_vat = rental_sum_gross = Decimal("0.00")
            orga_sum_net = orga_sum_vat = orga_sum_gross = Decimal("0.00")
        else:
            def entry_matches(e: LoadEntry) -> bool:
                return (
                    _base_entry_matches(e)
                    and int(getattr(e, "person_id", 0) or 0) in _qualifying_person_ids
                )

            loads2 = [l for l in loads2 if getattr(l, "id", None) in _keep_load_ids]
            (
                loads2,
                rental_items, orga_items,
                rental_sum_net, rental_sum_vat, rental_sum_gross,
                orga_sum_net, orga_sum_vat, orga_sum_gross
            ) = _compute_extras_from_completed_loads(
                loads2,
                args,
                restrict_person_ids=_qualifying_person_ids,
            )

    entry_ids = [
        int(getattr(e, "id", 0) or 0)
        for l in loads2
        for e in (getattr(l, "entries", None) or [])
        if int(getattr(e, "id", 0) or 0) > 0
    ]
    invoice_info_by_entry = _build_invoice_info_by_entry(entry_ids)

    # Person-Status-Lookup für Extra-Zeilen (erster bekannter Status pro Person)
    person_status_code: dict[int, str] = {}
    for l in loads2:
        for e in (getattr(l, "entries", None) or []):
            pid = int(getattr(e, "person_id", 0) or 0)
            if pid > 0 and pid not in person_status_code:
                sc = (getattr(e, "status_code", "") or "").strip()
                if sc:
                    person_status_code[pid] = sc

    # Invoice-Lookup für Extra-Zeilen (neueste Rechnung pro Person)
    extra_person_ids = list({
        int(x.get("person_id") or 0)
        for x in (rental_items + orga_items)
        if int(x.get("person_id") or 0) > 0
    })
    invoice_info_by_person = _build_invoice_info_by_person(extra_person_ids)

    # 1) Sprung-Zeilen
    for l in loads2:
        eff_dt = getattr(l, "actual_time", None) or getattr(l, "created_at", None)
        load_date = eff_dt.strftime("%d.%m.%Y") if eff_dt else ""
        load_time = eff_dt.strftime("%H:%M") if eff_dt else ""

        for e in (getattr(l, "entries", None) or []):
            if not entry_matches(e):
                continue

            person = getattr(e, "person", None)
            person_name = getattr(person, "full_name", "") if person else ""
            entry_invoice_info = invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {})

            gross = net = vat = vat_rate = Decimal("0.00")
            if entry_invoice_info:
                gross = _money(entry_invoice_info.get("gross") or "0.00")
                net = _money(entry_invoice_info.get("net") or "0.00")
                vat = _money(entry_invoice_info.get("vat") or "0.00")
                vat_rate = _money(entry_invoice_info.get("vat_rate") or "0.00")
            else:
                try:
                    gross = _money(BillingService.calculate_price_for_entry(e))
                    vat_rate = _money(BillingService.get_entry_vat_rate(e))
                    net, vat = BillingService.split_gross_into_net_and_vat(gross=gross, vat_rate=vat_rate)
                except Exception:
                    pass

            status_css_class = _archive_entry_css_class(l, e)
            status_bg, status_border = _archive_colors_from_css_class(status_css_class)

            yield {
                "row_type": "entry",
                "item_type": "Sprung",
                "item_desc": (
                    "Sprung - Kein Umsatzsteuerausweis gemäß § 19 UStG"
                    if (vat_rate == Decimal("0.00") and (getattr(e, "status_code", "") or "") in {"TD", "TD-Vereins-Schirm"})
                    else "Sprung"
                ),
                "load_id": getattr(l, "id", ""),
                "load_number": getattr(l, "load_number", ""),
                "load_date": load_date,
                "load_time": load_time,
                "airfield": getattr(getattr(l, "airfield", None), "name", ""),
                "aircraft": f"{getattr(getattr(l, 'aircraft', None), 'type', '')} {getattr(getattr(l, 'aircraft', None), 'registration', '')}".strip(),
                "height_m": getattr(l, "height_m", ""),
                "fuel_required": 1 if getattr(l, "fuel_required", False) else 0,
                "entry_id": getattr(e, "id", ""),
                "person_id": getattr(e, "person_id", ""),
                "person_name": person_name,
                "status_code": getattr(e, "status_code", ""),
                "entry_height_m": getattr(e, "height_m", ""),
                "gear_rental": 1 if getattr(e, "gear_rental", False) else 0,
                "invoice_status": entry_invoice_info.get("invoice_status", "offen"),
                "payment_method": entry_invoice_info.get("payment_method", ""),
                "invoice_number": entry_invoice_info.get("invoice_number", _invoice_number_missing_label()),
                "invoice_year": entry_invoice_info.get("invoice_year", ""),
                "invoice_seq": entry_invoice_info.get("invoice_seq", ""),
                "gross": str(gross),
                "net": str(_money(net)),
                "vat": str(_money(vat)),
                "vat_rate": str(vat_rate),
                "status_css_class": status_css_class,
                "status_bg": status_bg,
                "status_border": status_border,
            }

    # 2) Extra-Zeilen (Schirmmiete + Orga)
    for x in (rental_items + orga_items):
        dt = x.get("date")
        load_date = dt.strftime("%d.%m.%Y") if dt else ""
        load_time = x.get("time") or (dt.strftime("%H:%M") if dt else "")
        _xpid = int(x.get("person_id") or 0)
        _xinv = invoice_info_by_person.get(_xpid, {})

        yield {
            "row_type": "extra",
            "item_type": x.get("item_type", ""),
            "item_desc": x.get("desc", ""),
            "load_id": x.get("load_id", ""),
            "load_number": x.get("load_number", ""),
            "load_date": load_date,
            "load_time": load_time,
            "airfield": x.get("airfield", ""),
            "aircraft": "",
            "height_m": "",
            "fuel_required": "",
            "entry_id": "",
            "person_id": x.get("person_id", ""),
            "person_name": x.get("person_name", ""),
            "status_code": person_status_code.get(_xpid, ""),
            "entry_height_m": "",
            "gear_rental": "",
            "invoice_status": _xinv.get("invoice_status", ""),
            "payment_method": _xinv.get("payment_method", ""),
            "invoice_number": _xinv.get("invoice_number", ""),
            "invoice_year": _xinv.get("invoice_year", ""),
            "invoice_seq": _xinv.get("invoice_seq", ""),
            "gross": str(x.get("gross", Decimal("0.00"))),
            "net": str(x.get("net", Decimal("0.00"))),
            "vat": str(x.get("vat", Decimal("0.00"))),
            "vat_rate": str(x.get("vat_rate", Decimal("0.00"))),
            "status_css_class": "",
            "status_bg": "",
            "status_border": "",
        }

    # 3) Manuelle Rechnungspositionen (rechnungsbasiert)
    # Bei aktivem Zusatzpositionsfilter gehören manuelle Rechnungen nicht zur
    # Ergebnismenge (kein fachlicher Bezug zu Orga/Schirmmiete).
    if not selected_extra_types:
        for row in _build_manual_invoice_item_rows(args):
            yield row


# Anzeigereihenfolge der Statusauswahl unter /loads/statistics.
# WICHTIG: Nur für die Statistik-Seite. Es werden weder die Datenbank noch
# `sort_order` verändert, und der Load-Editor oder andere Statuslisten bleiben
# unberührt. Auffüller-Status stehen direkt unter ihrem Hauptstatus.
STATISTICS_STATUS_ORDER = (
    "Verein",
    "Auffüller Verein",
    "Partner-Verein",
    "Auffüller Partner-Verein",
    "Gast",
    "Auffüller Gast",
    "Lehrer",
    "Aff-Lehrer",
    "Schüler",
    "Schüler Ek 1",
    "Schüler Ek 2",
    "Schüler Ergänz 4",
    "Schüler GK 6",
    "Schueler-Aff-1",
    "Schueler-Aff-2",
    "G-TD",
    "G-TD-Video",
    "TD",
    "TD-Vereins-Schirm",
    "Video",
    "Mitflieger",
)

# Reine Abrechnungsbestandteile (Pauschalen/Kosten), die nie als
# `load_entry.status_code` vorkommen. Sie werden in der Statusauswahl der
# Statistik nicht mehr angeboten, sondern über den separaten Filter
# "Zusatzpositionen" (`extra_type=orga` / `extra_type=schirmmiete`) gefiltert.
STATISTICS_EXTRA_POSITION_STATUS_CODES = {
    "Orga",
    "Miete Gast",
    "Miete Tandemmaster",
    "Miete Verein",
}

# Labels für den separaten Filter "Zusatzpositionen" unter /loads/statistics.
STATISTICS_EXTRA_TYPE_LABELS = {
    "orga": "Organisationspauschale",
    "schirmmiete": "Schirmmiete",
}


def _selected_statistics_extra_types(args) -> list[str]:
    """Gewählte Zusatzpositions-Filter (extra_type=orga|schirmmiete), stabil sortiert."""
    if hasattr(args, "getlist"):
        raw = args.getlist("extra_type")
    else:
        single = args.get("extra_type")
        raw = [single] if single else []
    values = {(t or "").strip().lower() for t in raw if (t or "").strip()}
    return [key for key in STATISTICS_EXTRA_TYPE_LABELS if key in values]


def _statistics_effective_period_id(load, matched_entries=None) -> int | None:
    """Preismodell-ID eines Loads (pricing_model_id, sonst tagesaktuelles Modell)."""
    model_id = getattr(load, "pricing_model_id", None)
    if model_id:
        try:
            return int(model_id)
        except Exception:
            pass
    for entry in (matched_entries or []):
        try:
            day = BillingService._entry_day(entry)
            period = BillingService.get_active_price_period(day=day)
        except Exception:
            period = None
        if period is not None:
            try:
                return int(period.id)
            except Exception:
                return None
    return None


def _extra_position_filter_person_and_load_ids(
    loads,
    selected_extra_types,
    orga_items,
    rental_items,
    base_entry_matches,
):
    """
    Pass 1 → Pass 2 des Zusatzpositionsfilters (`extra_type`).

    Rückgabe: (qualifying_person_ids, keep_load_ids)

    - qualifying_person_ids: Personen, die die gewählten Zusatzpositionen
      tatsächlich verursacht haben (Vereinigungsmenge der gewählten Typen).
    - keep_load_ids: Loads, die in die gefilterte Statistik übernommen werden.

      * Schirmmiete (unverändert): Load enthält einen passenden Entry einer
        Person mit Schirmmiete.
      * Orga (präzisiert): Load enthält einen passenden Entry einer Person mit
        Orga UND gehört zu einem Preismodell, das für diese Person tatsächlich
        Orga erzeugt (`orga_fee_eur > 0` und Status-Regel `apply_orga = True`).
    """
    orga_person_ids: set[int] = set()
    rental_person_ids: set[int] = set()
    if "orga" in selected_extra_types:
        orga_person_ids = {
            int(item["person_id"]) for item in orga_items if item.get("person_id")
        }
    if "schirmmiete" in selected_extra_types:
        rental_person_ids = {
            int(item["person_id"]) for item in rental_items if item.get("person_id")
        }

    qualifying_person_ids = orga_person_ids | rental_person_ids
    if not qualifying_person_ids:
        return set(), set()

    keep_load_ids: set[int] = set()
    orga_rules_cache: dict[int, dict[str, bool]] = {}
    orga_amount_cache: dict[int, float] = {}

    for load in loads:
        load_id = getattr(load, "id", None)
        if load_id is None:
            continue
        matched_entries = [
            e
            for e in (getattr(load, "entries", None) or [])
            if base_entry_matches(e)
            and int(getattr(e, "person_id", 0) or 0) in qualifying_person_ids
        ]
        if not matched_entries:
            continue

        # Schirmmiete: unverändert – passende Person im Load genügt.
        if rental_person_ids and any(
            int(getattr(e, "person_id", 0) or 0) in rental_person_ids
            for e in matched_entries
        ):
            keep_load_ids.add(load_id)
            continue

        # Orga: zusätzlich muss das Preismodell des Loads tatsächlich Orga
        # für die jeweilige Person erzeugen.
        if not orga_person_ids:
            continue
        period_id = _statistics_effective_period_id(load, matched_entries)
        if period_id is None:
            continue
        if period_id not in orga_amount_cache:
            try:
                amount, _mode, _vat_rate = BillingService._get_orga_config(period_id=period_id)
            except Exception:
                amount = 0
            orga_amount_cache[period_id] = amount
        if orga_amount_cache[period_id] <= 0:
            continue
        if period_id not in orga_rules_cache:
            try:
                rules = BillingOrgaRule.query.filter_by(period_id=period_id).all()
                orga_rules_cache[period_id] = {
                    rule.status_code: bool(rule.apply_orga) for rule in rules
                }
            except Exception:
                orga_rules_cache[period_id] = {}
        rules_map = orga_rules_cache[period_id]
        for entry in matched_entries:
            if int(getattr(entry, "person_id", 0) or 0) not in orga_person_ids:
                continue
            code = normalize_status_code(getattr(entry, "status_code", "") or "")
            if rules_map.get(code, True):
                keep_load_ids.add(load_id)
                break

    return qualifying_person_ids, keep_load_ids


def _new_training_invoice_relation():
    return {
        "entry_ids": set(), "direct_entry_ids": set(),
        "direct_item_ids": set(), "course_item_ids": set(),
        "kinds": set(), "notes": set(), "course_codes": set(),
    }


def _training_direct_invoice_relations(entries_by_id):
    relations = defaultdict(_new_training_invoice_relation)
    direct_invoice_ids = set()
    direct_invoices_by_entry = defaultdict(set)
    if not entries_by_id:
        return relations, direct_invoice_ids, direct_invoices_by_entry

    direct_items = (
        db.session.query(InvoiceItem)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            InvoiceItem.load_entry_id.in_(sorted(entries_by_id)),
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
        )
        .all()
    )
    for item in direct_items:
        entry_id = int(getattr(item, "load_entry_id", 0) or 0)
        invoice_id = int(getattr(item, "invoice_id", 0) or 0)
        if entry_id not in entries_by_id or not invoice_id:
            continue
        rel = relations[invoice_id]
        rel["entry_ids"].add(entry_id)
        rel["direct_entry_ids"].add(entry_id)
        rel["direct_item_ids"].add(int(getattr(item, "id", 0) or 0))
        rel["kinds"].add("direct")
        rel["notes"].add("Direkte LoadEntry-Verknüpfung")
        direct_invoice_ids.add(invoice_id)
        direct_invoices_by_entry[entry_id].add(invoice_id)
    return relations, direct_invoice_ids, direct_invoices_by_entry


def _training_course_invoice_relations(entries_by_id, relations, direct_invoice_ids):
    ambiguous_ids = set()
    coverage_outside = defaultdict(set)
    classic_map = classic_status_course_map()
    entry_course = {}
    for entry_id, (_load, entry) in entries_by_id.items():
        status = normalize_status_code(getattr(entry, "status_code", "") or "")
        code = classic_map.get(status)
        if status in AFF_STATUS_CODES:
            code = AFF_COURSE_CODE
        if code:
            entry_course[entry_id] = code
    allowed_codes = set(entry_course.values()).intersection(FULL_COURSE_CODES)
    person_ids = {int(getattr(e, "person_id", 0) or 0) for _l, e in entries_by_id.values()}
    person_ids.discard(0)
    if not allowed_codes or not person_ids:
        return ambiguous_ids, coverage_outside

    manual_codes = set(allowed_codes)
    manual_codes.update(
        f"{code}_deposit" for code in allowed_codes
        if f"{code}_deposit" in DEPOSIT_COURSE_CODES
    )
    course_rows = (
        db.session.query(InvoiceItem, Invoice.person_id)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            Invoice.person_id.in_(sorted(person_ids)),
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
            InvoiceItem.item_source == "manual",
            InvoiceItem.manual_position_code.in_(sorted(manual_codes)),
        )
        .all()
    )
    person_entries = (
        LoadEntry.query
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(Load.status == "completed", LoadEntry.person_id.in_(sorted(person_ids)))
        .all()
    )
    bookings = defaultdict(lambda: defaultdict(list))
    for item, invoice_person_id in course_rows:
        raw_code = (getattr(item, "manual_position_code", "") or "").strip()
        is_deposit = raw_code in DEPOSIT_COURSE_CODES
        base_code = raw_code[:-len("_deposit")] if is_deposit else raw_code
        if base_code in allowed_codes:
            kind = "deposit" if is_deposit else "full"
            bookings[(int(invoice_person_id), base_code)][kind].append(item)

    filtered_groups = defaultdict(list)
    for entry_id, code in entry_course.items():
        person_id = int(getattr(entries_by_id[entry_id][1], "person_id", 0) or 0)
        filtered_groups[(person_id, code)].append(entry_id)

    status_cache = {}
    for (person_id, code), entry_ids in filtered_groups.items():
        booking = bookings.get((person_id, code), {})
        full_items = list(booking.get("full", []))
        deposit_items = list(booking.get("deposit", []))
        full_ids = sorted({int(getattr(i, "invoice_id", 0) or 0) for i in full_items} - {0})
        deposit_ids = sorted({int(getattr(i, "invoice_id", 0) or 0) for i in deposit_items} - {0})
        if code not in status_cache:
            status_cache[code] = _course_statuses(code)
        course_statuses = status_cache[code]
        all_course_entry_ids = {
            int(getattr(e, "id", 0) or 0) for e in person_entries
            if int(getattr(e, "person_id", 0) or 0) == person_id
            and normalize_status_code(getattr(e, "status_code", "") or "") in course_statuses
        }
        outside_ids = all_course_entry_ids - set(entry_ids)

        if len(full_ids) == 1:
            invoice_id = full_ids[0]
            rel = relations[invoice_id]
            rel["entry_ids"].update(entry_ids)
            rel["course_item_ids"].update(int(getattr(i, "id", 0) or 0) for i in full_items)
            rel["kinds"].add("course_full")
            rel["notes"].add("Eindeutige Kurszuordnung (Person + Kurscode)")
            rel["course_codes"].add(code)
            coverage_outside[invoice_id].update(outside_ids)
        elif len(full_ids) > 1:
            for invoice_id in full_ids:
                if invoice_id in direct_invoice_ids:
                    continue
                rel = relations[invoice_id]
                rel["entry_ids"].update(entry_ids)
                rel["course_item_ids"].update(
                    int(getattr(i, "id", 0) or 0) for i in full_items
                    if int(getattr(i, "invoice_id", 0) or 0) == invoice_id
                )
                rel["kinds"].add("course_full")
                rel["notes"].add("Mehrere Kursbuchungen: Zuordnung mehrdeutig")
                rel["course_codes"].add(code)
                coverage_outside[invoice_id].update(outside_ids)
                ambiguous_ids.add(invoice_id)

        # Nicht eindeutige Anzahlungen werden nicht angezeigt.
        if len(full_ids) == 1 and len(deposit_ids) == 1:
            invoice_id = deposit_ids[0]
            rel = relations[invoice_id]
            rel["entry_ids"].update(entry_ids)
            rel["course_item_ids"].update(int(getattr(i, "id", 0) or 0) for i in deposit_items)
            rel["kinds"].add("course_deposit")
            rel["notes"].add("Eindeutige Anzahlungszuordnung (Person + Kurscode)")
            rel["course_codes"].add(code)
            coverage_outside[invoice_id].update(outside_ids)

    return ambiguous_ids, coverage_outside


def _add_zero_jump_classic_course_relations(
    args, relations, direct_invoice_ids, ambiguous_ids,
):
    """Ergänzt sprunglose Freifall-/Refresh- und AFF-Vollkursrechnungen."""
    if args is None:
        return
    if hasattr(args, "getlist"):
        raw_statuses = args.getlist("status_code")
    else:
        single_status = args.get("status_code")
        raw_statuses = [single_status] if single_status is not None else []
    selected_groups = {str(value or "").strip() for value in raw_statuses}

    classic_codes = ("course_ffk", "course_refresh")
    course_codes = []
    deposit_codes = set()
    if selected_groups.intersection({"__training_classic__", "__training_all__"}):
        course_codes.extend(classic_codes)
        deposit_codes.update(f"{code}_deposit" for code in classic_codes)
    if selected_groups.intersection({"__training_aff__", "__training_all__"}):
        course_codes.append(AFF_COURSE_CODE)
    if not course_codes:
        return
    course_codes = tuple(course_codes)

    # Ohne eindeutigen Load-Bezug ist keine Flugplatz-/Flugzeugzuordnung zulässig.
    if (
        _statistics_id_selection(args, "airfield_id")
        or _statistics_id_selection(args, "aircraft_id")
    ):
        return

    # AFF-Anzahlungen bleiben unverändert im bestehenden LoadEntry-Pfad.
    manual_codes = set(course_codes) | deposit_codes
    candidates = (
        Invoice.query
        .filter(
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
            Invoice.items.any(and_(
                InvoiceItem.item_source == "manual",
                InvoiceItem.manual_position_code.in_(sorted(manual_codes)),
            )),
            # Keine loadverknüpfte Position: keine Dubletten oder abgeleiteten Loads.
            ~Invoice.items.any(InvoiceItem.load_entry_id.isnot(None)),
        )
        .options(selectinload(Invoice.items))
        .order_by(Invoice.invoice_year, Invoice.seq_number, Invoice.id)
        .all()
    )

    selected_person_ids = set(_statistics_id_selection(args, "person_id"))
    dt_from, dt_to = _dt_range(
        _parse_date_ymd(args.get("from")),
        _parse_date_ymd(args.get("to")),
    )
    filtered_candidates = []
    for invoice in candidates:
        person_id = int(getattr(invoice, "person_id", 0) or 0)
        if selected_person_ids and person_id not in selected_person_ids:
            continue
        service_date = getattr(invoice, "service_date", None)
        effective_dt = (
            datetime.combine(service_date, dtime.min)
            if service_date else getattr(invoice, "created_at", None)
        )
        if dt_from and (not effective_dt or effective_dt < dt_from):
            continue
        if dt_to and (not effective_dt or effective_dt > dt_to):
            continue
        filtered_candidates.append(invoice)

    if not filtered_candidates:
        return

    # Die Eindeutigkeit gilt global je Person+Kurscode, nicht nur im Datumsfilter.
    person_ids = sorted({
        int(getattr(invoice, "person_id", 0) or 0)
        for invoice in filtered_candidates
    } - {0})
    if not person_ids:
        return
    course_rows = (
        db.session.query(InvoiceItem, Invoice.person_id)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            Invoice.person_id.in_(person_ids),
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
            InvoiceItem.item_source == "manual",
            InvoiceItem.manual_position_code.in_(sorted(manual_codes)),
        )
        .all()
    )
    bookings = defaultdict(lambda: defaultdict(list))
    for item, invoice_person_id in course_rows:
        raw_code = (getattr(item, "manual_position_code", "") or "").strip()
        is_deposit = raw_code in deposit_codes
        base_code = raw_code[:-len("_deposit")] if is_deposit else raw_code
        if base_code in course_codes:
            bookings[(int(invoice_person_id), base_code)][
                "deposit" if is_deposit else "full"
            ].append(item)

    existing_relation_ids = set(relations)

    def add_relation(invoice_id, items, kind, code, note):
        rel = relations[invoice_id]
        rel["course_item_ids"].update(
            int(getattr(item, "id", 0) or 0) for item in items
            if int(getattr(item, "invoice_id", 0) or 0) == invoice_id
        )
        rel["kinds"].add(kind)
        rel["notes"].update((note, "Kursrechnung ohne zugeordnete Sprünge"))
        rel["course_codes"].add(code)
        # entry_ids bleibt leer; keine erfundenen Load-/Tank-/Mieteigenschaften.

    for invoice in filtered_candidates:
        invoice_id = int(getattr(invoice, "id", 0) or 0)
        if not invoice_id or invoice_id in existing_relation_ids:
            continue
        person_id = int(getattr(invoice, "person_id", 0) or 0)
        invoice_codes = set()
        for item in list(getattr(invoice, "items", []) or []):
            if getattr(item, "item_source", "") != "manual":
                continue
            raw_code = (getattr(item, "manual_position_code", "") or "").strip()
            base_code = raw_code[:-len("_deposit")] if raw_code in deposit_codes else raw_code
            if base_code in course_codes and raw_code in manual_codes:
                invoice_codes.add(base_code)

        for code in sorted(invoice_codes):
            booking = bookings.get((person_id, code), {})
            full_items = list(booking.get("full", []))
            deposit_items = list(booking.get("deposit", []))
            full_ids = sorted({
                int(getattr(item, "invoice_id", 0) or 0) for item in full_items
            } - {0})
            deposit_ids = sorted({
                int(getattr(item, "invoice_id", 0) or 0) for item in deposit_items
            } - {0})

            if invoice_id in full_ids:
                if len(full_ids) == 1:
                    add_relation(
                        invoice_id, full_items, "course_full", code,
                        "Eindeutige Kurszuordnung (Person + Kurscode)",
                    )
                elif invoice_id not in direct_invoice_ids:
                    add_relation(
                        invoice_id, full_items, "course_full", code,
                        "Mehrere Kursbuchungen: Zuordnung mehrdeutig",
                    )
                    ambiguous_ids.add(invoice_id)

            # Alleinstehende oder nicht eindeutige Anzahlungen bleiben ausgeschlossen.
            if (
                len(full_ids) == 1 and len(deposit_ids) == 1
                and invoice_id == deposit_ids[0]
                and invoice_id not in direct_invoice_ids
            ):
                add_relation(
                    invoice_id, deposit_items, "course_deposit", code,
                    "Eindeutige Anzahlungszuordnung (Person + Kurscode)",
                )


def _training_invoice_relation_map(matched_load_entries, args=None):
    entries_by_id = {
        int(getattr(e, "id", 0)): (load, e)
        for load, e in matched_load_entries
        if int(getattr(e, "id", 0) or 0) > 0
    }
    relations, direct_ids, direct_by_entry = _training_direct_invoice_relations(entries_by_id)
    ambiguous_ids, coverage_outside = _training_course_invoice_relations(
        entries_by_id, relations, direct_ids,
    )
    _add_zero_jump_classic_course_relations(
        args, relations, direct_ids, ambiguous_ids,
    )
    return (
        relations, ambiguous_ids, entries_by_id, direct_ids,
        direct_by_entry, coverage_outside,
    )


def _training_course_names(invoice, rel) -> list[str]:
    """Volle Kursnamen aus der zentralen Billing-Zuordnung, ohne Kurzcode-Logik."""
    names_by_code = _course_names_by_code()
    names = [
        names_by_code[code]
        for code in sorted(rel.get("course_codes") or [])
        if code in names_by_code
    ]
    if names:
        return names
    topic = _manual_invoice_course_topic(invoice)
    return [topic.removeprefix("Anzahlung ")] if topic else []


def _training_invoice_kind_label(invoice, rel, entries_by_id, category, has_deposit):
    labels = []
    kinds = rel["kinds"]
    course_names = _training_course_names(invoice, rel)
    course_name_text = ", ".join(course_names)
    if "course_deposit" in kinds or (has_deposit and "course_full" not in kinds):
        labels.append(f"Anzahlung {course_name_text}" if course_name_text else "Anzahlung")
    if "course_full" in kinds:
        labels.append(
            f"Vollständige Kursrechnung {course_name_text}"
            if course_name_text else "Vollständige Kursrechnung"
        )

    direct_entry_ids = sorted(rel["direct_entry_ids"])
    if direct_entry_ids:
        entries = [entries_by_id[eid][1] for eid in direct_entry_ids if eid in entries_by_id]
        statuses = {
            normalize_status_code(getattr(e, "status_code", "") or "")
            for e in entries
        }
        if statuses and statuses.issubset(set(AFF_STATUS_CODES)):
            if all(bool(getattr(e, "is_aff_repeat", False)) for e in entries):
                labels.append("Kostenpflichtige AFF-Wiederholung")
            elif all(
                bool(getattr(e, "is_aff_single", False))
                and not bool(getattr(e, "is_aff_repeat", False))
                for e in entries
            ):
                labels.append("Kostenpflichtiger AFF-Einzelsprung")
            elif all(
                not bool(getattr(e, "is_aff_repeat", False))
                and not bool(getattr(e, "is_aff_single", False))
                for e in entries
            ):
                labels.append("AFF-Kurssprung (Load-Rechnung)")
            else:
                labels.append("Gemischte Sprungrechnung")
        elif statuses == {"Schüler"}:
            labels.append("Normale Sprungrechnung")
        elif statuses and statuses.issubset(set(classic_status_course_map())):
            labels.append("Load-Rechnung zu Kurssprung")
        else:
            labels.append("Gemischte Sprungrechnung")

    if not labels:
        labels.append("Rechnung")
    if category is None:
        labels.append("Unklare Rechnungsart")
    return " + ".join(dict.fromkeys(labels))


_TRAINING_POSITION_CATEGORY_LABELS = (
    ("load", "Load-bezogene Rechnungspositionen"),
    ("courses", "Ausbildungskurse"),
    ("deposits", "Anzahlungen"),
    ("membership", "Mitgliedsbeiträge"),
    ("manual", "Manuelle Positionen"),
)
_TRAINING_POSITION_CATEGORY_KEYS = tuple(
    key for key, _label in _TRAINING_POSITION_CATEGORY_LABELS
)


def _training_invoice_position_category(invoice, item) -> tuple[str | None, str | None]:
    """Leitet genau eine Präsentationskategorie aus vorhandenen Positionsmarkern ab."""
    code = (getattr(item, "manual_position_code", "") or "").strip()
    source = (getattr(item, "item_source", "") or "").strip().lower()
    has_load_reference = (
        getattr(item, "load_entry_id", None) is not None
        or getattr(item, "load_entry", None) is not None
    )
    if has_load_reference:
        if source != "load":
            return None, f"LoadEntry-Position mit item_source={source or '<leer>'}"
        if code:
            return None, f"LoadEntry-Position mit zusätzlichem Positionscode={code}"
        return "load", None

    category = _statistics_manual_category(invoice, item)
    category_map = {
        "courses": "courses",
        "deposits": "deposits",
        "membership": "membership",
        "manual": "manual",
    }
    if category in category_map:
        return category_map[category], None
    document_type = (getattr(invoice, "document_type", "") or "").strip().lower()
    return None, (
        "keine eindeutige Positionsart "
        f"(item_source={source or '<leer>'}, code={code or '<leer>'}, "
        f"document_type={document_type or '<leer>'}, "
        f"pricing_period_id={getattr(invoice, 'pricing_period_id', None)}, "
        f"classifier={category})"
    )


def _build_training_invoice_position_rows(invoice, assignment_status: str) -> list[dict]:
    """Erstellt Positionsdaten ausschließlich aus bereits geladenen InvoiceItems."""
    invoice_id = int(getattr(invoice, "id", 0) or 0)
    rows = []
    for item in list(getattr(invoice, "items", []) or []):
        item_id = int(getattr(item, "id", 0) or 0)
        category, error = _training_invoice_position_category(invoice, item)
        if not item_id and not error:
            error = "Position ohne InvoiceItem.id"
        rows.append({
            "invoice_id": invoice_id,
            "item_id": item_id,
            "assignment_status": assignment_status,
            "category": category,
            "error": error,
            "net": _money(getattr(item, "net_amount", 0)),
            "vat": _money(getattr(item, "vat_amount", 0)),
            "gross": _money(getattr(item, "amount", 0)),
        })
    return rows


def _training_invoice_row(
    invoice, rel, entries_by_id, ambiguous_ids, direct_invoice_ids,
    direct_invoices_by_entry, coverage_outside,
):
    from app.routes.billing import (
        _invoice_category,
        _invoice_has_deposit_items,
        _invoice_totals,
    )

    invoice_id = int(getattr(invoice, "id", 0) or 0)
    items = list(getattr(invoice, "items", []) or [])
    expected_item_ids = rel["direct_item_ids"] | rel["course_item_ids"]
    items_per_entry = defaultdict(int)
    for item in items:
        entry_id = int(getattr(item, "load_entry_id", 0) or 0)
        if entry_id:
            items_per_entry[entry_id] += 1
    mixed = any(int(getattr(item, "id", 0) or 0) not in expected_item_ids for item in items)
    mixed = mixed or any(
        count > 1 and entry_id in rel["entry_ids"]
        for entry_id, count in items_per_entry.items()
    )

    notes = set(rel["notes"])
    for entry_id in rel["direct_entry_ids"]:
        if len(direct_invoices_by_entry.get(entry_id, set())) > 1:
            notes.add(f"Mehrere direkte finale Rechnungen zu Entry {entry_id}")
    category = _invoice_category(invoice)
    if category is None:
        notes.add("Rechnungsart nicht eindeutig")
    has_deposit = _invoice_has_deposit_items(invoice)
    kind_label = _training_invoice_kind_label(
        invoice, rel, entries_by_id, category, has_deposit,
    )
    net, vat, gross = _invoice_totals(invoice)
    created_at = getattr(invoice, "created_at", None)
    service_date = getattr(invoice, "service_date", None)
    is_ambiguous = invoice_id in ambiguous_ids and invoice_id not in direct_invoice_ids
    coverage_note = ""
    if coverage_outside.get(invoice_id):
        coverage_note = "Kursrechnung kann auch Sprünge außerhalb des Filters abdecken."
    mixed_note = "Enthält weitere Rechnungspositionen." if mixed else ""
    person = getattr(invoice, "person", None)
    person_name = getattr(person, "full_name", "") if person else ""
    invoice_number = _format_statistics_invoice_label(invoice)
    invoice_sort = invoice_sort_value_from(
        getattr(invoice, "invoice_year", None), getattr(invoice, "seq_number", None),
    )
    entry_ids = sorted(rel["entry_ids"])
    course_codes = sorted(rel["course_codes"])
    all_notes = sorted(notes)
    if coverage_note:
        all_notes.append(coverage_note)
    if mixed_note:
        all_notes.append(mixed_note)

    return {
        "invoice_id": invoice_id,
        "row_type": "ambiguous_invoice" if is_ambiguous else "related_invoice",
        "item_type": kind_label,
        "invoice_kind": kind_label,
        "status_code": kind_label,
        "item_desc": "; ".join(all_notes),
        "invoice_number": invoice_number,
        "load_number": invoice_number,
        "invoice_date": created_at,
        "invoice_date_label": created_at.strftime("%d.%m.%Y") if created_at else "",
        "load_date": created_at.strftime("%d.%m.%Y") if created_at else "",
        "load_time": created_at.strftime("%H:%M") if created_at else "",
        "service_date": service_date,
        "service_date_label": service_date.strftime("%d.%m.%Y") if service_date else "",
        "person": person_name,
        "person_name": person_name,
        "person_id": getattr(invoice, "person_id", None),
        "net": net,
        "vat": vat,
        "gross": gross,
        "price_net": net,
        "price_vat": vat,
        "price_gross": gross,
        "vat_rate": "",
        "invoice_status": _invoice_status_label(
            getattr(invoice, "is_paid", False),
            getattr(invoice, "payment_method", None),
            getattr(invoice, "payment_state", None),
        ),
        "payment_method": _invoice_payment_split_label(
            getattr(invoice, "payment_method", None),
            getattr(invoice, "prepaid_voucher_amount", None),
        ),
        "invoice_year": getattr(invoice, "invoice_year", None) or "",
        "invoice_seq": getattr(invoice, "seq_number", None) or "",
        "invoice_sort": invoice_sort,
        "assignment_status": "ambiguous" if is_ambiguous else "unique",
        "_position_rows": _build_training_invoice_position_rows(
            invoice, "ambiguous" if is_ambiguous else "unique",
        ),
        "assignment_note": "; ".join(sorted(notes)),
        "mixed_note": mixed_note,
        "coverage_note": coverage_note,
        "entry_ids": entry_ids,
        "entry_ids_csv": ",".join(str(eid) for eid in entry_ids),
        "course_codes": course_codes,
        "course_codes_csv": ",".join(course_codes),
        "entry_id": "",
        "load_id": "",
    }


def _build_training_invoice_rows(matched_load_entries, args=None):
    (
        relations, ambiguous_ids, entries_by_id, direct_invoice_ids,
        direct_invoices_by_entry, coverage_outside,
    ) = _training_invoice_relation_map(matched_load_entries, args)
    if not relations:
        return [], []

    invoices = (
        Invoice.query
        .filter(
            Invoice.id.in_(sorted(relations)),
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
        )
        .options(
            joinedload(Invoice.person),
            selectinload(Invoice.items)
            .selectinload(InvoiceItem.load_entry)
            .selectinload(LoadEntry.load),
        )
        .all()
    )
    related_rows = []
    ambiguous_rows = []
    for invoice in invoices:
        invoice_id = int(getattr(invoice, "id", 0) or 0)
        row = _training_invoice_row(
            invoice, relations[invoice_id], entries_by_id, ambiguous_ids,
            direct_invoice_ids, direct_invoices_by_entry, coverage_outside,
        )
        if row["assignment_status"] == "ambiguous":
            ambiguous_rows.append(row)
        else:
            related_rows.append(row)
    sort_key = lambda row: (row["invoice_sort"] or 0, row["invoice_id"])
    related_rows.sort(key=sort_key)
    ambiguous_rows.sort(key=sort_key)
    return related_rows, ambiguous_rows


_STATISTICS_SUMMARY_ZERO = Decimal("0.00")


def _build_statistics_amount_summary(
    rows,
    *,
    net_key: str,
    vat_key: str,
    gross_key: str,
    unique_key: str | None = None,
) -> dict:
    """Summiert ausschließlich bereits dargestellte Werte, ohne Fachlogik zu ändern."""
    summary = {
        "count": 0,
        "positive_count": 0,
        "negative_count": 0,
        "zero_count": 0,
        **{
            f"{group}_{field}": _STATISTICS_SUMMARY_ZERO
            for group in ("positive", "negative", "saldo")
            for field in ("net", "vat", "gross")
        },
    }
    if not rows:
        return summary

    seen_unique_values: set[str] = set()
    for row in rows:
        if unique_key:
            raw_unique_value = row.get(unique_key)
            if raw_unique_value is not None and str(raw_unique_value).strip():
                unique_value = str(raw_unique_value).strip()
                if unique_value in seen_unique_values:
                    continue
                seen_unique_values.add(unique_value)

        summary["count"] += 1
        gross = _money(row.get(gross_key))
        if gross > 0:
            group = "positive"
        elif gross < 0:
            group = "negative"
        else:
            # Die Detailzeile bleibt sichtbar; ein Null-Brutto ändert keine Summe.
            summary["zero_count"] += 1
            continue

        summary[f"{group}_count"] += 1
        for field, key in (("net", net_key), ("vat", vat_key), ("gross", gross_key)):
            value = _money(row.get(key))
            summary[f"{group}_{field}"] += value
            summary[f"saldo_{field}"] += value

    return summary


def _build_statistics_total_amount_summary(
    matched_entries, extra_rental_items, extra_orga_items,
) -> dict:
    """Vorzeichen je Position für genau die Daten der bisherigen Gesamtsumme."""
    def amount_rows():
        for row in matched_entries:
            # matched_entries enthält Sprünge und manuelle Positionen je Zeile.
            yield {
                "net": row.get("price_net"),
                "vat": row.get("price_vat"),
                "gross": row.get("price_gross"),
            }
        for row in extra_rental_items:
            yield row
        for row in extra_orga_items:
            yield row

    # Bewusst ohne unique_key: Keine Rechnungen saldieren oder doppelt zählen.
    return _build_statistics_amount_summary(
        amount_rows(), net_key="net", vat_key="vat", gross_key="gross",
    )


_MANUAL_CATEGORY_KEYS = ("membership", "courses", "deposits", "manual", "review")


def _build_statistics_manual_category_summaries(rows) -> dict:
    """Summiert vorhandene Manualzeilen nach ihrer präsentativen Fachkategorie."""
    rows = list(rows)
    grouped = {key: [] for key in _MANUAL_CATEGORY_KEYS}
    for row in rows:
        category = row.get("manual_category") or "review"
        if category not in grouped:
            category = "review"
        grouped[category].append(row)
    grouped["total"] = rows

    summaries = {}
    for key, category_rows in grouped.items():
        summary = _build_statistics_amount_summary(
            category_rows, net_key="net", vat_key="vat", gross_key="gross",
        )
        invoice_ids = {int(row.get("invoice_id") or 0) for row in category_rows}
        summary["invoice_count"] = len(invoice_ids - {0})
        # manual_sum_* schließt auch Netto/MwSt. von Null-Brutto-Zeilen ein.
        # Die Salden werden deshalb aus allen Zeilen gebildet; die positiven und
        # negativen Felder bleiben die unveränderte Vorzeicheninformation.
        for field in ("net", "vat", "gross"):
            summary[f"saldo_{field}"] = sum(
                (_money(row.get(field)) for row in category_rows),
                _STATISTICS_SUMMARY_ZERO,
            )
        summaries[key] = summary
    return summaries


def _build_training_invoice_amount_summaries(
    related_rows, ambiguous_rows,
) -> tuple[dict, dict]:
    """Bildet Gesamt- und informative Mehrdeutigen-Summe mit disjunkter ID-Zählung."""
    keys = {
        "net_key": "net",
        "vat_key": "vat",
        "gross_key": "gross",
        "unique_key": "invoice_id",
    }
    # Mehrdeutige Zeilen zuerst: Eine ID in beiden Listen wird nur hier und damit
    # konservativ als mehrdeutig gezählt, niemals zusätzlich als eindeutige Rechnung.
    all_rows = list(ambiguous_rows or []) + list(related_rows or [])
    return (
        _build_statistics_amount_summary(all_rows, **keys),
        _build_statistics_amount_summary(ambiguous_rows, **keys),
    )


def _summarize_training_positions(rows) -> dict:
    return _build_statistics_amount_summary(
        rows,
        net_key="net",
        vat_key="vat",
        gross_key="gross",
        unique_key="item_id",
    )


def _build_training_invoice_position_summaries(
    related_rows,
    ambiguous_rows,
    filtered_invoice_ids,
    invoice_count,
    reference_total,
    reference_ambiguous,
) -> tuple[dict, dict, dict, list[str]]:
    """Summiert volle ausgewählten Belege positionsweise und prüft die Referenzwerte."""
    errors: list[str] = []
    position_rows: list[dict] = []
    ambiguous_position_rows: list[dict] = []
    seen_invoice_ids: set[int] = set()
    seen_item_ids: set[int] = set()
    ambiguous_invoice_ids: set[int] = set()

    # Wie bei der vorhandenen Rechnungssumme hat die mehrdeutige Zeile Vorrang.
    for row in list(ambiguous_rows or []) + list(related_rows or []):
        invoice_id = int(row.get("invoice_id") or 0)
        if not invoice_id:
            errors.append("Ausbildungszeile ohne invoice_id")
            continue
        if invoice_id in seen_invoice_ids:
            continue
        seen_invoice_ids.add(invoice_id)
        is_ambiguous = (
            row.get("assignment_status") == "ambiguous"
            or row.get("row_type") == "ambiguous_invoice"
        )
        if is_ambiguous:
            ambiguous_invoice_ids.add(invoice_id)
        if "_position_rows" not in row:
            errors.append(f"Rechnung {invoice_id}: keine geladenen Positionsdaten")
            continue
        for position in row.get("_position_rows") or []:
            item_id = int(position.get("item_id") or 0)
            if not item_id:
                errors.append(f"Rechnung {invoice_id}: Position ohne InvoiceItem.id")
                continue
            if item_id in seen_item_ids:
                continue
            seen_item_ids.add(item_id)
            current = dict(position)
            current["invoice_id"] = invoice_id
            current["assignment_status"] = "ambiguous" if is_ambiguous else "unique"
            if current.get("error"):
                errors.append(f"Rechnung {invoice_id}, Position {item_id}: {current['error']}")
            if current.get("category") not in _TRAINING_POSITION_CATEGORY_KEYS:
                if not current.get("error"):
                    errors.append(
                        f"Rechnung {invoice_id}, Position {item_id}: keine gültige Kategorie"
                    )
            position_rows.append(current)
            if is_ambiguous:
                ambiguous_position_rows.append(current)

    expected_invoice_ids = {int(value) for value in (filtered_invoice_ids or set())}
    if seen_invoice_ids != expected_invoice_ids:
        errors.append(
            "Positionsrechnungen weichen von filtered_invoice_ids ab: "
            f"positionen={sorted(seen_invoice_ids)}, filter={sorted(expected_invoice_ids)}"
        )
    if len(seen_invoice_ids) != int(invoice_count):
        errors.append(
            f"Rechnungsanzahl abweichend: positionen={len(seen_invoice_ids)}, KPI={invoice_count}"
        )
    if len(ambiguous_invoice_ids) != int(reference_ambiguous.get("count", 0)):
        errors.append(
            "Mehrdeutigenanzahl abweichend: "
            f"positionen={len(ambiguous_invoice_ids)}, referenz={reference_ambiguous.get('count', 0)}"
        )

    total = _summarize_training_positions(position_rows)
    categories = {
        key: _summarize_training_positions([
            row for row in position_rows if row.get("category") == key
        ])
        for key in _TRAINING_POSITION_CATEGORY_KEYS
    }
    ambiguous = _summarize_training_positions(ambiguous_position_rows)

    category_gross = sum(
        (summary["saldo_gross"] for summary in categories.values()),
        _STATISTICS_SUMMARY_ZERO,
    )
    reference_gross = reference_total["saldo_gross"]
    if total["saldo_gross"] != reference_gross:
        errors.append(
            f"Positionssaldo {total['saldo_gross']} weicht vom Rechnungssaldo {reference_gross} ab"
        )
    if category_gross != reference_gross:
        errors.append(
            f"Kategoriesumme {category_gross} weicht vom Rechnungssaldo {reference_gross} ab"
        )
    if ambiguous["saldo_gross"] != reference_ambiguous["saldo_gross"]:
        errors.append(
            "Mehrdeutiger Positionssaldo "
            f"{ambiguous['saldo_gross']} weicht von der Referenz "
            f"{reference_ambiguous['saldo_gross']} ab"
        )

    return total, categories, ambiguous, list(dict.fromkeys(errors))


def _build_statistics_context(args):
    training_mode = _training_statistics_filter_active(args)
    print_filter_summary: list[str] = []

    def _arg_checked(name: str, default: bool) -> bool:
        raw = args.get(name)
        if raw is None:
            return default
        return str(raw).strip().lower() in {"1", "true", "yes", "on", "ja"}

    show_col_net = _arg_checked("show_net", False)
    show_col_vat = _arg_checked("show_vat", False)
    show_col_vatrate = _arg_checked("show_vatrate", False)
    show_col_payment = _arg_checked("show_payment", False)
    show_col_invoice_number = _arg_checked("show_invoice_number", False)
    show_col_gross = _arg_checked("show_gross", True)

    def _fmt_filter_date(value: str) -> str:
        try:
            return datetime.strptime(value, "%Y-%m-%d").strftime("%d.%m.%Y")
        except Exception:
            return value

    selected_airfield_ids = _statistics_id_selection(args, "airfield_id")
    selected_aircraft_ids = _statistics_id_selection(args, "aircraft_id")
    selected_person_ids = _statistics_id_selection(args, "person_id")

    completed_airfield_ids = (
        db.session.query(Load.airfield_id)
        .filter(Load.status == "completed")
        .distinct()
    )
    completed_aircraft_ids = (
        db.session.query(Load.aircraft_id)
        .filter(Load.status == "completed")
        .distinct()
    )
    airfields = (
        Flugplatz.query
        .filter(Flugplatz.id.in_(completed_airfield_ids))
        .order_by(Flugplatz.name.asc())
        .all()
    )
    aircrafts = (
        Aircraft.query
        .filter(Aircraft.id.in_(completed_aircraft_ids))
        .order_by(Aircraft.type.asc(), Aircraft.registration.asc())
        .all()
    )

    completed_person_ids = (
        db.session.query(LoadEntry.person_id)
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(Load.status == "completed")
        .distinct()
    )
    invoice_person_ids = (
        db.session.query(Invoice.person_id)
        .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .filter(
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
            InvoiceItem.load_entry_id.is_(None),
        )
        .distinct()
    )
    persons = (
        Person.query
        .filter(or_(
            Person.id.in_(completed_person_ids),
            Person.id.in_(invoice_person_ids),
        ))
        .order_by(Person.last_name.asc(), Person.first_name.asc())
        .all()
    )
    statuses = [
        SimpleNamespace(
            code=code,
            label=STATISTICS_TRAINING_STATUS_LABELS.get(
                code, status_display_label(code)
            ),
            sort_order=getattr(definition, "sort_order", 0),
        )
        for code, definition in _active_status_defs_canonical().items()
    ]
    # Anzeigereihenfolge ausschließlich für /loads/statistics.
    # Die Datenbank und `sort_order` bleiben unverändert; nicht gelistete
    # Status behalten die bisherige DB-Reihenfolge (stabiler Sort) und landen
    # am Ende der Liste.
    _stats_status_rank = {code: idx for idx, code in enumerate(STATISTICS_STATUS_ORDER)}
    statuses.sort(
        key=lambda s: (
            _stats_status_rank.get(s.code, len(STATISTICS_STATUS_ORDER)),
            s.code,
        )
    )
    # Reine Abrechnungsbestandteile (Orga / Miete *) sind keine echten
    # Sprungstatus und werden in der Statusauswahl nicht angeboten.
    # Sie werden separat über den Filter "Zusatzpositionen" gefiltert.
    statuses = [
        s for s in statuses
        if (s.code or "").strip() not in STATISTICS_EXTRA_POSITION_STATUS_CODES
        and s.code != "Schüler"  # Durch die eigene Gruppe ersetzt; Legacy-Parameter bleibt gültig.
    ]

    date_from = (args.get("from") or "").strip()
    date_to = (args.get("to") or "").strip()
    if date_from or date_to:
        pretty_from = _fmt_filter_date(date_from) if date_from else ""
        pretty_to = _fmt_filter_date(date_to) if date_to else ""
        if date_from and date_to:
            print_filter_summary.append(f"Zeitraum: {pretty_from} bis {pretty_to}")
        elif date_from:
            print_filter_summary.append(f"Zeitraum ab {pretty_from}")
        else:
            print_filter_summary.append(f"Zeitraum bis {pretty_to}")

    if selected_airfield_ids:
        names = {af.id: af.name for af in airfields}
        labels = [names.get(id_, f"ID {id_}") for id_ in selected_airfield_ids]
        print_filter_summary.append(f"Flugplatz: {', '.join(labels)}")

    if selected_aircraft_ids:
        names = {
            ac.id: f"{ac.type} - {ac.registration}".strip(" -")
            for ac in aircrafts
        }
        labels = [names.get(id_, f"ID {id_}") for id_ in selected_aircraft_ids]
        print_filter_summary.append(f"Flugzeug: {', '.join(labels)}")

    if selected_person_ids:
        names = {p.id: p.full_name for p in persons}
        labels = [names.get(id_, f"ID {id_}") for id_ in selected_person_ids]
        print_filter_summary.append(f"Person: {', '.join(labels)}")

    selected_statuses = [s.label for s in statuses if s.code in args.getlist("status_code")]
    selected_statuses.extend(
        group["label"]
        for token, group in STATISTICS_TRAINING_GROUPS.items()
        if token in args.getlist("status_code")
    )
    if selected_statuses:
        print_filter_summary.append(f"Status: {', '.join(selected_statuses)}")

    selected_extra_types = _selected_statistics_extra_types(args)
    if selected_extra_types:
        extra_labels = [STATISTICS_EXTRA_TYPE_LABELS[t] for t in selected_extra_types]
        print_filter_summary.append(f"Zusatzpositionen: {', '.join(extra_labels)}")

    if args.get("tanken") == "1":
        print_filter_summary.append("Tanken: Ja")
    elif args.get("tanken") == "0":
        print_filter_summary.append("Tanken: Nein")

    if args.get("gear_rental") == "1":
        print_filter_summary.append("Schirmmiete: Ja")
    elif args.get("gear_rental") == "0":
        print_filter_summary.append("Schirmmiete: Nein")

    if args.get("orga") == "1":
        print_filter_summary.append("Orga: Ja")

    loads = _build_stats_query(args).all()

    (
        loads,
        extra_rental_items, extra_orga_items,
        extra_rental_sum_net, extra_rental_sum_vat, extra_rental_sum_gross,
        extra_orga_sum_net, extra_orga_sum_vat, extra_orga_sum_gross
    ) = _compute_extras_from_completed_loads(loads, args)

    entry_matches = _make_entry_matcher(args)
    extra_position_no_results = False
    qualifying_person_ids: set[int] | None = None

    if selected_extra_types:
        # Pass 1 (siehe oben): qualifizierende Personen + relevante Loads
        # ermitteln. Orga berücksichtigt zusätzlich das Preismodell, aus dem
        # die Orga tatsächlich entsteht; Schirmmiete bleibt unverändert.
        _base_entry_matches = entry_matches
        _qualifying_person_ids, _keep_load_ids = _extra_position_filter_person_and_load_ids(
            loads,
            selected_extra_types,
            extra_orga_items,
            extra_rental_items,
            _base_entry_matches,
        )

        if not _qualifying_person_ids or not _keep_load_ids:
            extra_position_no_results = True
            loads = []
            extra_rental_items = []
            extra_orga_items = []
            extra_rental_sum_net = Decimal("0.00")
            extra_rental_sum_vat = Decimal("0.00")
            extra_rental_sum_gross = Decimal("0.00")
            extra_orga_sum_net = Decimal("0.00")
            extra_orga_sum_vat = Decimal("0.00")
            extra_orga_sum_gross = Decimal("0.00")
        else:
            # Pass 2: gesamte Statistik auf die passenden Personen/Loads reduzieren.
            qualifying_person_ids = _qualifying_person_ids

            def entry_matches(e: LoadEntry) -> bool:
                return (
                    _base_entry_matches(e)
                    and int(getattr(e, "person_id", 0) or 0) in qualifying_person_ids
                )

            loads = [l for l in loads if getattr(l, "id", None) in _keep_load_ids]
            (
                loads,
                extra_rental_items, extra_orga_items,
                extra_rental_sum_net, extra_rental_sum_vat, extra_rental_sum_gross,
                extra_orga_sum_net, extra_orga_sum_vat, extra_orga_sum_gross
            ) = _compute_extras_from_completed_loads(
                loads,
                args,
                restrict_person_ids=qualifying_person_ids,
            )

    # Im Ausbildungsmodus werden manuelle Finanzpositionen nicht als Sprünge gezählt.
    manual_invoice_rows = [] if training_mode else _build_manual_invoice_item_rows(args)
    if selected_extra_types:
        # Bei aktivem Zusatzpositionsfilter (Orga/Schirmmiete) gehören manuelle
        # Rechnungen (Beiträge, Kurse, …) nicht zur Ergebnismenge – sie haben
        # keinen fachlichen Bezug zu den gewählten Zusatzpositionen.
        manual_invoice_rows = []
    manual_invoice_count = len({r.get("invoice_number") for r in manual_invoice_rows if r.get("invoice_number")})
    manual_item_count = len(manual_invoice_rows)
    manual_sum_gross = sum(Decimal(str(r.get("gross") or "0.00")) for r in manual_invoice_rows)
    manual_sum_net = sum(Decimal(str(r.get("net") or "0.00")) for r in manual_invoice_rows)
    manual_sum_vat = sum(Decimal(str(r.get("vat") or "0.00")) for r in manual_invoice_rows)

    stats_entry_ids = [
        int(getattr(e, "id", 0) or 0)
        for l in loads
        for e in (getattr(l, "entries", None) or [])
        if int(getattr(e, "id", 0) or 0) > 0
    ]
    invoice_info_by_entry = _build_invoice_info_by_entry(stats_entry_ids)

    total_loads = len(loads)
    total_entries = 0
    tank_loads = 0
    gear_entries = 0

    gross_sum_est = Decimal("0.00")
    net_sum_est = Decimal("0.00")
    vat_sum_est = Decimal("0.00")

    # Sprung-Summen (nur Sprungpreise, Orga/Schirmmiete kommen später dazu)

    status_counts: dict[str, int] = {}
    day_counts: dict[str, int] = {}
    per_load = {}
    matched_load_entries = []

    for l in loads:
        if getattr(l, "fuel_required", False):
            tank_loads += 1

        eff_dt = getattr(l, "actual_time", None) or getattr(l, "created_at", None)
        if eff_dt:
            key = eff_dt.strftime("%Y-%m-%d")
            day_counts[key] = day_counts.get(key, 0) + 1

        matched_count = 0
        matched_payload = 0.0

        for e in (getattr(l, "entries", None) or []):
            if not entry_matches(e):
                continue

            matched_load_entries.append((l, e))
            matched_count += 1
            total_entries += 1

            if getattr(e, "gear_rental", False):
                gear_entries += 1

            sc = (getattr(e, "status_code", "") or "").strip()
            if sc:
                status_counts[sc] = status_counts.get(sc, 0) + 1

            try:
                if getattr(e, "payload_kg", None) is not None:
                    matched_payload += float(getattr(e, "payload_kg", 0) or 0)
                else:
                    matched_payload += float(getattr(e, "calculated_payload", 0) or 0)
            except Exception:
                pass

            try:
                entry_invoice_info = invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {})
                if entry_invoice_info:
                    gross = _money(entry_invoice_info.get("gross") or "0.00")
                    net = _money(entry_invoice_info.get("net") or "0.00")
                    vat = _money(entry_invoice_info.get("vat") or "0.00")
                    vat_rate = _money(entry_invoice_info.get("vat_rate") or "0.00")
                else:
                    gross = _money(BillingService.calculate_price_for_entry(e))
                    vat_rate = _money(BillingService.get_entry_vat_rate(e))
                    net, vat = BillingService.split_gross_into_net_and_vat(gross=gross, vat_rate=vat_rate)
                gross_sum_est += gross
                net_sum_est += _money(net)
                vat_sum_est += _money(vat)
            except Exception:
                pass

        per_load[getattr(l, "id", None)] = {
            "matched_count": matched_count,
            "matched_payload": matched_payload,
        }

    # total_entries zählt ausschließlich reale LoadEntries. Manuelle
    # Rechnungspositionen bleiben separat in manual_invoice_rows/matched_entries.

    # Gesamttotals (Sprünge + Schirmmiete + Orga) — nach der For-Schleife, wenn gross_sum_est befüllt ist
    gross_sum_jumps = gross_sum_est
    net_sum_jumps = net_sum_est
    vat_sum_jumps = vat_sum_est
    gross_sum_total = gross_sum_jumps + extra_rental_sum_gross + extra_orga_sum_gross + manual_sum_gross
    net_sum_total = net_sum_jumps + extra_rental_sum_net + extra_orga_sum_net + manual_sum_net
    vat_sum_total = vat_sum_jumps + extra_rental_sum_vat + extra_orga_sum_vat + manual_sum_vat

    matched_entries = []
    for l in loads:
        eff_dt = getattr(l, "actual_time", None) or getattr(l, "created_at", None)
        for e in (getattr(l, "entries", None) or []):
            if not entry_matches(e):
                continue

            gross = net = vat = vat_rate = Decimal("0.00")
            try:
                entry_invoice_info = invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {})
                if entry_invoice_info:
                    gross = _money(entry_invoice_info.get("gross") or "0.00")
                    net = _money(entry_invoice_info.get("net") or "0.00")
                    vat = _money(entry_invoice_info.get("vat") or "0.00")
                    vat_rate = _money(entry_invoice_info.get("vat_rate") or "0.00")
                else:
                    gross = _money(BillingService.calculate_price_for_entry(e))
                    vat_rate = _money(BillingService.get_entry_vat_rate(e))
                    net, vat = BillingService.split_gross_into_net_and_vat(gross=gross, vat_rate=vat_rate)
            except Exception:
                pass

            status_css_class = _archive_entry_css_class(l, e)
            status_bg, status_border = _archive_colors_from_css_class(status_css_class)

            matched_entries.append({
                "date": eff_dt,
                "time": eff_dt.strftime("%H:%M") if eff_dt else "",
                "entry_id": getattr(e, "id", None),
                "load_id": getattr(l, "id", None),
                "load_number": getattr(l, "load_number", ""),
                "load_label": f"Load {getattr(l, 'load_number', '')}",
                "airfield": getattr(getattr(l, "airfield", None), "name", ""),
                "aircraft": f"{getattr(getattr(l, 'aircraft', None), 'type', '')} {getattr(getattr(l, 'aircraft', None), 'registration', '')}".strip(),
                "person": getattr(getattr(e, "person", None), "full_name", ""),
                "person_id": getattr(e, "person_id", None),
                "status": (getattr(e, "status_code", "") or "").strip(),
                "status_codes": [((getattr(e, "status_code", "") or "").strip())] if (getattr(e, "status_code", "") or "").strip() else [],
                "payment_method": invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {}).get("payment_method", ""),
                "invoice_status": invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {}).get("invoice_status", "offen"),
                "invoice_number": invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {}).get("invoice_number", _invoice_number_missing_label()),
                "invoice_year": invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {}).get("invoice_year", ""),
                "invoice_seq": invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {}).get("invoice_seq", ""),
                "invoice_sort": invoice_info_by_entry.get(int(getattr(e, "id", 0) or 0), {}).get("invoice_sort", 0),
                "height_m": getattr(e, "height_m", None),
                "price_gross": gross,
                "price_net": _money(net),
                "price_vat": _money(vat),
                "vat_rate": vat_rate,
                "status_css_class": status_css_class,
                "status_bg": status_bg,
                "status_border": status_border,
            })

    for row in manual_invoice_rows:
        matched_entries.append({
            "date": row.get("effective_dt"),
            "time": row.get("load_time", ""),
            "entry_id": None,
            "load_id": None,
            "load_number": row.get("load_number", ""),
            "load_label": row.get("load_number", ""),
            "airfield": row.get("airfield") or "flugplatzunabhängig",
            "aircraft": "",
            "person": row.get("person_name", ""),
            "person_id": row.get("person_id", None),
            "status": row.get("status_code", ""),
            "status_codes": list(row.get("status_codes") or []),
            "payment_method": row.get("payment_method", ""),
            "invoice_number": row.get("invoice_number", _invoice_number_missing_label()),
            "invoice_sort": row.get("invoice_sort", 0),
            "height_m": None,
            "price_gross": Decimal(str(row.get("gross") or "0.00")),
            "price_net": Decimal(str(row.get("net") or "0.00")),
            "price_vat": Decimal(str(row.get("vat") or "0.00")),
            "vat_rate": Decimal(str(row.get("vat_rate") or "0.00")),
            "status_css_class": "",
            "status_bg": "",
            "status_border": "",
        })

    related_invoice_rows = []
    ambiguous_invoice_rows = []
    if training_mode:
        # Bereich B verwendet exakt dieselbe Entry-Menge wie Bereich A.
        related_invoice_rows, ambiguous_invoice_rows = _build_training_invoice_rows(
            matched_load_entries, args,
        )
        # Verbindliche Identität zwischen Sprungliste und angezeigter Anzahl.
        total_entries = len(matched_entries)

    filtered_invoice_ids = _statistics_filtered_invoice_ids({
        "matched_entries": matched_entries,
        "manual_invoice_rows": manual_invoice_rows,
        "related_invoice_rows": related_invoice_rows,
        "ambiguous_invoice_rows": ambiguous_invoice_rows,
    })
    invoice_count = len(filtered_invoice_ids)
    invoice_overview_rows = (
        [] if training_mode else _build_general_invoice_overview_rows(
            filtered_invoice_ids,
            matched_entries,
            manual_invoice_rows,
        )
    )

    # Reine Präsentationssummen aus den bereits dargestellten Zeilen. Diese Werte
    # werden nicht in die bestehenden Finanz- oder Statistik-Gesamtsummen eingerechnet.
    positions_summary = _build_statistics_amount_summary(
        matched_entries,
        net_key="price_net",
        vat_key="price_vat",
        gross_key="price_gross",
    )
    invoice_overview_summary = _build_statistics_amount_summary(
        invoice_overview_rows,
        net_key="net",
        vat_key="vat",
        gross_key="gross",
        unique_key="invoice_id",
    )
    training_invoice_summary, training_ambiguous_invoice_summary = (
        _build_training_invoice_amount_summaries(
            related_invoice_rows,
            ambiguous_invoice_rows,
        )
    )
    training_position_summary = _summarize_training_positions([])
    training_position_category_summaries = {
        key: _summarize_training_positions([])
        for key in _TRAINING_POSITION_CATEGORY_KEYS
    }
    training_position_ambiguous_summary = _summarize_training_positions([])
    training_position_errors: list[str] = []
    if training_mode:
        (
            training_position_summary,
            training_position_category_summaries,
            training_position_ambiguous_summary,
            training_position_errors,
        ) = _build_training_invoice_position_summaries(
            related_invoice_rows,
            ambiguous_invoice_rows,
            filtered_invoice_ids,
            invoice_count,
            training_invoice_summary,
            training_ambiguous_invoice_summary,
        )
        for error in training_position_errors:
            current_app.logger.warning(
                "Statistik-Rechnungspositionszeile ausgeblendet: %s", error,
            )
    extra_rental_summary = _build_statistics_amount_summary(
        extra_rental_items,
        net_key="net",
        vat_key="vat",
        gross_key="gross",
    )
    extra_orga_summary = _build_statistics_amount_summary(
        extra_orga_items,
        net_key="net",
        vat_key="vat",
        gross_key="gross",
    )
    manual_category_summaries = _build_statistics_manual_category_summaries(
        manual_invoice_rows,
    )
    total_amount_summary = _build_statistics_total_amount_summary(
        matched_entries, extra_rental_items, extra_orga_items,
    )

    day_series = sorted(day_counts.items(), key=lambda x: x[0])
    status_series = sorted(status_counts.items(), key=lambda x: (-x[1], x[0]))
    max_day = max([c for _, c in day_series], default=0)
    max_status = max([c for _, c in status_series], default=0)

    jumper_by_id: dict[int, dict] = {}
    for r in matched_entries:
        if not r.get("entry_id"):
            continue
        pid = r.get("person_id")
        pname = r.get("person") or ""
        if not pid:
            continue
        if pid not in jumper_by_id:
            jumper_by_id[pid] = {
                "person_id": pid,
                "person_name": pname,
                "total": 0,
                "by_status": {},
            }
        jumper_by_id[pid]["total"] += 1
        by_status = jumper_by_id[pid]["by_status"]
        row_status_codes = [
            (code or "").strip()
            for code in list(r.get("status_codes") or [])
            if (code or "").strip()
        ]
        if row_status_codes:
            for sc in row_status_codes:
                by_status[sc] = by_status.get(sc, 0) + 1
        else:
            sc = (r.get("status") or "").strip()
            if sc:
                by_status[sc] = by_status.get(sc, 0) + 1

    jumper_ranking = sorted(
        jumper_by_id.values(),
        key=lambda x: (-x["total"], x["person_name"].lower()),
    )

    generated_at = now_berlin().replace(tzinfo=None)
    period_value = "Alle Daten"
    if print_filter_summary and print_filter_summary[0].startswith("Zeitraum"):
        period_value = print_filter_summary[0].split(": ", 1)[-1]

    ranking_max = jumper_ranking[0]["total"] if jumper_ranking else 0
    report_period_is_filtered = period_value != "Alle Daten"

    return {
        "training_mode": training_mode,
        "loads": loads,
        "airfields": airfields,
        "aircrafts": aircrafts,
        "persons": persons,
        "selected_airfield_ids": selected_airfield_ids,
        "selected_aircraft_ids": selected_aircraft_ids,
        "selected_person_ids": selected_person_ids,
        "statuses": statuses,
        "training_status_groups": STATISTICS_TRAINING_GROUPS,
        "selected_extra_types": selected_extra_types,
        "extra_position_no_results": extra_position_no_results,
        "extra_position_no_results_message": (
            "Für die gewählten Zusatzpositionen wurden keine passenden Personen oder Positionen gefunden. "
            "Bitte erweitern Sie den Zeitraum oder ändern Sie die Filter."
        ),
        "total_loads": total_loads,
        "total_entries": total_entries,
        "invoice_count": invoice_count,
        "filtered_invoice_ids": filtered_invoice_ids,
        "tank_loads": tank_loads,
        "gear_entries": gear_entries,
        "gross_sum_est": gross_sum_est,
        "net_sum_est": net_sum_est,
        "vat_sum_est": vat_sum_est,
        "gross_sum_jumps": gross_sum_jumps,
        "net_sum_jumps": net_sum_jumps,
        "vat_sum_jumps": vat_sum_jumps,
        "gross_sum_total": gross_sum_total,
        "net_sum_total": net_sum_total,
        "vat_sum_total": vat_sum_total,
        "day_series": day_series,
        "status_series": status_series,
        "max_day": max_day,
        "max_status": max_status,
        "per_load": per_load,
        "matched_entries": matched_entries,
        "positions_summary": positions_summary,
        "total_amount_summary": total_amount_summary,
        "related_invoice_rows": related_invoice_rows,
        "ambiguous_invoice_rows": ambiguous_invoice_rows,
        "training_invoice_summary": training_invoice_summary,
        "training_ambiguous_invoice_summary": training_ambiguous_invoice_summary,
        "training_position_summary": training_position_summary,
        "training_position_category_summaries": training_position_category_summaries,
        "training_position_ambiguous_summary": training_position_ambiguous_summary,
        "training_position_errors": training_position_errors,
        "invoice_overview_rows": invoice_overview_rows,
        "invoice_overview_summary": invoice_overview_summary,
        "jumper_ranking": jumper_ranking,
        "extra_rental_items": extra_rental_items,
        "extra_rental_summary": extra_rental_summary,
        "extra_rental_sum_net": extra_rental_sum_net,
        "extra_rental_sum_vat": extra_rental_sum_vat,
        "extra_rental_sum_gross": extra_rental_sum_gross,
        "extra_orga_items": extra_orga_items,
        "extra_orga_summary": extra_orga_summary,
        "extra_orga_sum_net": extra_orga_sum_net,
        "extra_orga_sum_vat": extra_orga_sum_vat,
        "extra_orga_sum_gross": extra_orga_sum_gross,
        "manual_invoice_rows": manual_invoice_rows,
        "manual_category_summaries": manual_category_summaries,
        "manual_invoice_count": manual_invoice_count,
        "manual_item_count": manual_item_count,
        "manual_sum_gross": manual_sum_gross,
        "manual_sum_net": manual_sum_net,
        "manual_sum_vat": manual_sum_vat,
        "print_generated_at": generated_at,
        "print_filter_summary": print_filter_summary,
        "query_string": request.query_string.decode("utf-8"),
        "collapsible_block_ids": list(STATISTICS_COLLAPSIBLE_BLOCK_IDS),
        "collapsed_block_ids": _statistics_collapsed_block_ids(args),
        "pdf_title": "Statistikbericht",
        "pdf_subtitle": "Auswertung durchgeführter Loads",
        "report_period_label": period_value,
        "report_period_is_filtered": report_period_is_filtered,
        "ranking_preview": jumper_ranking[:12],
        "ranking_max": ranking_max,
        "status_preview": status_series[:10],
        "day_preview": day_series[:10],
        "show_col_net": show_col_net,
        "show_col_vat": show_col_vat,
        "show_col_vatrate": show_col_vatrate,
        "show_col_payment": show_col_payment,
        "show_col_invoice_number": show_col_invoice_number,
        "show_col_gross": show_col_gross,
        "report_signature_roles": [
            "Erstellt von",
            "Geprüft von",
            "Freigabe Verein",
        ],
        "summary_tiles": [
            {"label": "Durchgeführte Loads", "value": total_loads},
            {"label": "Tatsächliche Sprünge", "value": total_entries},
            {"label": "Tank-Stops", "value": tank_loads},
            {"label": "Schirmmiete-Positionen", "value": gear_entries},
            {"label": "Rechnungen", "value": invoice_count},
            {"label": "Brutto Sprünge", "value": _fmt_money_de(gross_sum_jumps)},
            {"label": "Brutto Schirmmiete", "value": _fmt_money_de(extra_rental_sum_gross)},
            {"label": "Brutto Orga", "value": _fmt_money_de(extra_orga_sum_gross)},
            {"label": "BRUTTO GESAMT", "value": _fmt_money_de(gross_sum_total)},
            {"label": "Netto gesamt", "value": _fmt_money_de(net_sum_total)},
            {"label": "MwSt gesamt", "value": _fmt_money_de(vat_sum_total)},
            {"label": "Zeitraum", "value": period_value},
        ],
    }


def _statistics_arg_pairs(args) -> list[tuple]:
    try:
        return list(args.items(multi=True))
    except (AttributeError, TypeError):
        return list(args.items())


def _statistics_args_without(args, names: set[str]) -> MultiDict:
    """Args-Kopie mit erhaltenen wiederholten Parametern außer ``names``."""
    return MultiDict(
        (key, value)
        for key, value in _statistics_arg_pairs(args)
        if key not in names
    )


def _statistics_option_cache_key(args) -> tuple:
    return tuple(sorted(
        (str(key), "" if value is None else str(value))
        for key, value in _statistics_arg_pairs(args)
    ))


def _statistics_slim_load_evaluation(args) -> dict:
    rows = (
        _build_stats_query(args)
        .with_entities(Load.id, Load.airfield_id, Load.aircraft_id)
        .order_by(None)
        .distinct()
        .all()
    )
    return {
        "loads": None,
        "rows": rows,
        "entry_matches": _make_entry_matcher(args),
        "person_ids": None,
    }


def _statistics_option_evaluation(args, cache: dict) -> dict:
    key = _statistics_option_cache_key(args)
    if key not in cache:
        cache[key] = _statistics_slim_load_evaluation(args)
    return cache[key]


def _statistics_option_dimension_ids(evaluation: dict, dimension: str) -> set[int]:
    source = evaluation["rows"] if evaluation["rows"] is not None else evaluation["loads"]
    attribute = f"{dimension}_id"
    return {
        int(value)
        for row in source or []
        if (value := getattr(row, attribute, None)) is not None and int(value) > 0
    }


def _statistics_option_person_ids(evaluation: dict) -> set[int]:
    cached = evaluation.get("person_ids")
    if cached is not None:
        return set(cached)

    entry_matches = evaluation["entry_matches"]
    loads = evaluation["loads"]
    if loads is not None:
        person_ids = {
            int(getattr(entry, "person_id", 0) or 0)
            for load in loads
            for entry in (getattr(load, "entries", None) or [])
            if entry_matches(entry) and int(getattr(entry, "person_id", 0) or 0) > 0
        }
    else:
        load_ids = [int(row.id) for row in evaluation["rows"] or []]
        entries = (
            LoadEntry.query.filter(LoadEntry.load_id.in_(load_ids)).all()
            if load_ids else []
        )
        person_ids = {
            int(getattr(entry, "person_id", 0) or 0)
            for entry in entries
            if entry_matches(entry) and int(getattr(entry, "person_id", 0) or 0) > 0
        }

    evaluation["person_ids"] = person_ids
    return set(person_ids)


def _merge_statistics_options(existing, model, eligible_ids, selected_ids, sort_key):
    """Vereinigt passende und ausgewählte Optionen, ohne IDs still zu entfernen."""
    eligible_ids = set(eligible_ids)
    selected_ids = set(selected_ids)
    visible_ids = eligible_ids | selected_ids
    by_id = {
        int(item.id): item
        for item in existing
        if int(item.id) in visible_ids
    }

    missing_ids = visible_ids - set(by_id)
    if missing_ids:
        for item in model.query.filter(model.id.in_(sorted(missing_ids))).all():
            by_id[int(item.id)] = item

    return (
        sorted(by_id.values(), key=sort_key),
        set(by_id),
        selected_ids - eligible_ids,
    )


def _apply_dependent_statistics_options(args, context) -> None:
    actual_person_ids = {
        int(row.get("person_id") or 0)
        for row in context["matched_entries"]
        if row.get("entry_id") and int(row.get("person_id") or 0) > 0
    }
    evaluation_cache = {
        _statistics_option_cache_key(args): {
            "loads": context["loads"],
            "rows": None,
            "entry_matches": None,
            "person_ids": actual_person_ids,
        }
    }

    def evaluation_without(name):
        variant = _statistics_args_without(args, {name})
        return _statistics_option_evaluation(variant, evaluation_cache)

    airfield_evaluation = evaluation_without("airfield_id")
    aircraft_evaluation = evaluation_without("aircraft_id")
    person_evaluation = evaluation_without("person_id")

    eligible_airfield_ids = _statistics_option_dimension_ids(airfield_evaluation, "airfield")
    eligible_aircraft_ids = _statistics_option_dimension_ids(aircraft_evaluation, "aircraft")
    eligible_person_ids = _statistics_option_person_ids(person_evaluation)

    # Rechnungspositionen ohne Load-Bezug bleiben im allgemeinen Modus auch bei
    # gesetzten Load-Dimensionen als personenbezogene Option erhalten.
    if not context["training_mode"]:
        invoice_args = _statistics_args_without(
            args, {"person_id", "airfield_id", "aircraft_id"}
        )
        invoice_key = _statistics_option_cache_key(invoice_args)
        invoice_cache = {_statistics_option_cache_key(args): context["manual_invoice_rows"]}
        if invoice_key not in invoice_cache:
            invoice_cache[invoice_key] = _build_manual_invoice_item_rows(invoice_args)
        eligible_person_ids.update(
            int(row.get("person_id") or 0)
            for row in invoice_cache[invoice_key]
            if int(row.get("person_id") or 0) > 0
        )

    airfields, airfield_option_ids, airfields_without_load_ids = _merge_statistics_options(
        context["airfields"], Flugplatz,
        eligible_airfield_ids, context["selected_airfield_ids"],
        lambda item: item.name or "",
    )
    aircrafts, aircraft_option_ids, aircrafts_without_load_ids = _merge_statistics_options(
        context["aircrafts"], Aircraft,
        eligible_aircraft_ids, context["selected_aircraft_ids"],
        lambda item: (item.type or "", item.registration or ""),
    )
    persons, person_option_ids, persons_without_results_ids = _merge_statistics_options(
        context["persons"], Person,
        eligible_person_ids, context["selected_person_ids"],
        lambda item: (item.last_name or "", item.first_name or ""),
    )

    context.update(
        airfields=airfields,
        aircrafts=aircrafts,
        persons=persons,
        airfield_option_ids=airfield_option_ids,
        aircraft_option_ids=aircraft_option_ids,
        person_option_ids=person_option_ids,
        airfields_without_load_ids=airfields_without_load_ids,
        aircrafts_without_load_ids=aircrafts_without_load_ids,
        persons_without_results_ids=persons_without_results_ids,
    )


def _build_statistics_html_context(args) -> dict:
    context = _build_statistics_context(args)
    if _selected_statistics_extra_types(args):
        # Alternative A ist hier bewusst begrenzt: keine zusätzliche
        # Orga-/Schirmmietberechnung und keine eingeschränkten Optionslisten.
        context.update(
            airfield_option_ids={item.id for item in context["airfields"]},
            aircraft_option_ids={item.id for item in context["aircrafts"]},
            person_option_ids={item.id for item in context["persons"]},
            airfields_without_load_ids=set(),
            aircrafts_without_load_ids=set(),
            persons_without_results_ids=set(),
        )
        return context
    _apply_dependent_statistics_options(args, context)
    return context


@bp_load.route("/statistics", endpoint="statistics_view")
def statistics_view():
    return render_template("statistics/index.html", **_build_statistics_html_context(request.args))


@bp_load.route("/statistics/report.pdf", endpoint="statistics_report_pdf")
def statistics_report_pdf():
    context = _build_statistics_context(request.args)
    compact_raw = (request.args.get("compact") or "").strip().lower()
    compact_mode = compact_raw in {"1", "true", "yes", "on", "kompakt"}

    training_mode = bool(context.get("training_mode"))
    billing_config = BillingConfig.query.first()
    static_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "static", "img"))

    logo_filename = getattr(billing_config, "logo_filename", None) or "Head_Logo.png"
    logo_data_uri = _image_to_data_uri(os.path.join(static_dir, logo_filename))
    secondary_logo_data_uri = _image_to_data_uri(os.path.join(static_dir, "Logo_DZ.png"))
    fallback_logo_data_uri = _image_to_data_uri(os.path.join(static_dir, "HU_Bleistift.png"))

    period = (request.args.get("period") or "all").strip().lower() or "all"
    from_str = (request.args.get("from") or "").strip()
    to_str = (request.args.get("to") or "").strip()

    billing_period = period
    if billing_period == "all" and (from_str or to_str):
        billing_period = "range"

    billing_ctx = {}
    if not training_mode:
        # Nur die allgemeine Statistik verwendet den bisherigen Billing-Zeitraum.
        from app.routes.billing import _build_invoice_list_context
        billing_ctx = _build_invoice_list_context(
            period=billing_period,
            from_str=from_str,
            to_str=to_str,
        )

    period_slug_map = {
        "all": "alle",
        "today": "heute",
        "week": "woche",
        "month": "monat",
        "year": "jahr",
        "range": "zeitraum",
    }
    period_slug = period_slug_map.get(period, "alle")

    if period == "range" and (from_str or to_str):
        from_part = from_str.replace("-", "_") if from_str else "offen"
        to_part = to_str.replace("-", "_") if to_str else "offen"
        period_part = f"{period_slug}_{from_part}-{to_part}"
    else:
        period_part = period_slug

    generated_at_local = context.get("print_generated_at") or now_local().replace(tzinfo=None)
    compact_slug = "_kompakt" if compact_mode else ""
    report_filename = (
        f"Abrechnung_Statistikbericht_{period_part}{compact_slug}_"
        f"{generated_at_local.strftime('%Y_%m_%d_%H_%M')}.pdf"
    )

    # Im Ausbildungsmodus gibt es bewusst keine gemeinsame Einnahmensumme.
    billing_kpis = {} if training_mode else _statistics_filtered_invoice_kpis(context)

    context.update(
        billing_config=billing_config,
        logo_data_uri=logo_data_uri or fallback_logo_data_uri,
        secondary_logo_data_uri=secondary_logo_data_uri,
        compact_mode=compact_mode,
        report_generated_label=context["print_generated_at"].strftime("%d.%m.%Y %H:%M"),
        report_filename=report_filename,
        billing_sum_billable=billing_kpis.get("sum_billable", Decimal("0.00")),
        billing_sum_open_invoices=billing_kpis.get("sum_open_invoices", Decimal("0.00")),
        billing_delta=billing_kpis.get("delta", Decimal("0.00")),
        billing_billable_rows=billing_ctx.get("billable_rows", []),
        billing_invoices=billing_ctx.get("invoices", []),
    )

    html = render_template("statistics/report_pdf.html", **context)
    pdf_bytes, pdf_error = generate_pdf_from_html(
        html,
        presentational_hints=True,
        optimize_size=("fonts", "images"),
    )
    if pdf_error:
        flash(pdf_error, "danger")
        return redirect(_statistics_url_with_args("load.statistics_view", request.args))

    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        download_name=context["report_filename"],
        as_attachment=False,
    )

# ============================================================
# ✅ Deutsche Spaltenüberschriften für Statistik-Export
# ============================================================

STATISTICS_EXPORT_HEADERS_DE = {
    "row_type": "Zeilentyp",
    "item_type": "Positionstyp",
    "item_desc": "Beschreibung",

    "load_id": "Load-ID",
    "load_number": "Load",
    "load_date": "Datum",
    "load_time": "Uhrzeit",

    "airfield": "Flugplatz",
    "aircraft": "Flugzeug",
    "height_m": "Absetzhöhe (m)",
    "fuel_required": "Tanken",

    "entry_id": "Entry-ID",
    "person_id": "Person-ID",
    "person_name": "Person",
    "status_code": "Status",
    "entry_height_m": "Sprunghöhe (m)",
    "gear_rental": "Schirmmiete",
    "invoice_status": "Rechnungsstatus",
    "payment_method": "Zahlart",
    "invoice_year": "Rechnungsjahr",
    "invoice_seq": "Rechnungsnummer",
    "invoice_number": "Rechnung (Anzeige)",
    "invoice_id": "Rechnungs-ID",
    "invoice_kind": "Rechnungsart",
    "assignment_status": "Zuordnungsstatus",
    "assignment_note": "Zuordnungshinweis",
    "mixed_note": "Gemischhinweis",
    "coverage_note": "Abdeckungshinweis",
    "entry_ids_csv": "Sprung-Entry-IDs",
    "course_codes_csv": "Kurscodes",

    "gross": "Brutto",
    "net": "Netto",
    "vat": "MwSt",
    "vat_rate": "MwSt-Satz",
}


@bp_load.route("/statistics/export.csv", endpoint="statistics_export_csv")
def statistics_export_csv():
    args = request.args
    statistics_context = (
        _build_statistics_context(args)
        if _training_statistics_filter_active(args) else None
    )
    training_mode = bool(statistics_context)
    loads = statistics_context["loads"] if statistics_context else _build_stats_query(args).all()

    columns = [
        "row_type", "item_type", "item_desc",
        "load_id", "load_number", "load_date", "load_time",
        "airfield", "aircraft", "height_m", "fuel_required",
        "entry_id", "person_id", "person_name", "status_code", "entry_height_m", "gear_rental",
        "invoice_status", "payment_method",
        "invoice_year", "invoice_seq", "invoice_number",
        "gross", "net", "vat", "vat_rate",
    ]
    if training_mode:
        columns.extend([
            "invoice_id", "invoice_kind", "assignment_status", "assignment_note",
            "mixed_note", "coverage_note", "entry_ids_csv", "course_codes_csv",
        ])

    from io import StringIO, BytesIO

    # ✅ 1) CSV in Text-Puffer schreiben
    text_buffer = StringIO()

    # ✅ Excel BOM (als Text!)
    text_buffer.write("\ufeff")

    writer = csv.DictWriter(
        text_buffer,
        fieldnames=columns,
        delimiter=";",
        lineterminator="\n",
        extrasaction="ignore",
    )

    # ✅ Deutsche Header
    writer.writerow({
        col: STATISTICS_EXPORT_HEADERS_DE.get(col, col)
        for col in columns
    })

    def _fmt_de_csv(value, decimals=2):
        try:
            d = Decimal(str(value or "0"))
        except Exception:
            d = Decimal("0.00")
        return f"{d:.{decimals}f}".replace(".", ",")

    sum_gross = Decimal("0.00")
    sum_net = Decimal("0.00")
    sum_vat = Decimal("0.00")

    # ✅ Datenzeilen
    for row in _iter_export_rows(loads, args, context=statistics_context):
        out = dict(row)

        try:
            gross_d = Decimal(str(out.get("gross") or "0"))
        except Exception:
            gross_d = Decimal("0.00")
        try:
            net_d = Decimal(str(out.get("net") or "0"))
        except Exception:
            net_d = Decimal("0.00")
        try:
            vat_d = Decimal(str(out.get("vat") or "0"))
        except Exception:
            vat_d = Decimal("0.00")

        if not training_mode:
            sum_gross += gross_d
            sum_net += net_d
            sum_vat += vat_d

        out["gross"] = _fmt_de_csv(gross_d)
        out["net"] = _fmt_de_csv(net_d)
        out["vat"] = _fmt_de_csv(vat_d)
        out["vat_rate"] = _fmt_de_csv(out.get("vat_rate") or "0")

        writer.writerow(out)

    if training_mode:
        writer.writerow({
            "row_type": "hint",
            "item_type": "Hinweis",
            "item_desc": "Keine gemeinsame Einnahmensumme im Ausbildungsmodus.",
        })
    else:
        writer.writerow({
            "row_type": "summe",
            "item_type": "Gesamtsumme",
            "item_desc": "Summenzeile Export",
            "gross": _fmt_de_csv(sum_gross),
            "net": _fmt_de_csv(sum_net),
            "vat": _fmt_de_csv(sum_vat),
        })

    # ✅ 2) Text → Bytes konvertieren
    output = BytesIO(text_buffer.getvalue().encode("utf-8"))
    output.seek(0)

    # ✅ 3) Senden
    return send_file(
        output,
        mimetype="text/csv; charset=utf-8",
        as_attachment=True,
        download_name=f"statistik_loads_completed_{now_local().strftime('%Y_%m_%d_%H_%M')}.csv",
    )


@bp_load.route("/statistics/export.xlsx", endpoint="statistics_export_xlsx")
def statistics_export_xlsx():
    args = request.args
    statistics_context = (
        _build_statistics_context(args)
        if _training_statistics_filter_active(args) else None
    )
    training_mode = bool(statistics_context)
    loads = statistics_context["loads"] if statistics_context else _build_stats_query(args).all()

    try:
        from openpyxl import Workbook
    except Exception:
        return redirect(_statistics_url_with_args("load.statistics_export_csv", request.args))

    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Statistik"

    columns = [
        "row_type", "item_type", "item_desc",
        "load_id", "load_number", "load_date", "load_time",
        "airfield", "aircraft", "height_m", "fuel_required",
        "person_id", "person_name", "status_code", "entry_height_m", "gear_rental",
        "invoice_status", "payment_method",
        "invoice_year", "invoice_seq", "invoice_number",
        "gross", "net", "vat", "vat_rate",
    ]
    if training_mode:
        columns.extend([
            "entry_id", "invoice_id", "invoice_kind", "assignment_status", "assignment_note",
            "mixed_note", "coverage_note", "entry_ids_csv", "course_codes_csv",
        ])

    # Spaltenbreiten (in Excel-Einheiten ≈ Zeichenanzahl)
    COL_WIDTHS = {
        "row_type":       12,
        "item_type":      14,
        "item_desc":      45,
        "load_id":         9,
        "load_number":     8,
        "load_date":      13,
        "load_time":       9,
        "airfield":       22,
        "aircraft":       20,
        "height_m":       16,
        "fuel_required":  10,
        "person_id":       9,
        "person_name":    28,
        "status_code":    20,
        "entry_height_m": 16,
        "gear_rental":    13,
        "invoice_status": 16,
        "payment_method": 28,
        "invoice_year":     14,
        "invoice_seq":      17,
        "invoice_number": 34,
        "gross":          13,
        "net":            13,
        "vat":            12,
        "vat_rate":       13,
    }

    # Spalten
    PRICE_COLS    = {"gross", "net", "vat"}
    VAT_RATE_COLS = {"vat_rate"}
    INT_COLS      = {"load_id", "load_number", "person_id", "entry_id", "invoice_id", "invoice_year", "invoice_seq"}
    # Höhenangaben: deutsche Tausendertrennung (z. B. "3.000 m") – nur Darstellung.
    HEIGHT_COLS   = {"height_m", "entry_height_m"}
    PERSON_NAME_COL_IDX = columns.index("person_name") + 1
    STATUS_CODE_COL_IDX = columns.index("status_code") + 1

    # Null-sichere Konvertierung
    def _to_int(v):
        try:
            return int(str(v)) if v not in ("", None) else None
        except Exception:
            return None

    def _to_float(v):
        try:
            return float(str(v)) if v not in ("", None) else None
        except Exception:
            return None

    def _fmt_de(v, suffix="", decimals=2):
        """Formatiert einen Zahlenwert als deutschen Dezimal-String.
        Beispiel: 1234.5 → '1.234,50 €'
        """
        try:
            f = float(str(v)) if v not in ("", None) else None
            if f is None:
                return ""
            # Python-Standard: '1,234.50'  →  deutsch: '1.234,50'
            s = f"{f:,.{decimals}f}"
            s = s.replace(",", "THOU").replace(".", ",").replace("THOU", ".")
            return f"{s} {suffix}".strip() if suffix else s
        except Exception:
            return str(v) if v not in ("", None) else ""

    # Header-Zeile
    header_row = [STATISTICS_EXPORT_HEADERS_DE.get(col, col) for col in columns]
    ws.append(header_row)
    header_fill = PatternFill("solid", fgColor="D9E1F2")
    for col_idx, cell in enumerate(ws[1], start=1):
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", wrap_text=False)

    # Datenzeilen
    for row in _iter_export_rows(loads, args, context=statistics_context):
        excel_row = []
        for c in columns:
            v = row.get(c, "")
            if c in PRICE_COLS:
                excel_row.append(_to_float(v))
            elif c in VAT_RATE_COLS:
                excel_row.append(_to_float(v))
            elif c in INT_COLS:
                excel_row.append(_to_int(v))
            elif c in HEIGHT_COLS:
                # Höhenwerte mit deutscher Tausendertrennung, z. B. 3000 -> "3.000 m"
                excel_row.append(_fmt_de(v, suffix="m", decimals=0))
            else:
                excel_row.append(v if v is not None else "")
        ws.append(excel_row)

        if row.get("row_type") == "entry":
            status_bg = row.get("status_bg")
            status_border = row.get("status_border")
            current_row = ws.max_row

            if status_bg:
                ws.cell(row=current_row, column=PERSON_NAME_COL_IDX).fill = PatternFill(
                    "solid",
                    fgColor=str(status_bg).replace("#", "").upper(),
                )
                ws.cell(row=current_row, column=STATUS_CODE_COL_IDX).fill = PatternFill(
                    "solid",
                    fgColor=str(status_bg).replace("#", "").upper(),
                )

            if status_border:
                left_border = Border(
                    left=Side(style="thick", color=str(status_border).replace("#", "").upper())
                )
                ws.cell(row=current_row, column=PERSON_NAME_COL_IDX).border = left_border
                ws.cell(row=current_row, column=STATUS_CODE_COL_IDX).border = left_border

    data_start_row = 2
    data_end_row = ws.max_row

    if data_end_row >= data_start_row:
        total_row_idx = data_end_row + 1
        if training_mode:
            ws.cell(row=total_row_idx, column=1, value="hint")
            ws.cell(row=total_row_idx, column=2, value="Hinweis")
            ws.cell(row=total_row_idx, column=3, value="Keine gemeinsame Einnahmensumme im Ausbildungsmodus.")
        else:
            ws.cell(row=total_row_idx, column=1, value="summe")
            ws.cell(row=total_row_idx, column=2, value="Gesamtsumme")

            gross_col_idx = columns.index("gross") + 1
            net_col_idx = columns.index("net") + 1
            vat_col_idx = columns.index("vat") + 1

            gross_col_letter = get_column_letter(gross_col_idx)
            net_col_letter = get_column_letter(net_col_idx)
            vat_col_letter = get_column_letter(vat_col_idx)

            ws.cell(row=total_row_idx, column=gross_col_idx, value=f"=SUM({gross_col_letter}{data_start_row}:{gross_col_letter}{data_end_row})")
            ws.cell(row=total_row_idx, column=net_col_idx, value=f"=SUM({net_col_letter}{data_start_row}:{net_col_letter}{data_end_row})")
            ws.cell(row=total_row_idx, column=vat_col_idx, value=f"=SUM({vat_col_letter}{data_start_row}:{vat_col_letter}{data_end_row})")

        total_fill = PatternFill("solid", fgColor="E2F0D9")
        for cell in ws[total_row_idx]:
            cell.font = Font(bold=True)
            cell.fill = total_fill

    # Spaltenbreiten setzen
    for col_idx, col_key in enumerate(columns, start=1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = COL_WIDTHS.get(col_key, 14)

    # Ausrichtung: Preis-/Zahlenspalten rechtsbündig
    PRICE_AND_VAT = PRICE_COLS | VAT_RATE_COLS
    for row_cells in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for col_idx, cell in enumerate(row_cells, start=1):
            col_key = columns[col_idx - 1]
            if col_key in PRICE_AND_VAT:
                cell.alignment = Alignment(horizontal="right")
                if col_key in PRICE_COLS:
                    cell.number_format = '#,##0.00 [$€-407]'
                elif col_key in VAT_RATE_COLS:
                    cell.number_format = '0.00" %"'
            elif col_key in INT_COLS:
                cell.alignment = Alignment(horizontal="right")

    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return send_file(
        bio,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"statistik_loads_completed_{now_local().strftime('%Y_%m_%d_%H_%M')}.xlsx",
    )

# ============================================================
# BLOCK 11a — STATISTIK: LOAD-DETAIL (Drill-Down, read-only)
# - nur durchgeführte Loads
# - Preise werden aus BillingService berechnet (nicht aus Rechnungen)
# ============================================================

@bp_load.route("/statistics/load/<int:load_id>", endpoint="statistics_load_detail")
def statistics_load_detail(load_id: int):
    load = (
        Load.query
        .options(
            db.joinedload(Load.entries).joinedload(LoadEntry.person),
            db.joinedload(Load.airfield),
            db.joinedload(Load.aircraft),
        )
        .filter(
            Load.id == load_id,
            Load.status == "completed"
        )
        .first_or_404()
    )

    rows = []
    for e in (load.entries or []):
        gross = net = vat = vat_rate = Decimal("0.00")
        try:
            gross = _money(BillingService.calculate_price_for_entry(e))
            vat_rate = _money(BillingService.get_entry_vat_rate(e))
            net, vat = BillingService.split_gross_into_net_and_vat(gross=gross, vat_rate=vat_rate)
        except Exception:
            pass

        rows.append({
            "entry": e,
            "person": getattr(getattr(e, "person", None), "full_name", ""),
            "status": getattr(e, "status_code", ""),
            "height_m": getattr(e, "height_m", None),
            "gear_rental": bool(getattr(e, "gear_rental", False)),
            "gross_est": gross,
            "net_est": _money(net),
            "vat_est": _money(vat),
            "vat_rate": vat_rate,
        })

    return render_template(
        "statistics/load_detail.html",
        load=load,
        rows=rows,
    )

# EOF