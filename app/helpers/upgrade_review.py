"""Read-only checks for customer databases and upgrade reporting."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import os
import sqlite3
import stat

from app.helpers.database_paths import (
    DATABASE_FILENAME,
    active_database_path,
    development_database_path,
)
from app.helpers.status_code import OFFICIAL_STATUS_CODES, normalize_status_code


class DatabaseChoiceRequired(RuntimeError):
    def __init__(self, candidates: list[Path]):
        self.candidates = candidates
        super().__init__(
            "Bestehende Datenbanken gefunden. Bitte eine Datenbank ausdrücklich auswählen:\n"
            + "\n".join(str(path) for path in candidates)
        )


def database_candidates(project_root: str, runtime_home: str, data_dir: str,
                        explicit_path: str | None) -> list[Path]:
    roots = [Path(project_root), Path(runtime_home), Path(data_dir).parent]
    programdata = os.environ.get("PROGRAMDATA")
    if programdata:
        roots.append(Path(programdata) / "ManifestFallschirm")
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        directory = os.environ.get(variable)
        if directory:
            roots.append(Path(directory) / "MANIFeST OU")

    paths = [active_database_path(data_dir)]
    for root in roots:
        paths.extend((
            root / DATABASE_FILENAME,
            root / "data" / DATABASE_FILENAME,
            active_database_path(root / "data"),
        ))
    if explicit_path and explicit_path != ":memory:":
        paths.append(Path(explicit_path))

    found = []
    seen = set()
    for path in paths:
        resolved = path.resolve()
        key = os.path.normcase(str(resolved))
        if key in seen:
            continue
        try:
            mode = resolved.stat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            continue
        if stat.S_ISREG(mode):
            found.append(resolved)
            seen.add(key)
    return found


def select_database_path(project_root: str, runtime_home: str, data_dir: str,
                         explicit_path: str | None, selected_path: str | None = None,
                         *, project_development: bool = False,
                         ignore_legacy_candidates: bool = False) -> str:
    if project_development:
        development_path = development_database_path(project_root)
        if development_path.is_file():
            return str(development_path)
        legacy_development_path = Path(project_root) / "data" / DATABASE_FILENAME
        if legacy_development_path.is_file():
            return str(legacy_development_path.resolve())
        return str(development_path)
    # In-memory callers (including isolated build/regression checks) explicitly
    # opt out of persistent databases. Return before probing any machine-wide
    # candidates so installed databases cannot influence this startup.
    if explicit_path == ":memory:":
        return explicit_path
    candidates = database_candidates(project_root, runtime_home, data_dir, explicit_path)
    if selected_path:
        selected = Path(selected_path).resolve()
        if selected not in candidates:
            raise RuntimeError(f"Ausgewählte Datenbank ist nicht mehr verfügbar: {selected}")
        return str(selected)
    if ignore_legacy_candidates:
        candidates = [candidate for candidate in candidates if candidate == Path(explicit_path).resolve()] \
            if explicit_path and explicit_path != ":memory:" else []
    if explicit_path and explicit_path != ":memory:":
        selected = Path(explicit_path).resolve()
        if selected.exists():
            if len(candidates) > 1:
                raise DatabaseChoiceRequired(candidates)
            return str(selected)

        alternatives = [candidate for candidate in candidates if candidate != selected]
        if alternatives:
            raise DatabaseChoiceRequired(alternatives)
        return str(selected)
    # Die neue Standarddatenbank hat Vorrang, sobald sie übernommen wurde.
    standard_path = active_database_path(data_dir).resolve()
    if standard_path.is_file():
        return str(standard_path)
    # Bis zur gesonderten Dateiübernahme darf die bisherige Standarddatei nicht
    # durch eine leere Datenbank am neuen Pfad ersetzt werden.
    legacy_standard_path = (Path(data_dir) / DATABASE_FILENAME).resolve()
    if legacy_standard_path.is_file():
        return str(legacy_standard_path)
    if len(candidates) > 1:
        raise DatabaseChoiceRequired(candidates)
    if candidates:
        return str(candidates[0])
    return str(active_database_path(data_dir))


def review_database(connection: sqlite3.Connection) -> tuple[str, list[str], list[str], list[str]]:
    """Report observable gaps without changing or interpreting customer data."""
    tables = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    required = {
        "status_definitions", "billing_price", "billing_price_period",
        "billing_orga_rule", "pricing_special_status",
        "pricing_special_status_price", "load_entry", "billing_config",
    }
    missing = sorted(required - tables)
    if missing:
        return (
            "Manuelle Prüfung erforderlich",
            ["Prüfung unvollständig; Tabellen fehlen: " + ", ".join(missing)],
            [], [],
        )
    required_columns = {
        "status_definitions": {"id", "code", "vat_rate", "is_active"},
        "billing_price": {"period_id", "status_code", "height_m", "price_eur"},
        "billing_price_period": {"id"},
        "billing_orga_rule": {"period_id", "status_code"},
        "pricing_special_status": {"id", "name", "is_active"},
        "pricing_special_status_price": {"special_status_id", "period_id", "height_m", "price_eur"},
        "load_entry": {"status_code", "pricing_special_status_id", "status_definition_id"},
    }
    missing_columns = []
    for table, names in required_columns.items():
        existing = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        missing_columns.extend(f"{table}.{name}" for name in sorted(names - existing))
    if missing_columns:
        return (
            "Manuelle Prüfung erforderlich",
            ["Prüfung unvollständig; Spalten fehlen: " + ", ".join(missing_columns)],
            [], [],
        )

    warnings = []
    statuses = connection.execute(
        "SELECT id, name, is_active FROM pricing_special_status ORDER BY id"
    ).fetchall()
    special_prices = connection.execute(
        "SELECT s.name, p.period_id, p.height_m, p.price_eur "
        "FROM pricing_special_status_price p JOIN pricing_special_status s "
        "ON s.id = p.special_status_id ORDER BY s.name, p.period_id, p.height_m"
    ).fetchall()
    status_text = [f"{name} (ID {sid}, {'aktiv' if active else 'inaktiv'})"
                   for sid, name, active in statuses]
    price_text = [f"{name}: Periode {period}, {height} m, {price} EUR"
                  for name, period, height, price in special_prices]

    periods = [row[0] for row in connection.execute("SELECT id FROM billing_price_period")]
    priced_statuses = {(row[0], row[1]) for row in connection.execute(
        "SELECT DISTINCT special_status_id, period_id FROM pricing_special_status_price"
    )}
    if not periods:
        warnings.append("Keine Preisperiode vorhanden")
    for sid, name, active in statuses:
        if not any(status_id == sid for status_id, _ in priced_statuses):
            warnings.append(f"Sonderstatus ohne Preis: {name}")
        elif active:
            for period in periods:
                if (sid, period) not in priced_statuses:
                    warnings.append(f"Sonderstatus ohne Preis: {name} (Periode {period})")

    zero_prices = connection.execute(
        "SELECT period_id, status_code, height_m FROM billing_price WHERE price_eur = 0"
    ).fetchall()
    for period, code, height in zero_prices:
        warnings.append(f"Preis 0 EUR: Periode {period}, {code}, {height} m")
    for name, period, height, price in special_prices:
        if price == 0:
            warnings.append(f"Sonderpreis 0 EUR: Periode {period}, {name}, {height} m")

    definitions = connection.execute(
        "SELECT code, vat_rate FROM status_definitions WHERE is_active = 1"
    ).fetchall()
    vat_codes = {normalize_status_code(code) for code, vat in definitions if vat is not None}
    known_codes = {normalize_status_code(code) for code in OFFICIAL_STATUS_CODES}
    price_rows = connection.execute(
        "SELECT DISTINCT period_id, status_code FROM billing_price"
    ).fetchall()
    if not price_rows:
        warnings.append("Keine Preisdefinitionen vorhanden")
    rule_rows = connection.execute(
        "SELECT period_id, status_code FROM billing_orga_rule"
    ).fetchall()
    rule_codes = set(rule_rows)
    for period, code in price_rows:
        canonical = normalize_status_code(code)
        if canonical != code:
            warnings.append(f"Preis-Statuscode weicht vom kanonischen Code ab: {code} → {canonical}")
        if canonical not in known_codes:
            warnings.append(f"Unbekannter Statuscode: {code} (Periode {period})")
        if canonical not in vat_codes:
            warnings.append(f"MwSt.-Definition fehlt: {code} (Periode {period})")
        if (period, canonical) not in rule_codes:
            warnings.append(f"Orga-Regel fehlt: {code} (Periode {period})")
    entry_codes = connection.execute(
        "SELECT DISTINCT e.status_code, e.pricing_special_status_id, d.vat_rate "
        "FROM load_entry e LEFT JOIN status_definitions d ON d.id = e.status_definition_id "
        "WHERE e.status_code IS NOT NULL"
    ).fetchall()
    for code, special_id, direct_vat in entry_codes:
        canonical = normalize_status_code(code)
        if special_id is None and canonical not in known_codes:
            warnings.append(f"Unbekannter Statuscode in Load-Einträgen: {code}")
        if direct_vat is None and canonical not in vat_codes:
            warnings.append(f"MwSt.-Definition für Load-Status fehlt: {code}")
    if not connection.execute("SELECT 1 FROM billing_config LIMIT 1").fetchone():
        warnings.append("Abrechnungskonfiguration fehlt")

    warnings.append(
        "Kundenindividuelle Preise, Status und Regeln sind nicht vollständig automatisch überprüfbar"
    )
    return "Upgradefähig mit Warnung", warnings, status_text, price_text


def review_candidate(path: Path) -> tuple[str, list[str]]:
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            classification, warnings, _, _ = review_database(connection)
            if classification != "Manuelle Prüfung erforderlich":
                warnings.append("Vorprüfung: Migrationskette und vollständiges Schema noch nicht geprüft")
            return classification, warnings
    except sqlite3.Error as exc:
        return "Manuelle Prüfung erforderlich", [f"Datenbankprüfung fehlgeschlagen: {exc}"]
