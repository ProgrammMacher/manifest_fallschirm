param(
    [string]$ProjectRoot,
    [string]$OutputDir,
    [string]$PackageName,
    [switch]$Nuitka
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($Nuitka) { Write-Host '[1/8] Runtime vorbereiten' }

if ($Nuitka -and [string]::IsNullOrWhiteSpace($env:MANIFEST_NUITKA_PYTHON)) {
    throw 'MANIFEST_NUITKA_PYTHON muss auf eine separate Python-3.14-Toolchain mit Nuitka 4.2 zeigen.'
}

function Resolve-InsideRoot {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$RelativePath
    )

    $candidate = [System.IO.Path]::GetFullPath((Join-Path $Root $RelativePath))
    $rootFull = [System.IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'
    if (-not $candidate.StartsWith($rootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Pfad ausserhalb des Projektordners ist nicht erlaubt: $RelativePath"
    }
    return $candidate
}

function Get-RelativePath {
    param(
        [Parameter(Mandatory = $true)][string]$BasePath,
        [Parameter(Mandatory = $true)][string]$TargetPath
    )

    $base = [System.IO.Path]::GetFullPath($BasePath)
    $target = [System.IO.Path]::GetFullPath($TargetPath)

    if (-not $base.EndsWith([System.IO.Path]::DirectorySeparatorChar)) {
        $base = $base + [System.IO.Path]::DirectorySeparatorChar
    }

    $baseUri = New-Object System.Uri($base)
    $targetUri = New-Object System.Uri($target)
    $relativeUri = $baseUri.MakeRelativeUri($targetUri)
    return [System.Uri]::UnescapeDataString($relativeUri.ToString()).Replace('/', '\')
}

if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')
}
$ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)

if (-not (Test-Path -LiteralPath $ProjectRoot -PathType Container)) {
    throw "Projektordner nicht gefunden: $ProjectRoot"
}

$runtimePython = Resolve-InsideRoot -Root $ProjectRoot -RelativePath 'runtime\python\python.exe'
if (-not (Test-Path -LiteralPath $runtimePython -PathType Leaf)) {
    throw "Lokale Runtime-Python fehlt: $runtimePython"
}

$wheelhouseValidationScript = Resolve-InsideRoot -Root $ProjectRoot -RelativePath 'tools\validate_offline_wheelhouse.py'
& $runtimePython -B $wheelhouseValidationScript --project-root $ProjectRoot --python $runtimePython
if ($LASTEXITCODE -ne 0) {
    throw 'Offline-Wheelhouse-Pruefung fehlgeschlagen. Build abgebrochen.'
}

if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $ProjectRoot 'build'
}
$OutputDir = [System.IO.Path]::GetFullPath($OutputDir)

[System.IO.Directory]::CreateDirectory($OutputDir) | Out-Null

$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
if ([string]::IsNullOrWhiteSpace($PackageName)) {
    $PackageName = "manifest_offline_compiled_installer_$timestamp"
}
if ($PackageName -notmatch '^manifest_offline_compiled_installer_[A-Za-z0-9_]+$') {
    throw "Ungueltiger Paketname: $PackageName"
}
$stagingRoot = Join-Path $OutputDir $packageName
$zipPath = Join-Path $OutputDir ($packageName + '.zip')

if ((Test-Path -LiteralPath $stagingRoot) -or (Test-Path -LiteralPath $zipPath)) {
    throw "Build-Ziel existiert bereits: $stagingRoot oder $zipPath. Bitte erneut starten."
}
[System.IO.Directory]::CreateDirectory($stagingRoot) | Out-Null

$includeDirs = @(
    'app',
    'runtime/python',
    'runtime/gtk',
    'packages',
    'migrations'
)

$includeFiles = @(
    'start_manifest_prod.bat',
    'start_manifest_prod.vbs',
    'manifest_launcher.py',
    'requirements.txt',
    'error_response.html'
)

$excludeGlobs = @(
    'app/database.sqlite',
    'app/session_data/**',
    'app/uploads/**',
    'data/archive/**',
    'data/backup/**',
    'data/temp/**',
    'runtime/gtk/var/cache/**',
    'runtime/python/Lib/test/**',
    'logs/**',
    '__pycache__/**',
    '*.pyc',
    '*.pyo',
    '*.log'
)

