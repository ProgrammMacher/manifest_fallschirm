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
echo Buildausgabe dauert lang. Vorgang nicht unterbrechen.
if not defined MANIFEST_NUITKA_PYTHON (
  if exist "%LOCALAPPDATA%\MANIFeST-Build\py314\Scripts\python.exe" (
    set "MANIFEST_NUITKA_PYTHON=%LOCALAPPDATA%\MANIFeST-Build\py314\Scripts\python.exe"
    if not defined MANIFEST_NUITKA_COMPILER (
      set "MANIFEST_NUITKA_COMPILER=zig"
      set "PATH=%LOCALAPPDATA%\MANIFeST-Build\py314\Lib\site-packages\ziglang;%PATH%"
    ) else (
      if /I "%MANIFEST_NUITKA_COMPILER%"=="zig" set "PATH=%LOCALAPPDATA%\MANIFeST-Build\py314\Lib\site-packages\ziglang;%PATH%"
    )
  )
)
echo [Build] Erzeuge Offline-Installer...
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\build_inno_offline_setup.ps1" -Nuitka
set EXIT_CODE=%ERRORLEVEL%

if not "%EXIT_CODE%"=="0" (
  echo.
  echo [FEHLER] Inno Setup Build fehlgeschlagen. Exit-Code: %EXIT_CODE%
  exit /b %EXIT_CODE%
)

echo.
echo [OK] Build erfolgreich. Installer-Pfad siehe oben.
exit /b 0
