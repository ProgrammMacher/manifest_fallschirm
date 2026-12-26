# C:\manifest_fallschirm\app\routes\aircraft.py

from flask import Blueprint, render_template, request, redirect, url_for, flash
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from math import isfinite

from app import db, now_local
from app.constants import get_valid_heights, get_valid_heights_desc
from app.models.aircraft import Aircraft
from app.models.aircraft_offered_height import AircraftOfferedHeight
from app.models.load import Load
from app.routes.admin_auth import require_admin
from app.security.admin import is_hard_delete_allowed

bp_aircraft = Blueprint("aircraft", __name__, url_prefix="/aircraft")


def _submitted_offered_heights() -> list[int]:
    """Liest die im Formular ausgewählten angebotenen Höhen (validiert, dedupliziert)."""
    valid = set(get_valid_heights())
    result: list[int] = []
    for raw in request.form.getlist("offered_height"):
        try:
            height = int(raw)
        except (TypeError, ValueError):
            continue
        if height in valid and height not in result:
            result.append(height)
    return result


def _aircraft_form(aircraft=None, *, submitted_offered=None, **extra):
    """
    Rendert das Aircraft-Formular mit zentraler Höhenquelle und
    (ggf. neu ausgewählten) angebotenen Höhen.
    """
    if submitted_offered is not None:
        offered = submitted_offered
    elif aircraft is not None:
        offered = list(aircraft.offered_heights_list)
    else:
        offered = []
    context = {
        "aircraft": aircraft,
        "heights": get_valid_heights_desc(),
        "offered_heights": offered,
    }
    context.update(extra)
    return render_template("aircraft_form.html", **context)


def _apply_offered_heights(aircraft: Aircraft) -> None:
    """
    Gleicht die angebotenen Höhen des Aircraft mit der Formularauswahl ab.

    WICHTIG: In-place-Abgleich (add/remove) statt komplettem Neuaufbau der
    Beziehung. Ein pauschales `aircraft.offered_heights = [neue Objekte]`
    führt bei SQLAlchemy zu INSERT-vor-DELETE und damit zu einer
    UNIQUE-Verletzung auf (aircraft_id, height_m) bei unveränderten Höhen.
    """
    target = set(_submitted_offered_heights())
    existing = {
        int(row.height_m): row
        for row in (aircraft.offered_heights or [])
        if getattr(row, "height_m", None) is not None
    }

    # Entfernen: konfigurierte Höhe ist nicht mehr ausgewählt
    for height, row in list(existing.items()):
        if height not in target:
            aircraft.offered_heights.remove(row)

    # Hinzufügen: neu ausgewählte Höhe, die noch nicht existiert
    for height in sorted(target):
        if height not in existing:
            aircraft.offered_heights.append(AircraftOfferedHeight(height_m=height))


def _registration_in_use(registration: str, *, exclude_id=None) -> bool:
    """True, wenn ein ANDERES Aircraft (nicht exclude_id) diese Kennung nutzt."""
    query = Aircraft.query.filter(Aircraft.registration == registration)
    if exclude_id is not None:
        query = query.filter(Aircraft.id != exclude_id)
    return query.first() is not None


def _aircraft_payload_from_form(current=None):
    if "max_payload_kg" not in request.form:
        return current
    raw = request.form["max_payload_kg"].strip()
    if not raw:
        return None
    try:
        value = float(raw.replace(",", "."))
    except ValueError:
        raise ValueError("Die zulässige Nutzlast muss eine positive Zahl sein.")
    if not isfinite(value) or value <= 0:
        raise ValueError("Die zulässige Nutzlast muss eine positive Zahl sein.")
    return value


# ---------------------------------------------------------
# Liste aktiver und inaktiver Flugzeuge
# ---------------------------------------------------------
@bp_aircraft.route("/")
def list_aircraft():
    """Zeigt aktive und inaktive Flugzeuge."""

    aircraft_active = (
        Aircraft.query
        .filter(Aircraft.deleted_at.is_(None), Aircraft.active.is_(True))
        .order_by(Aircraft.registration.asc())
        .all()
    )

    aircraft_inactive = (
        Aircraft.query
        .filter(Aircraft.deleted_at.is_(None), Aircraft.active.is_(False))
        .order_by(Aircraft.registration.asc())
        .all()
    )

    return render_template(
        "aircraft_list.html",
        aircraft_active=aircraft_active,
        aircraft_inactive=aircraft_inactive,
        now=now_local().replace(tzinfo=None)
    )


# ---------------------------------------------------------
# Archivierte Flugzeuge (NUR VOLL-ADMIN)
# ---------------------------------------------------------
@bp_aircraft.route("/archiv")
@require_admin
def aircraft_archive():
    """Zeigt ausschließlich archivierte Flugzeuge."""
    aircraft_archived = (
        Aircraft.query
        .filter(Aircraft.deleted_at.is_not(None))
        .order_by(Aircraft.registration.asc())
        .all()
    )

    return render_template(
        "aircraft_archive.html",
        aircraft_archived=aircraft_archived,
        now=now_local().replace(tzinfo=None)
    )