foreach ($relativeDir in $includeDirs) {
    $sourceDir = Resolve-InsideRoot -Root $ProjectRoot -RelativePath $relativeDir
    if (-not (Test-Path -LiteralPath $sourceDir -PathType Container)) {
        throw "Erforderlicher Include-Ordner fehlt: $sourceDir"
    }

    $targetDir = Join-Path $stagingRoot $relativeDir
    [System.IO.Directory]::CreateDirectory($targetDir) | Out-Null

    $allFiles = Get-ChildItem -LiteralPath $sourceDir -Recurse -File -Force
    foreach ($file in $allFiles) {
        $relativeFromRoot = (Get-RelativePath -BasePath $ProjectRoot -TargetPath $file.FullName).Replace('\', '/')
        if ($relativeFromRoot -match '^migrations/' -and
            $relativeFromRoot -notmatch '^migrations/(alembic\.ini|env\.py|versions/[^/]+\.py)$') {
            continue
        }
        $isExcluded = $false
        foreach ($pattern in $excludeGlobs) {
            if ($relativeFromRoot -like $pattern) {
                $isExcluded = $true
                break
            }
        }
        if ($isExcluded) {
            continue
        }

        $targetFile = Join-Path $stagingRoot $relativeFromRoot
        $targetFileDir = Split-Path -Parent $targetFile
        if (-not (Test-Path -LiteralPath $targetFileDir)) {
            [System.IO.Directory]::CreateDirectory($targetFileDir) | Out-Null
        }
        Copy-Item -LiteralPath $file.FullName -Destination $targetFile -Force
    }
}

foreach ($relativeFile in $includeFiles) {
    $sourceFile = Resolve-InsideRoot -Root $ProjectRoot -RelativePath $relativeFile
    if (-not (Test-Path -LiteralPath $sourceFile -PathType Leaf)) {
        Write-Warning "Include-Datei fehlt und wird uebersprungen: $relativeFile"
        continue
    }

    $targetFile = Join-Path $stagingRoot $relativeFile
    $targetDir = Split-Path -Parent $targetFile
    if (-not (Test-Path -LiteralPath $targetDir)) {
        [System.IO.Directory]::CreateDirectory($targetDir) | Out-Null
    }
    Copy-Item -LiteralPath $sourceFile -Destination $targetFile -Force
}

$hardeningScript = Resolve-InsideRoot -Root $ProjectRoot -RelativePath 'tools\harden_installer_stage.py'
$prepareArgs = @('prepare', '--stage', $stagingRoot)
if ($Nuitka) { $prepareArgs += '--native' }
& $runtimePython -B $hardeningScript @prepareArgs
if ($LASTEXITCODE -ne 0) {
    throw 'Produktions-Staging konnte nicht gehaertet werden.'
}

$stagingPython = Join-Path $stagingRoot 'runtime\python\python.exe'
if (-not (Test-Path -LiteralPath $stagingPython -PathType Leaf)) {
    throw "Lokale Runtime-Python fehlt im Staging: $stagingPython"
}

# Die gebuendelte Runtime muss alle Abhaengigkeiten bereits enthalten, damit zur
# Laufzeit (und fuer die Installer-eigene Secrets-Provisionierung) kein separater
# venv-Schritt unter Program Files noetig ist.
$stagingPackages = Join-Path $stagingRoot 'packages'
$stagingRequirements = Join-Path $stagingRoot 'requirements.txt'
Write-Host 'Installiere Offline-Abhaengigkeiten direkt in die gebuendelte Python-Runtime...'
& $stagingPython -m pip install --no-index --find-links $stagingPackages -r $stagingRequirements --disable-pip-version-check
if ($LASTEXITCODE -ne 0) {
    throw 'Offline-Abhaengigkeiten konnten nicht in die Runtime installiert werden.'
}

& $stagingPython -c 'import flask, sqlalchemy, requests, waitress, cryptography, werkzeug, weasyprint'
if ($LASTEXITCODE -ne 0) {
    throw 'Runtime-Selbsttest fehlgeschlagen: Kernmodule fehlen nach der Offline-Installation.'
}

if ($Nuitka) {
    $nativeBuilder = Resolve-InsideRoot -Root $ProjectRoot -RelativePath 'tools\build_nuitka_protected.py'
    & $runtimePython -B $nativeBuilder --stage $stagingRoot --project $ProjectRoot
    if ($LASTEXITCODE -ne 0) {
        throw 'Nuitka-Kompilierung oder deren Pruefung fehlgeschlagen.'
    }
}

$runtimeScripts = Join-Path $stagingRoot 'runtime\python\Scripts'
if (Test-Path -LiteralPath $runtimeScripts -PathType Container) {
    Remove-Item -LiteralPath $runtimeScripts -Recurse -Force
}

$compileTargets = @(
    (Join-Path $stagingRoot 'app'),
    (Join-Path $stagingRoot 'migrations'),
    (Join-Path $stagingRoot 'manifest_launcher.py')
)

foreach ($target in $compileTargets) {
    if (Test-Path -LiteralPath $target) {
        & $stagingPython -m compileall -q -b $target
        if ($LASTEXITCODE -ne 0) {
            throw "Kompilierung fehlgeschlagen fuer: $target"
        }
    }
}

$pythonSourcePaths = @(
    (Join-Path $stagingRoot 'app'),
    (Join-Path $stagingRoot 'migrations'),
    (Join-Path $stagingRoot 'manifest_launcher.py')
)

$removedPyCount = 0
foreach ($path in $pythonSourcePaths) {
    if (-not (Test-Path -LiteralPath $path)) {
        continue
    }

    $item = Get-Item -LiteralPath $path
    if ($item.PSIsContainer) {
        $pyFiles = Get-ChildItem -LiteralPath $path -Recurse -Filter '*.py' -File -Force
        foreach ($pyFile in $pyFiles) {
            Remove-Item -LiteralPath $pyFile.FullName -Force
            $removedPyCount++
        }
    } else {
        if ($item.Extension -ieq '.py') {
            Remove-Item -LiteralPath $item.FullName -Force
            $removedPyCount++
        }
    }
}

if ($Nuitka) {
    foreach ($relative in @('manifest_launcher.pyc', 'app\security\license.pyc', 'app\security\hardware_fingerprint.pyc')) {
        $obsolete = Join-Path $stagingRoot $relative
        if (-not (Test-Path -LiteralPath $obsolete -PathType Leaf)) {
            throw "Erwarteter Bytecode fuer native Ersetzung fehlt: $relative"
        }
        Remove-Item -LiteralPath $obsolete -Force
    }
}

if ($Nuitka) { Write-Host "[5/8] Staging pr$([char]0x00FC)fen" }
$verifyArgs = @('verify', '--stage', $stagingRoot, '--project', $ProjectRoot)
if ($Nuitka) { $verifyArgs += '--native' }
& $runtimePython -B $hardeningScript @verifyArgs
if ($LASTEXITCODE -ne 0) {
    throw 'Produktions-Staging hat die Sicherheitspruefung nicht bestanden.'
}

$metaFile = Join-Path $stagingRoot 'OFFLINE_COMPILED_INSTALLER_CONTENTS.txt'
@(
    "Paket: $packageName"
    "Erstellt: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    "Projektordner: $ProjectRoot"
    "Entfernte .py-Dateien: $removedPyCount"
    ''
    'Include-Ordner:'
    ($includeDirs | ForEach-Object { "- $_" })
    ''
    'Include-Dateien:'
    ($includeFiles | ForEach-Object { "- $_" })
    ''
    'Exclude-Muster:'
    ($excludeGlobs | ForEach-Object { "- $_" })
    ''
    'Hinweis:'
    '- App- und Migrations-Quellcode wurde zu .pyc kompiliert und als .py entfernt.'
) | Set-Content -LiteralPath $metaFile -Encoding UTF8

if ($Nuitka) { Write-Host '[6/8] ZIP erzeugen' }
Compress-Archive -LiteralPath (Get-ChildItem -LiteralPath $stagingRoot -Force | ForEach-Object { $_.FullName }) -DestinationPath $zipPath -CompressionLevel Optimal

$zipItem = Get-Item -LiteralPath $zipPath
$sizeMB = [math]::Round(($zipItem.Length / 1MB), 2)

Write-Host ''
Write-Host 'Offline-COMPILED-Installer-ZIP erfolgreich erstellt.'
Write-Host "ZIP: $zipPath"
Write-Host "Groesse: $sizeMB MB"
Write-Host "Staging: $stagingRoot"
Write-Host "Entfernte .py-Dateien: $removedPyCount"
Write-Host ''
Write-Host 'Hinweis: Das Skript verwendet ausschliesslich Pfade innerhalb des Projektordners und keinen Internetzugriff.'