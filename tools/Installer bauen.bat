@echo off
setlocal

cd /d "%~dp0.."
if errorlevel 1 (
  echo [FEHLER] Projektordner konnte nicht geoeffnet werden.
  exit /b 1
)

echo ====================================
echo Manifest OU Installer Builder
echo ====================================
echo [Build] Erzeuge Offline-Installer...
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\build_inno_offline_setup.ps1"
set EXIT_CODE=%ERRORLEVEL%

if not "%EXIT_CODE%"=="0" (
  echo.
  echo [FEHLER] Inno Setup Build fehlgeschlagen. Exit-Code: %EXIT_CODE%
  exit /b %EXIT_CODE%
)

echo.
echo [OK] Build erfolgreich. Installer-Pfad siehe oben.
exit /b 0
