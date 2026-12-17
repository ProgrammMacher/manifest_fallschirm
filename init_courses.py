# C:\manifest_fallschirm\init_courses.py
"""
Separate, kontrollierte Initialisierung der Ausbildungskurse (Phase 1).

NICHT automatisch beim App-Start. Nur für eine vorbereitete Datenbankkopie /
nach bestätigter Datensicherung und ausdrücklicher Freigabe gedacht.

Beispiel (auf einer KOPIE):
    set MANIFEST_DB_PATH=C:\\pfad\\zur\\kopie\\manifest.db
    python init_courses.py --period-id 7              # Dry-Run (keine Schreibzugriffe)
    python init_courses.py --period-id 7 --confirm    # schreibt course/course_price

Ohne --confirm wird ausschließlich ein Dry-Run ausgeführt.
Die Zielperiode MUSS ausdrücklich angegeben werden (keine willkürliche Auswahl).
"""
from __future__ import annotations

import argparse
import os
import sys


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Initialisiert Ausbildungskurse in einer Ziel-Preisperiode."
    )
    parser.add_argument("--period-id", type=int, required=True,
                        help="ID der Ziel-Preisperiode (Pflicht).")
    parser.add_argument("--period-name", type=str, default=None,
                        help="Alternativ: eindeutiger Name der Ziel-Preisperiode.")
    parser.add_argument("--confirm", action="store_true",
                        help="Ohne dieses Flag wird nur ein Dry-Run ausgeführt.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Erzwingt Dry-Run (keine Schreibzugriffe).")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    db_path = os.environ.get("MANIFEST_DB_PATH", "").strip()
    if not db_path:
        print(
            "ABBRUCH: MANIFEST_DB_PATH ist nicht gesetzt. Bitte auf eine "
            "Datenbankkopie zeigen.",
            file=sys.stderr,
        )
        return 2

    dry_run = args.dry_run or not args.confirm
    print(f"Zieldatenbank: {db_path}")
    print(f"Zielperiode:   id={args.period_id} name={args.period_name!r}")
    print(f"Modus:         {'DRY-RUN (keine Schreibzugriffe)' if dry_run else 'SCHREIBEN'}")

    from app import create_app

    app = create_app()

    from app.services.course_initialization import (
        CourseInitializationError,
        initialize_courses,
    )

    try:
        with app.app_context():
            result = initialize_courses(
                period_id=args.period_id,
                period_name=args.period_name,
                dry_run=dry_run,
            )
    except CourseInitializationError as exc:
        print(f"ABBRUCH: {exc}", file=sys.stderr)
        return 3

    print(result.format())
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
