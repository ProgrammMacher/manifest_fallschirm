# C:\manifest_fallschirm\app\models\aircraft_offered_height.py
"""
Zuordnung Aircraft <-> angebotene Absprunghöhe.

WICHTIG (fachlich):
- Diese Tabelle ist ausschließlich ein UI-Filter für NEUE Dropdown-Auswahlen
  im Load-Editor.
- Sie definiert KEINE fachlich erlaubten Höhen (das macht app.constants) und
  verändert niemals bestehende Loads/Rechnungen/Statistiken.
- Hat ein Aircraft keine Einträge, werden alle gültigen Höhen angeboten.
"""
from __future__ import annotations

from app import db


class AircraftOfferedHeight(db.Model):
    __tablename__ = "aircraft_offered_height"

    id = db.Column(db.Integer, primary_key=True)

    aircraft_id = db.Column(
        db.Integer,
        db.ForeignKey("aircraft.id"),
        nullable=False,
        index=True,
    )

    # Höhe in Metern (Fachwert, keine FK auf Stammdaten – Höhen sind zentrale
    # Stammdaten in app.constants und werden hier nur referenziert).
    height_m = db.Column(db.Integer, nullable=False)

    aircraft = db.relationship("Aircraft", back_populates="offered_heights")

    __table_args__ = (
        db.UniqueConstraint(
            "aircraft_id",
            "height_m",
            name="uq_aircraft_offered_height",
        ),
    )

    def __repr__(self) -> str:
        return f"<AircraftOfferedHeight aircraft={self.aircraft_id} {self.height_m}m>"

# EOF
