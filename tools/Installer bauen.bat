@echo off
setlocal

cd /d "%~dp0.."
if errorlevel 1 (
  echo [FEHLER] Projektordner konnte nicht geoeffnet werden.
  set EXIT_CODE=1
  goto :failed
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
  echo [FEHLER] Inno Setup Build fehlgeschlagen. Exit-Code: %EXIT_CODE%
  goto :failed
)

echo.
echo Installer erfolgreich erstellt.
goto :finish

:failed
echo.
echo Installer-Erstellung fehlgeschlagen.

:finish
echo Beliebige Taste druecken zum Schliessen ...
pause >nul
exit /b %EXIT_CODE%