# ---------------------------------------------------------
# Neues Flugzeug anlegen
# ---------------------------------------------------------
@bp_aircraft.route("/new", methods=["GET", "POST"])
@require_admin
def new_aircraft():
    """Erstellt ein neues Flugzeug."""

    if request.method == "POST":
        type_ = (request.form.get("type") or "").strip()
        registration = (request.form.get("registration") or "").strip()
        seats_raw = request.form.get("seats") or "0"
        default_height_raw = request.form.get("default_height") or "3000"

        active = "active" in request.form

        try:
            seats_int = int(seats_raw)
        except ValueError:
            seats_int = 0
        seats = max(1, min(130, seats_int))

        try:
            default_height = int(default_height_raw)
        except ValueError:
            default_height = 3000

        if default_height not in get_valid_heights():
            flash("Ungültige Standardhöhe.", "danger")
            return _aircraft_form(submitted_offered=_submitted_offered_heights())

        if not type_ or not registration:
            flash("Typ und Kennung sind Pflichtfelder.", "danger")
            return _aircraft_form(submitted_offered=_submitted_offered_heights())

        if _registration_in_use(registration):
            flash("Ein Flugzeug mit dieser Kennung existiert bereits.", "danger")
            return _aircraft_form(submitted_offered=_submitted_offered_heights())

        try:
            max_payload_kg = _aircraft_payload_from_form()
        except ValueError as e:
            flash(str(e), "danger")
            return _aircraft_form(submitted_offered=_submitted_offered_heights())

        aircraft = Aircraft(
            type=type_,
            registration=registration,
            seats=seats,
            active=active,
            default_height=default_height,
            max_payload_kg=max_payload_kg,
        )
        _apply_offered_heights(aircraft)

        db.session.add(aircraft)

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Ein Flugzeug mit dieser Kennung existiert bereits.", "danger")
            return _aircraft_form(submitted_offered=_submitted_offered_heights())
        except Exception as e:
            db.session.rollback()
            flash(f"Fehler beim Speichern: {e}", "danger")
            return _aircraft_form(submitted_offered=_submitted_offered_heights())

        flash("Flugzeug erfolgreich angelegt.", "success")
        return redirect(url_for("aircraft.list_aircraft"))

    return _aircraft_form()


# ---------------------------------------------------------
# Flugzeug bearbeiten
# ---------------------------------------------------------
@bp_aircraft.route("/<int:aircraft_id>/edit", methods=["GET", "POST"])
@require_admin
def edit_aircraft(aircraft_id):
    """Bearbeitet ein bestehendes Flugzeug."""

    aircraft = Aircraft.query.get_or_404(aircraft_id)

    if request.method == "POST":
        type_ = (request.form.get("type") or "").strip()
        registration = (request.form.get("registration") or "").strip()
        seats_raw = request.form.get("seats") or "0"
        default_height_raw = request.form.get("default_height") or "3000"

        active = "active" in request.form

        try:
            seats_int = int(seats_raw)
        except ValueError:
            seats_int = 0
        seats = max(1, min(130, seats_int))

        try:
            default_height = int(default_height_raw)
        except ValueError:
            default_height = 3000

        if default_height not in get_valid_heights():
            flash("Ungültige Standardhöhe.", "danger")
            return _aircraft_form(aircraft, submitted_offered=_submitted_offered_heights())

        if not type_ or not registration:
            flash("Typ und Kennung sind Pflichtfelder.", "danger")
            return _aircraft_form(aircraft, submitted_offered=_submitted_offered_heights())

        if _registration_in_use(registration, exclude_id=aircraft.id):
            flash("Ein Flugzeug mit dieser Kennung existiert bereits.", "danger")
            return _aircraft_form(aircraft, submitted_offered=_submitted_offered_heights())

        try:
            max_payload_kg = _aircraft_payload_from_form(aircraft.max_payload_kg)
        except ValueError as e:
            flash(str(e), "danger")
            return _aircraft_form(aircraft, submitted_offered=_submitted_offered_heights())

        aircraft.type = type_
        aircraft.registration = registration
        aircraft.seats = seats
        aircraft.active = active
        aircraft.default_height = default_height
        aircraft.max_payload_kg = max_payload_kg
        _apply_offered_heights(aircraft)

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Ein Flugzeug mit dieser Kennung existiert bereits.", "danger")
            return _aircraft_form(aircraft, submitted_offered=_submitted_offered_heights())
        except Exception as e:
            db.session.rollback()
            flash(f"Fehler beim Speichern: {e}", "danger")
            return _aircraft_form(aircraft, submitted_offered=_submitted_offered_heights())

        flash("Flugzeug gespeichert.", "success")
        if aircraft.is_archived:
            return redirect(url_for("aircraft.aircraft_archive"))
        return redirect(url_for("aircraft.edit_aircraft", aircraft_id=aircraft.id))

    return _aircraft_form(aircraft)
