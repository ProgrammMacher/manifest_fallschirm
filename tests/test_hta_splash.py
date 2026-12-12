"""Tests fuer die HTA-Startmeldung (mshta.exe + splash.hta + Signaldatei)."""
from __future__ import annotations

from pathlib import Path

from tools.harden_installer_stage import native_vbs


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (PROJECT_ROOT / relative).read_text(encoding="utf-8")


def test_splash_hta_shows_manifest_branding_and_required_texts():
    hta = _read("splash.hta")
    assert "<title>MANIFeST OU</title>" in hta
    assert 'src="app/static/img/HU_Bleistift.png"' in hta
    assert 'id="appName">MANIFeST OU<' in hta
    assert "MANIFeST OU wird gestartet" in hta
    assert "Bitte warten. Die Anwendung wird geladen." in hta
    # Bestehende MANIFeST-OU-Optik (Markenrot aus app/templates/base.html).
    assert "#d60000" in hta


def test_splash_hta_window_is_centered_without_menu_or_buttons():
    hta = _read("splash.hta")
    assert 'singleinstance="yes"' in hta
    assert 'caption="yes"' in hta
    assert 'sysmenu="no"' in hta
    assert 'scroll="no"' in hta
    assert 'maximizebutton="no"' in hta
    assert 'minimizebutton="no"' in hta
    assert "window.resizeTo(" in hta
    assert "window.moveTo(" in hta
    lowered = hta.lower()
    assert "<button" not in lowered
    assert "<input" not in lowered


def test_splash_hta_keeps_minimum_visible_time_and_forty_second_fallback():
    hta = _read("splash.hta")
    assert "MIN_VISIBLE_MS = 4000" in hta
    assert "MAX_VISIBLE_MS = 40000" in hta
    assert "elapsed < MIN_VISIBLE_MS" in hta
    assert "elapsed >= MAX_VISIBLE_MS" in hta


def test_splash_hta_waits_for_signal_file_in_temp():
    hta = _read("splash.hta")
    assert "MANIFEST_SPLASH_SIGNAL" in hta
    assert "MANIFEST_SPLASH_TOKEN" in hta
    assert 'ExpandEnvironmentStrings("%TEMP%")' in hta
    assert "manifest_ou_splash_" in hta
    assert "FileExists(signalPath)" in hta
    assert "DeleteFile(signalPath, true)" in hta


def test_splash_signal_environment_variable_is_shared_by_all_components():
    for relative in ("splash.hta", "start_manifest_prod.vbs", "manifest_launcher.py"):
        assert "MANIFEST_SPLASH_SIGNAL" in _read(relative), relative


def test_vbs_starts_splash_before_launcher_and_passes_temp_signal():
    vbs = _read("start_manifest_prod.vbs")
    assert "Sub LaunchSplash()" in vbs
    assert 'scriptDir & "\\splash.hta"' in vbs
    assert '"mshta.exe """' in vbs
    assert 'shell.Environment("Process").Item("MANIFEST_SPLASH_SIGNAL")' in vbs
    assert 'shell.Environment("Process").Item("MANIFEST_SPLASH_TOKEN")' in vbs
    assert "manifest_ou_splash_" in vbs
    assert 'ExpandEnvironmentStrings("%TEMP%")' in vbs
    assert vbs.index("LaunchSplash") < vbs.index('shell.Run """" & activePythonw')


def test_native_vbs_keeps_splash_launch_for_installed_exe():
    native = native_vbs(_read("start_manifest_prod.vbs"))
    assert "LaunchSplash" in native
    assert "mshta.exe" in native
    assert "MANIFEST_SPLASH_SIGNAL" in native
    assert 'shell.Run """" & entry & """", 0, False' in native


def test_installer_build_ships_splash_hta():
    zip_builder = _read("tools/build_offline_compiled_installer_zip.ps1")
    assert "'splash.hta'" in zip_builder
    inno_builder = _read("tools/build_inno_offline_setup.ps1")
    assert "'splash.hta'" in inno_builder
    harden = _read("tools/harden_installer_stage.py")
    assert '"splash.hta"' in harden
