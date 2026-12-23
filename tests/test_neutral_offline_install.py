from __future__ import annotations

import re
import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _create_isolated_app(runtime_home: Path, monkeypatch, *, auto_upgrade: str = "0"):
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "data" / "database" / "manifest.db"))
    monkeypatch.setenv(
        "MANIFEST_SECRETS_PATH",
        str(runtime_home / "secrets" / "auth_config.json"),
    )
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", auto_upgrade)
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app

    app = create_app()
    app.config.update(TESTING=True)
    return app


def _parse_ps_array(script: str, array_name: str) -> list[str]:
    match = re.search(rf"\${array_name}\s*=\s*@\((.*?)\)", script, re.DOTALL)
    assert match is not None, f"${array_name} array not found"
    return re.findall(r"'([^']+)'", match.group(1))


@pytest.fixture()
def fresh_install_app(tmp_path, monkeypatch):
    app = _create_isolated_app(
        tmp_path / "fresh-install" / "ProgramData" / "ManifestFallschirm",
        monkeypatch,
        auto_upgrade="0",
    )
    yield app

    from app import db

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def test_fresh_install_has_only_neutral_master_data(fresh_install_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import (
        BillingOrgaConfig,
        BillingConfig,
        BillingOrgaRule,
        BillingPrice,
        BillingPricePeriod,
    )
    from app.models.email_send_log import EmailSendLog
    from app.models.email_config import EmailConfig
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.mobile_person_intake_draft import MobilePersonIntakeDraft
    from app.models.sepa_config import SepaConfig
    from app.models.sepa_export import SepaExport, SepaExportInvoice
    from app.models.status_definition import StatusDefinition

    app = fresh_install_app
    with app.app_context():
        assert app.config["PENDING_DATABASE_MIGRATION_NOTICE"] is None
        assert Flugplatz.query.count() == 6
        assert Aircraft.query.count() == 9
        assert BillingPricePeriod.query.count() == 1
        assert BillingPrice.query.count() == 123
        assert StatusDefinition.query.filter_by(is_active=True).count() == 24
        assert BillingOrgaConfig.query.count() == 1
        assert BillingOrgaRule.query.count() == 20
        assert {row.id for row in StatusDefinition.query.all()} == set(range(1, 25))
        assert {row.id for row in BillingPrice.query.all()} == set(range(1, 124))
        assert {row.id for row in BillingOrgaRule.query.all()} == set(range(1, 21))
        revisions = {
            row[0]
            for row in db.session.execute(text("SELECT version_num FROM alembic_version"))
        }
        assert revisions

        assert Person.query.count() == 0
        assert Load.query.count() == 0
        assert LoadEntry.query.count() == 0
        assert Invoice.query.count() == 0
        assert InvoiceItem.query.count() == 0
        assert BillingConfig.query.count() == 0
        assert EmailConfig.query.count() == 0
        assert SepaConfig.query.count() == 0
        assert SepaExport.query.count() == 0
        assert SepaExportInvoice.query.count() == 0
        assert EmailSendLog.query.count() == 0
        assert MobilePersonIntakeDraft.query.count() == 0

        assert all(
            row.code not in {"TD-Vereins-Schirm", "Td-Vereins-Schirm",
                             "AFF-LEHRER", "SCHUELER-AFF-1", "SCHUELER-AFF-2"}
            for row in StatusDefinition.query.all()
        )
        assert all(
            row.status_code not in {"TD-Vereins-Schirm", "Td-Vereins-Schirm",
                                    "Schueler_Ek1", "Schueler_Ek2", "Schueler_Gk6"}
            for row in BillingPrice.query.all()
        )
        assert all(
            row.status_code not in {"TD-Vereins-Schirm", "Td-Vereins-Schirm"}
            for row in BillingOrgaRule.query.all()
        )
        expected_rent_labels = {
            "Miete Verein": "Fallschirmmiete Verein",
            "Miete Gast": "Fallschirmmiete Gast",
            "Miete Tandemmaster": "Fallschirmmiete Tandemmaster",
        }
        actual_rent_labels = {
            row.code: row.label
            for row in StatusDefinition.query.filter(
                StatusDefinition.code.in_(expected_rent_labels)
            ).all()
        }
        assert actual_rent_labels == expected_rent_labels
        assert StatusDefinition.query.filter_by(code="Video").one().label == "Video"
        assert all(row.label != "Videomann" for row in StatusDefinition.query.all())
        assert StatusDefinition.query.filter_by(code="Miete Partnerverein").first() is None
        technical_tm_rent = StatusDefinition.query.filter_by(code="Miete Tandemmaster").one()
        assert Decimal(str(technical_tm_rent.vat_rate)) == Decimal("19.00")
        aff_labels = {
            row.code: row.label
            for row in StatusDefinition.query.filter(
                StatusDefinition.code.in_(("Aff-Lehrer", "Schueler-Aff-1", "Schueler-Aff-2"))
            ).all()
        }
        assert aff_labels == {
            "Aff-Lehrer": "AFF-Lehrer",
            "Schueler-Aff-1": "Schüler-AFF-1",
            "Schueler-Aff-2": "Schüler-AFF-2",
        }

        period = BillingPricePeriod.query.one()
        assert period.id == 1
        assert period.valid_from == date(2026, 8, 1)
        assert period.valid_to is None
        assert Decimal(str(period.orga_fee_eur)) == Decimal("0.00")

        assert {row.name for row in Flugplatz.query.all()} == {
            "Dessau EDAD",
            "Zerbst EDUZ",
            "Mellenthin DE-0361",
            "Merseburg EDAM",
            "Roitzschjora EDAW",
            "Magdeburg EDBM",
        }
        assert {row.registration for row in Aircraft.query.all()} == {
            "D-EECH",
            "D-FAXI",
            "D-FWJK",
            "D-FALB",
            "ER-AFZ",
            "SE-GEE",
            "50+38",
            "D-EDMO",
            "D-FOJB",
        }
        assert sum(1 for row in Flugplatz.query.all() if row.active) == 2
        assert sum(1 for row in Aircraft.query.all() if row.active) == 1
        assert Flugplatz.query.filter_by(is_home_airfield=True).one().name == "Dessau EDAD"
        assert Aircraft.query.filter_by(registration="SE-GEE").one().default_height == 4000
        assert {row.id for row in Flugplatz.query.all()} == set(range(1, 7))
        assert {row.id for row in Aircraft.query.all()} == set(range(1, 10))
        assert not (Path(os.environ["MANIFEST_RUNTIME_HOME"]) / "secrets" / "auth_config.json").exists()
        assert not (Path(os.environ["MANIFEST_RUNTIME_HOME"]) / "data" / "app_settings.json").exists()

        db.session.remove()


def test_existing_installation_update_does_not_reseed_or_clear_data(tmp_path, monkeypatch):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.flugplatz import Flugplatz
    from app.models.person import Person
    from app.models.sepa_config import SepaConfig

    runtime_home = tmp_path / "existing-install" / "ProgramData" / "ManifestFallschirm"
    first_app = _create_isolated_app(runtime_home, monkeypatch)
    with first_app.app_context():
        person = Person(
            first_name="Update",
            last_name="Sentinel",
            phone="0000000000",
            email="update@example.invalid",
            weight_kg=80,
        )
        db.session.add(person)
        db.session.commit()
        person_id = person.id
        initial_counts = (
            Flugplatz.query.count(),
            Aircraft.query.count(),
            BillingPricePeriod.query.count(),
            BillingPrice.query.count(),
        )
        db.session.remove()
        db.engine.dispose(close=True)

    updated_app = _create_isolated_app(runtime_home, monkeypatch, auto_upgrade="1")
    with updated_app.app_context():
        assert db.session.get(Person, person_id) is not None
        assert initial_counts == (
            Flugplatz.query.count(),
            Aircraft.query.count(),
            BillingPricePeriod.query.count(),
            BillingPrice.query.count(),
        )
        db.session.remove()
        db.engine.dispose(close=True)


def test_full_backup_restore_replaces_seed_with_complete_operating_database(
    tmp_path,
    monkeypatch,
):
    from app import db
    from app.helpers.db_operations import create_database_backup
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingConfig, BillingPricePeriod
    from app.models.email_config import EmailConfig
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.sepa_config import SepaConfig
    from app.models.status_definition import StatusDefinition

    source_home = tmp_path / "backup-source" / "ProgramData" / "ManifestFallschirm"
    source_app = _create_isolated_app(source_home, monkeypatch)
    with source_app.app_context():
        airfield = Flugplatz.query.filter_by(is_home_airfield=True).one()
        aircraft = Aircraft.query.filter_by(active=True).one()
        status = StatusDefinition.query.filter_by(code="Gast", is_active=True).first()
        period = BillingPricePeriod.query.one()
        person = Person(
            first_name="Restore",
            last_name="Fixture",
            phone="0000000001",
            email="restore@example.invalid",
            weight_kg=75,
        )
        db.session.add(person)
        db.session.flush()

        load = Load(
            load_number=77,
            height_m=4000,
            airfield_id=airfield.id,
            aircraft_id=aircraft.id,
            pricing_model_id=period.id,
        )
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(
            load_id=load.id,
            person_id=person.id,
            status_definition_id=status.id if status else None,
            seat=1,
            height_m=4000,
            status_code="Gast",
        )
        db.session.add(entry)
        db.session.flush()

        invoice = Invoice(
            person_id=person.id,
            stage="final",
            seq_number=70001,
            total_amount=Decimal("100.00"),
            payment_method="cash",
            payment_state="paid",
            is_paid=True,
            paid_at=datetime(2026, 9, 30, 12, 0, 0),
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(
            InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=entry.id,
                amount=Decimal("100.00"),
                vat_rate=Decimal("19.00"),
                net_amount=Decimal("84.03"),
                vat_amount=Decimal("15.97"),
                description="Synthetischer Restore-Test",
                item_source="load",
            )
        )

        billing_config = BillingConfig(
            company_name="Restore-Test GmbH",
            street="Teststraße 1",
            zip_code="00000",
            city="Teststadt",
            tax_number="TEST-TAX-NUMBER",
            bank_name="Testbank",
            iban="TEST-IBAN-NOT-REAL",
            smtp_server="smtp.example.invalid",
            smtp_username="test-user",
        )
        email_config = EmailConfig(
            company_name="Restore-Test Mail",
            smtp_server="smtp.example.invalid",
            smtp_port=2525,
            smtp_username="test-user",
        )
        sepa_config = SepaConfig(
            creditor_id="TEST-CREDITOR",
            creditor_name="Restore-Test",
            creditor_iban="DE00000000000000000000",
            creditor_bic="TESTDEFFXXX",
        )
        db.session.add_all([billing_config, email_config, sepa_config])
        db.session.commit()
        person_id = person.id
        load_id = load.id
        invoice_id = invoice.id
        backup_path = create_database_backup(created_by="test")
        db.session.remove()
        db.engine.dispose(close=True)

    target_home = tmp_path / "backup-target" / "ProgramData" / "ManifestFallschirm"
    target_app = _create_isolated_app(target_home, monkeypatch)
    client = target_app.test_client()
    with client.session_transaction() as session:
        session["is_db_admin"] = True

    with Path(backup_path).open("rb") as backup_file:
        response = client.post(
            "/admin/database/import",
            data={"db_file": (backup_file, "complete-test-backup.db")},
            content_type="multipart/form-data",
            follow_redirects=False,
        )
    assert response.status_code == 302

    with target_app.app_context():
        db.session.remove()
        person = db.session.get(Person, person_id)
        load = db.session.get(Load, load_id)
        invoice = db.session.get(Invoice, invoice_id)
        billing_config = BillingConfig.query.one()
        email_config = EmailConfig.query.one()
        sepa_config = SepaConfig.query.one()

        assert person is not None and person.first_name == "Restore"
        assert load is not None and load.entries[0].status_code == "Gast"
        assert invoice is not None and invoice.items[0].description == "Synthetischer Restore-Test"
        assert invoice.is_paid is True and invoice.payment_state == "paid"
        assert invoice.payment_method == "cash"
        assert billing_config.company_name == "Restore-Test GmbH"
        assert billing_config.iban == "TEST-IBAN-NOT-REAL"
        assert billing_config.smtp_server == "smtp.example.invalid"
        assert email_config.smtp_username == "test-user"
        assert sepa_config.creditor_name == "Restore-Test"
        db.session.remove()
        db.engine.dispose(close=True)


def test_side_directories_stay_outside_active_database_dir(fresh_install_app):
    from app.helpers.db_operations import (
        _runtime_paths,
        create_database_backup,
        create_year_archive,
    )

    data_dir = Path(os.environ["MANIFEST_RUNTIME_HOME"]) / "data"
    active_dir = data_dir / "database"
    with fresh_install_app.app_context():
        active_db, resolved_data_dir, backup_dir, archive_dir, temp_dir = _runtime_paths()
        assert active_db == active_dir / "manifest.db"
        assert resolved_data_dir == data_dir
        assert backup_dir == data_dir / "backup"
        assert archive_dir == data_dir / "archive"
        assert temp_dir == data_dir / "temp"

        backup_file = create_database_backup(created_by="test")
        archive_file = create_year_archive(2026, created_by="test")

    assert backup_file.parent == data_dir / "backup"
    assert archive_file.parent == data_dir / "archive"
    assert backup_file.is_file()
    assert archive_file.is_file()
    for dirname in ("backup", "archive", "temp"):
        assert not (active_dir / dirname).exists()


def test_offline_build_allowlists_neutral_seed_but_not_local_runtime_files():
    sensitive_names = {
        "manifest.db",
        "app_settings.json",
        "auth_config.json",
        "split_verify_temp.db",
    }
    required_runtime_dirs = {"runtime/python", "runtime/gtk"}

    for relative_path in (
        "tools/build_offline_compiled_installer_zip.ps1",
    ):
        text = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
        include_dirs = set(_parse_ps_array(text, "includeDirs"))
        include_files = set(_parse_ps_array(text, "includeFiles"))
        exclude_globs = set(_parse_ps_array(text, "excludeGlobs"))

        assert "data" not in include_dirs
        assert "runtime" not in include_dirs
        assert required_runtime_dirs.issubset(include_dirs)
        assert not any(Path(path).name in sensitive_names for path in include_files)
        assert "app/database.sqlite" in exclude_globs
        assert "runtime/gtk/var/cache/**" in exclude_globs
        assert "runtime/python/Lib/test/**" in exclude_globs
        assert "data/backup/**" in exclude_globs

        seed_text = (PROJECT_ROOT / "app/services/neutral_install_seed.py").read_text(
            encoding="utf-8"
        )
        assert "data/manifest.db" not in seed_text
        assert "sqlite3" not in seed_text
        assert "MANIFEST_DB_PATH" not in seed_text

        seed_module = "app/services/neutral_install_seed.py"
        assert seed_module in include_dirs or "app" in include_dirs

    inno_builder = (PROJECT_ROOT / "tools/build_inno_offline_setup.ps1").read_text(
        encoding="utf-8"
    )
    assert 'Copy-IfExists "data"' not in inno_builder
    assert "Assert-InstallerStageSafe -StageRoot $stageDir" in inno_builder
    assert "app\\services\\neutral_install_seed.pyc" in inno_builder
    assert "app\\security\\license_public_key.pem" in inno_builder
    assert "Get-ChildItem -Path $ProjectRoot 'tools\\license'" not in inno_builder
    assert "install_runtime_secrets.py" in inno_builder
    assert "'(^|/)data/'" not in inno_builder
    assert "'^data/'" in inno_builder
    for forbidden in (
        "^data/",
        "\\.(db|sqlite|sqlite3)$",
        "app_settings",
        "auth_config",
        "noch_zu_loeschen",
        "tools/(lizenzgenerator|fingerprint|analyse|pdf-runtime)",
        "tools/license/(?!(install|provision)_runtime_secrets",
        "generate_license_(key|bundle)",
        "license_signing",
        "\\.(dpapi|p12|pfx)$",
        "PRIVATE KEY",
        "runtime/gtk/var/cache",
    ):
        assert forbidden in inno_builder
    assert "Get-ChildItem -Path (Join-Path $ProjectRoot 'tools\\license')" not in inno_builder

    workflow = (PROJECT_ROOT / ".github/workflows/build-installer.yml").read_text(
        encoding="utf-8"
    )
    normalized_workflow = workflow.replace("\\", "/")
    assert workflow.startswith("name: Build Manifest Installer")
    assert "workflow_dispatch:" in workflow
    assert "actions/setup-python@v5" in workflow
    assert 'python-version: "3.14.2"' in workflow
    assert "tools/build_inno_offline_setup.ps1" in normalized_workflow
    assert "runtime/python/python.exe" in normalized_workflow
    assert "Lib/venv" not in normalized_workflow
    assert "manifest-venv-probe" not in workflow
    assert "runtime/python/Lib/site-packages/cryptography" in normalized_workflow
    assert "manifest-installer-${{ github.run_number }}-${{ github.run_attempt }}" in workflow
    assert "softprops/action-gh-release" not in workflow
    assert "Create Release" not in workflow
    assert "pyinstaller" not in workflow.lower()
    assert "github.run_number" in workflow and "github.run_attempt" in workflow
    assert "app/services/neutral_install_seed.pyc" in workflow


def test_installer_creates_database_subdirectory_with_user_write_permissions():
    iss_text = (
        PROJECT_ROOT / "installer/inno/manifest_offline_setup.iss"
    ).read_text(encoding="utf-8")

    assert (
        r'Name: "{commonappdata}\ManifestFallschirm\data\database"; '
        r'Permissions: users-modify'
    ) in iss_text
    assert r"data\database\manifest.db" not in iss_text


def test_bundled_runtime_is_self_contained_no_venv_at_first_start():
    """A normal customer install must never need to create a venv under Program Files
    (WinError 5 root cause); the bundled runtime python must already contain all
    offline dependencies, baked in during the build."""
    zip_builder = (PROJECT_ROOT / "tools/build_offline_compiled_installer_zip.ps1").read_text(
        encoding="utf-8"
    )
    assert "pip install --no-index --find-links $stagingPackages -r $stagingRequirements" in zip_builder
    assert "import flask, sqlalchemy, requests, waitress, cryptography, werkzeug, weasyprint" in zip_builder

    for script_name in (
        "setup_start_manifest.bat",
        "start_manifest_prod.bat",
    ):
        script_text = (PROJECT_ROOT / script_name).read_text(encoding="utf-8")
        assert "-m venv" not in script_text
        assert "VENV_DIR" not in script_text
        assert "VENV_PYTHON" not in script_text

    vbs_text = (PROJECT_ROOT / "start_manifest_prod.vbs").read_text(encoding="utf-8")
    assert "activeVenvDir" not in vbs_text
    assert "IsVenvHealthy" not in vbs_text
    assert "\\venv\\Scripts" not in vbs_text

    iss_text = (
        PROJECT_ROOT / "installer/inno/manifest_offline_setup.iss"
    ).read_text(encoding="utf-8")
    assert "ManifestFallschirm\\venv" not in iss_text


def test_installer_aborts_on_failed_runtime_provisioning():
    """Provisioning failures must be reported before installation starts."""
    iss_text = (
        PROJECT_ROOT / "installer/inno/manifest_offline_setup.iss"
    ).read_text(encoding="utf-8")
    assert "function PrepareToInstall(var NeedsRestart: Boolean): String;" in iss_text
    assert "provision_runtime_secrets.py" in iss_text
    assert "resultCode <> 0" in iss_text
    assert "Die Runtime-Pruefung ist fehlgeschlagen" in iss_text
    # Secrets must not be passed as plain [Run] command-line arguments anymore.
    assert "--admin-password \"\"{code:GetAdminPassword}\"\"" not in iss_text
    assert "MANIFEST_INSTALL_ADMIN_PASSWORD" in iss_text


def test_password_page_requires_confirmation_fields():
    """ZIEL 3/4: Admin- and DB-Admin password each need a confirmation field plus
    a visible retention hint on the same wizard page."""
    iss_text = (
        PROJECT_ROOT / "installer/inno/manifest_offline_setup.iss"
    ).read_text(encoding="utf-8")
    assert "PasswordPage.Add('Admin-Passwort wiederholen:', False);" in iss_text
    assert "PasswordPage.Add('DB-Admin-Passwort wiederholen:', False);" in iss_text
    assert "stimmen nicht ueberein" in iss_text
    assert "Bitte beide Passwoerter sicher aufbewahren" in iss_text
    assert "nur als Hash gespeichert und nicht anzeigbar" in iss_text
    assert "ist eine erneute Runtime-Konfiguration erforderlich" in iss_text
    assert "HintHeaderLabel.Font.Style := [fsBold];" in iss_text
    assert "Surface.Height - HintBodyLabel.Top" in iss_text


def test_installer_branding_uses_separate_small_image():
    iss_text = (PROJECT_ROOT / "installer/inno/manifest_offline_setup.iss").read_text(encoding="utf-8")
    assert "WizardStyle=modern" in iss_text
    assert "WizardImageFile=manifest_wizard.bmp" in iss_text
    assert "WizardSmallImageFile=manifest_wizard_small.png" in iss_text
    assert (PROJECT_ROOT / "installer/inno/manifest_wizard_small.png").is_file()


def test_server_binds_all_interfaces_for_intended_lan_mobile_access():
    """Fehler 2: Waitress binds 0.0.0.0 (not just loopback) on purpose -- the
    PWA has a dedicated 'Mobiler Zugriff' QR-code feature
    (app/templates/pwa/connectivity.html) for other devices on the same WLAN
    to reach the server. The one-time Windows Firewall prompt is the expected
    cost of that intended feature, not a bug to be removed."""
    launcher_text = (PROJECT_ROOT / "manifest_launcher.py").read_text(encoding="utf-8")
    assert 'HOST = "0.0.0.0"' in launcher_text
    connectivity_text = (
        PROJECT_ROOT / "app/templates/pwa/connectivity.html"
    ).read_text(encoding="utf-8")
    assert "Mobiler Zugriff" in connectivity_text


def test_postinstall_launch_survives_setup_exit():
    """Real-world bug: 'MANIFeST OU starten' on the finish page did nothing
    visible. Root cause (confirmed via Inno Setup docs): runasoriginaluser is
    ALREADY the default for postinstall entries, so it changed nothing. The
    actual issue was that launching wscript.exe directly as Filename makes it
    (and its pythonw.exe/Waitress child) a child process of Setup.exe's job
    object, which Windows kills the instant Setup.exe exits after "Fertigstellen"
    -- regardless of nowait. Fix: shellexec hands the launch off to the Windows
    shell broker (like a normal desktop double-click), escaping that job object."""
    iss_text = (
        PROJECT_ROOT / "installer/inno/manifest_offline_setup.iss"
    ).read_text(encoding="utf-8")
    for line in iss_text.splitlines():
        if "Description: \"MANIFeST OU starten\"" in line:
            assert "shellexec" in line
            assert "postinstall" in line
            assert "wscript.exe" not in line
            assert "start_manifest_prod.vbs" in line
        if "pin_taskbar.ps1" in line and "Filename:" in line:
            assert "runasoriginaluser" in line


def test_uninstall_stops_running_server_before_removing_files():
    """ZIEL 7: a still-running production server keeps native DLL/PYD handles
    open (python314.dll, extension modules), which blocks the Windows
    uninstaller from removing hundreds of runtime files. [UninstallRun] must
    request a graceful shutdown (and wait briefly for the port to free) before
    Inno starts deleting files."""
    iss_text = (
        PROJECT_ROOT / "installer/inno/manifest_offline_setup.iss"
    ).read_text(encoding="utf-8")
    assert "[UninstallRun]" in iss_text
    uninstall_run_section = iss_text.split("[UninstallRun]", 1)[1]
    assert "pwa/runtime/shutdown" in uninstall_run_section
    assert "127.0.0.1" in uninstall_run_section


def test_manifest_launcher_uses_readiness_polling_not_fixed_sleep():
    """ZIEL 3: the browser must only open once the server is actually
    reachable, using a bounded, real readiness check instead of a fixed
    threading.Timer(1.5, ...) guess, and startup failures must be surfaced
    (native message, log file hint) instead of failing silently under
    pythonw.exe (no console)."""
    launcher_text = (PROJECT_ROOT / "manifest_launcher.py").read_text(encoding="utf-8")
    assert "threading.Timer(1.5, open_browser)" not in launcher_text
    assert "def wait_for_ready_and_open_browser" in launcher_text
    assert "STARTUP_READY_TIMEOUT_SECONDS" in launcher_text
    assert "_signal_splash_close" in launcher_text
    assert "_show_native_error" in launcher_text
    assert "/pwa/health" in launcher_text
    assert "LOG_FILE" in launcher_text


def _launcher_text() -> str:
    return (PROJECT_ROOT / "manifest_launcher.py").read_text(encoding="utf-8")


def test_manifest_launcher_uses_hta_splash_instead_of_native_window():
    """Die Win32-Splash-Loesung ist durch splash.hta (mshta.exe) ersetzt.
    Der Launcher erzeugt kein eigenes Fenster mehr, signalisiert aber weiterhin
    Fehler ueber den nativen Fehlerdialog."""
    launcher_text = _launcher_text()
    assert "_show_native_notice" not in launcher_text
    assert "_startup_notice" not in launcher_text
    assert "_startup_window_ready" not in launcher_text
    assert "CreateWindowExW" not in launcher_text
    assert "MessageBoxTimeoutW" not in launcher_text
    assert "MessageBoxW" in launcher_text
    assert "def _show_native_error" in launcher_text


def test_manifest_launcher_signals_splash_on_readiness_before_browser():
    """Readiness -> Signaldatei schreiben -> erst dann Browser oeffnen;
    auch im Timeout-Fall wird die Startmeldung vor der Fehlermeldung beendet."""
    launcher_text = _launcher_text()
    body = launcher_text.split("def wait_for_ready_and_open_browser", 1)[1]
    body = body.split("# Sauberer Shutdown", 1)[0]

    ready_branch, timeout_branch = body.split("log.error(", 1)
    assert "/pwa/health" in ready_branch
    assert "_signal_splash_close()" in ready_branch
    assert ready_branch.index("_signal_splash_close()") < ready_branch.index("open_browser()")

    assert "_signal_splash_close()" in timeout_branch
    assert timeout_branch.index("_signal_splash_close()") < timeout_branch.index("_show_native_error(")


def test_manifest_launcher_signals_splash_when_server_already_running():
    """Splash wird geschlossen, bevor an die bestehende Instanz übergeben wird;
    ein belegter Port ohne eigene Instanz führt zum Abbruch (kein Handoff)."""
    launcher_text = _launcher_text()

    guard_block = launcher_text.split("# Single-Instance-Schutz", 1)[1]
    guard_block = guard_block.split("except SystemExit:", 1)[0]
    assert "_signal_splash_handoff()" in guard_block
    assert "handoff_to_existing_instance(" in guard_block
    assert guard_block.index("_signal_splash_handoff()") < guard_block.index(
        "handoff_to_existing_instance("
    )

    main_block = launcher_text.split("if _is_program_entry():", 1)[1]
    assert "if port_in_use(PORT):" in main_block
    assert "_abort_port_in_use()" in main_block
    assert "_abort_port_in_use" in launcher_text
    abort_block = launcher_text.split("def _abort_port_in_use()", 1)[1]
    abort_block = abort_block.split("def ", 1)[0]
    assert "_signal_splash_close()" in abort_block
    assert "sys.exit(5)" in abort_block


def test_launcher_migration_notice_is_not_triggered_by_database_warnings():
    launcher_text = _launcher_text()
    helper = launcher_text.split("def _show_pending_migration_notice", 1)[1]
    helper = helper.split("\n\ntry:", 1)[0]
    assert "get_pending_migration_notice" in helper
    assert "DATABASE_UPGRADE_CLASSIFICATION" not in helper
    assert "DATABASE_UPGRADE_WARNINGS" not in helper
    assert "acknowledge_migration_notice" in helper
    assert "event[\"event_id\"]" in helper


def test_database_startup_distinguishes_fresh_install_from_existing_database():
    app_text = (PROJECT_ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    assert "if database_was_missing:" in app_text
    assert "clear_database_migration_notices(RUNTIME_HOME_ROOT, db_path)" in app_text
    assert 'app.config["PENDING_DATABASE_MIGRATION_NOTICE"] = None' in app_text


def test_startup_migration_notice_uses_programdata_marker_not_new_db_table():
    notice_text = (PROJECT_ROOT / "app" / "helpers" / "migration_notice.py").read_text(encoding="utf-8")
    assert '_FILENAME = "migration_notice.json"' in notice_text
    assert 'Path(runtime_home) / "data" / _FILENAME' in notice_text
    assert "tempfile.NamedTemporaryFile" in notice_text
    assert "temporary_path.replace(path)" in notice_text
    assert "CREATE TABLE" not in notice_text


def _load_launcher_header_helpers() -> dict:
    """Fuehrt nur den Modulkopf von manifest_launcher.py aus (Imports und
    Signal-/Fehlerhelfer); der uebrige Launcher (Secrets, Lizenz,
    create_app) wird nicht importiert."""
    source = _launcher_text()
    header = source.split("import socket", 1)[0]
    namespace: dict = {"__name__": "launcher_header"}
    exec(compile(header, "manifest_launcher_header", "exec"), namespace)
    return namespace


def test_signal_splash_close_writes_signal_file(tmp_path, monkeypatch):
    namespace = _load_launcher_header_helpers()
    signal_path = tmp_path / "manifest_ou_splash_123456.ready"
    monkeypatch.setenv("MANIFEST_SPLASH_SIGNAL", str(signal_path))

    namespace["_signal_splash_close"]()

    assert signal_path.is_file()


def test_signal_splash_handoff_writes_ready_and_handoff_marker(tmp_path, monkeypatch):
    namespace = _load_launcher_header_helpers()
    signal_path = tmp_path / "manifest_ou_splash_123456.ready"
    handoff_path = tmp_path / "manifest_ou_splash_123456.ready.handoff"
    monkeypatch.setenv("MANIFEST_SPLASH_SIGNAL", str(signal_path))

    namespace["_signal_splash_handoff"]()

    assert signal_path.is_file()
    assert handoff_path.is_file()


def test_signal_splash_handoff_is_noop_without_configured_signal(tmp_path, monkeypatch):
    namespace = _load_launcher_header_helpers()
    monkeypatch.delenv("MANIFEST_SPLASH_SIGNAL", raising=False)

    namespace["_signal_splash_handoff"]()

    assert list(tmp_path.iterdir()) == []


def test_signal_splash_close_is_noop_without_configured_signal(tmp_path, monkeypatch):
    namespace = _load_launcher_header_helpers()
    monkeypatch.delenv("MANIFEST_SPLASH_SIGNAL", raising=False)

    namespace["_signal_splash_close"]()

    assert list(tmp_path.iterdir()) == []


def test_signal_splash_close_ignores_unwritable_signal_path(tmp_path, monkeypatch):
    namespace = _load_launcher_header_helpers()
    monkeypatch.setenv(
        "MANIFEST_SPLASH_SIGNAL", str(tmp_path / "fehlt" / "manifest_ou_splash.ready")
    )

    # Fehlender Zielordner darf den Start nicht verhindern.
    namespace["_signal_splash_close"]()



_PS_ARRAY_PATTERN = re.compile(r"\$([A-Za-z]+)\s*=\s*@\((.*?)\)", re.DOTALL)


def _parse_ps_array(script: str, array_name: str) -> list[str]:
    arrays = {name: re.findall(r"'([^']+)'", body) for name, body in _PS_ARRAY_PATTERN.findall(script)}
    assert array_name in arrays, f"${array_name} array not found"
    return arrays[array_name]