# ---------------------------------------------------------
# Flugzeug archivieren (Softdelete)
# ---------------------------------------------------------
@bp_aircraft.route("/<int:aircraft_id>/archive", methods=["POST"])
@require_admin
def archive_aircraft(aircraft_id):
    aircraft = Aircraft.query.get_or_404(aircraft_id)

    if aircraft.is_archived:
        flash("Flugzeug ist bereits archiviert.", "info")
        return redirect(url_for("aircraft.list_aircraft"))

    if aircraft.active:
        flash(
            "Archivierung nicht möglich: Um dieses Flugzeug zu archivieren, muss es zuerst inaktiv gesetzt und gespeichert werden.",
            "danger",
        )
        return redirect(url_for("aircraft.list_aircraft"))

    aircraft.archive(reason="archived_via_ui")
    db.session.commit()

    flash(f"Flugzeug '{aircraft.registration}' wurde archiviert.", "warning")
    return redirect(url_for("aircraft.list_aircraft"))


# ---------------------------------------------------------
# Flugzeug wiederherstellen
# ---------------------------------------------------------
@bp_aircraft.route("/<int:aircraft_id>/restore", methods=["POST"])
@require_admin
def restore_aircraft(aircraft_id):
    aircraft = Aircraft.query.get_or_404(aircraft_id)

    if aircraft.is_active:
        flash("Flugzeug ist bereits aktiv.", "info")
        return redirect(url_for("aircraft.aircraft_archive"))

    if aircraft.is_archived and aircraft.active:
        flash(
            "Reaktivierung nicht möglich: Das archivierte Flugzeug ist noch als aktiv markiert. Setzen Sie es zuerst inaktiv und speichern Sie die Änderung.",
            "danger",
        )
        return redirect(url_for("aircraft.aircraft_archive"))

    aircraft.restore()
    db.session.commit()

    flash(f"Flugzeug '{aircraft.registration}' wurde wiederhergestellt.", "success")
    return redirect(url_for("aircraft.aircraft_archive"))


# ---------------------------------------------------------
# Flugzeug ersetzen – Auswahlseite
# ---------------------------------------------------------
@bp_aircraft.route("/<int:aircraft_id>/replace", methods=["GET"])
@require_admin
def replace_aircraft(aircraft_id):
    aircraft = Aircraft.query.get_or_404(aircraft_id)

    loads = (
        Load.query
        .filter_by(aircraft_id=aircraft_id)
        .order_by(Load.created_at.desc())
        .all()
    )

    other_aircraft = (
        Aircraft.query
        .filter(
            Aircraft.id != aircraft_id,
            Aircraft.deleted_at.is_(None),
        )
        .order_by(Aircraft.registration.asc())
        .all()
    )

    return render_template(
        "aircraft_replace.html",
        aircraft=aircraft,
        loads=loads,
        other_aircraft=other_aircraft,
    )


# ---------------------------------------------------------
# Flugzeug ersetzen – Aktion
# ---------------------------------------------------------
@bp_aircraft.route("/<int:aircraft_id>/replace_execute", methods=["POST"])
@require_admin
def replace_aircraft_execute(aircraft_id):
    aircraft = Aircraft.query.get_or_404(aircraft_id)

    new_aircraft_id_raw = request.form.get("new_aircraft_id")
    if not new_aircraft_id_raw:
        flash("Bitte ein Ersatzflugzeug auswählen.", "danger")
        return redirect(url_for("aircraft.replace_aircraft", aircraft_id=aircraft_id))

    try:
        new_aircraft_id = int(new_aircraft_id_raw)
    except ValueError:
        flash("Ungültige Auswahl für Ersatzflugzeug.", "danger")
        return redirect(url_for("aircraft.replace_aircraft", aircraft_id=aircraft_id))

    new_aircraft = Aircraft.query.get_or_404(new_aircraft_id)

    loads = Load.query.filter_by(aircraft_id=aircraft_id).all()
    for load in loads:
        load.aircraft_id = new_aircraft.id

    db.session.commit()

    flash(
        f"Flugzeug '{aircraft.registration}' wurde in allen Loads durch "
        f"'{new_aircraft.registration}' ersetzt.",
        "success",
    )
    return redirect(url_for("aircraft.list_aircraft"))


# ---------------------------------------------------------
# Flugzeug HARDDELETE (nur Admin + wenn nie verwendet)
# ---------------------------------------------------------
@bp_aircraft.route("/<int:aircraft_id>/hard_delete", methods=["POST"])
@require_admin
def hard_delete_aircraft(aircraft_id):
    aircraft = Aircraft.query.get_or_404(aircraft_id)

    if not is_hard_delete_allowed(aircraft):
        flash(
            "Endgültiges Löschen ist derzeit nicht erlaubt. "
            "Die bestehenden Löschbedingungen sind nicht erfüllt.",
            "danger",
        )
        return redirect(url_for("aircraft.aircraft_archive"))

    db.session.delete(aircraft)
    db.session.commit()

    flash(f"Flugzeug '{aircraft.registration}' wurde endgültig gelöscht.", "success")
    return redirect(url_for("aircraft.aircraft_archive"))
