param(
    [string]$ProjectRoot,
    [switch]$Nuitka
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$buildTimer = [System.Diagnostics.Stopwatch]::StartNew()

function Test-IsccReady {
    param([Parameter(Mandatory = $true)][string]$IsccPath)

    if (-not (Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
        return $false
    }

    $isccDir = Split-Path -Parent $IsccPath
    $compilerDll = Join-Path $isccDir 'ISCmplr.dll'
    $languagesDir = Join-Path $isccDir 'Languages'
    if (-not (Test-Path -LiteralPath $compilerDll -PathType Leaf)) {
        return $false
    }
    if (-not (Test-Path -LiteralPath $languagesDir -PathType Container)) {
        return $false
    }

    return $true
}

function Sync-InnoCompilerFiles {
    param(
        [Parameter(Mandatory = $true)][string]$SourceDir,
        [Parameter(Mandatory = $true)][string]$TargetDir
    )

    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null

    $includePatterns = @('*.exe', '*.dll', '*.e32', '*.issig', '*.isl', '*.iss', '*.bmp')
    foreach ($pattern in $includePatterns) {
        Get-ChildItem -Path $SourceDir -Filter $pattern -File -ErrorAction SilentlyContinue |
            ForEach-Object {
                Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $TargetDir $_.Name) -Force
            }
    }

    $sourceLanguages = Join-Path $SourceDir 'Languages'
    $targetLanguages = Join-Path $TargetDir 'Languages'
    if (Test-Path -LiteralPath $sourceLanguages -PathType Container) {
        if (Test-Path -LiteralPath $targetLanguages) {
            Remove-Item -LiteralPath $targetLanguages -Recurse -Force
        }
        Copy-Item -LiteralPath $sourceLanguages -Destination $targetLanguages -Recurse -Force
    }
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

function Assert-InstallerStageSafe {
    param([Parameter(Mandatory = $true)][string]$StageRoot)

    $requiredFiles = @(
        'app\__init__.pyc',
        'app\version.pyc',
        'app\services\neutral_install_seed.pyc',
        'app\security\license_public_key.pem',
        'app\static\img\manifest_ou.ico',
        'migrations\env.pyc',
        'runtime\python\python.exe',
        'runtime\python\pythonw.exe',
        'runtime\gtk\bin\libcairo-2.dll',
        'start_manifest_prod.bat',
        'start_manifest_prod.vbs',
        'splash.hta',
        'tools\license\install_runtime_secrets.py',
        'tools\license\provision_runtime_secrets.py',
        'tools\pin_taskbar.ps1',
        'requirements.txt'
    )
    if ($Nuitka) {
        $requiredFiles += 'manifest_launcher.exe'
        $requiredFiles += 'native-build-manifest.json'
    } else {
        $requiredFiles += 'manifest_launcher.pyc'
        $requiredFiles += 'app\routes\load.pyc'
    }

    foreach ($relativePath in $requiredFiles) {
        $path = Join-Path $StageRoot $relativePath
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "Required installer stage file is missing: $relativePath"
        }
    }

    $wheelhouse = Join-Path $StageRoot 'packages'
    if (-not (Test-Path -LiteralPath $wheelhouse -PathType Container) -or
        -not (Get-ChildItem -LiteralPath $wheelhouse -Filter '*.whl' -File -ErrorAction SilentlyContinue)) {
        throw 'Installer stage has no offline wheels in packages/.'
    }

    $forbiddenPatterns = @(
        '^data/',
        '(^|/)runtime/(data|logs|session_data|uploads|secrets)/',
        '(^|/)logs/',
        '(^|/)session_data/',
        '(^|/)uploads/',
        '(^|/)noch_zu_loeschen/',
        '(^|/)tools/(lizenzgenerator|fingerprint|analyse|pdf-runtime)/',
        '(^|/)tools/license/(?!(install|provision)_runtime_secrets\.py$)[^/]+$',
        '(^|/)generate_license_(key|bundle)\.pyc?$',
        '(^|/)initialize_signing_key\.pyc?$',
        '(^|/)license_signing\.pyc?$',
        '\.(dpapi|p12|pfx)$',
        '(^|/)[^/]*private[^/]*\.(pem|key)$',
        '(^|/)app_settings\.json$',
        '(^|/)auth_config\.json$',
        '\.(db|sqlite|sqlite3)$',
        '\.log$',
        '(^|/)runtime/gtk/var/cache/'
    )

    foreach ($file in Get-ChildItem -LiteralPath $StageRoot -Recurse -File -Force) {
        $relativePath = (Get-RelativePath -BasePath $StageRoot -TargetPath $file.FullName).Replace('\', '/')
        foreach ($pattern in $forbiddenPatterns) {
            if ($relativePath -match $pattern) {
                throw "Forbidden local/runtime data in installer stage: $relativePath"
            }
        }

        if ($file.Extension -ieq '.pem') {
            $pemHeader = Get-Content -LiteralPath $file.FullName -TotalCount 1 -ErrorAction Stop
            if ($pemHeader -match 'PRIVATE KEY') {
                throw "Private key material in installer stage: $relativePath"
            }
        }
    }
}

try {
if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')
}
$ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)

$buildDir = Join-Path $ProjectRoot 'build'
$buildStamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$stageDir = Join-Path $buildDir ("inno_stage_{0}_{1}" -f $buildStamp, $PID)
$compileOut = Join-Path $buildDir ("inno_output_{0}_{1}" -f $buildStamp, $PID)
$packageName = "manifest_offline_compiled_installer_{0}_{1}" -f $buildStamp, $PID
$compiledZip = Join-Path $buildDir ($packageName + '.zip')
$installerOut = Join-Path $buildDir 'installer'
$issFile = Join-Path $ProjectRoot 'installer\inno\manifest_offline_setup.iss'
$isccCandidates = @(
    'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
    'C:\Program Files\Inno Setup 6\ISCC.exe',
    (Join-Path $ProjectRoot 'tools\inno\ISCC.exe')
)
$isccExe = $isccCandidates | Where-Object {
    Test-IsccReady -IsccPath $_
} | Select-Object -First 1
$iconBuildScript = Join-Path $ProjectRoot 'tools\build_manifest_icon.py'
$runtimePython = Join-Path $ProjectRoot 'runtime\python\python.exe'
$versionFile = Join-Path $ProjectRoot 'app\version.py'
if (-not (Test-Path -LiteralPath $runtimePython -PathType Leaf)) {
    throw "Lokale Runtime-Python fehlt: $runtimePython"
}
if (-not (Test-Path -LiteralPath $versionFile -PathType Leaf)) {
    throw "Zentrale Versionsdatei fehlt: $versionFile"
}
$appVersion = (& $runtimePython -B $versionFile | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $appVersion -notmatch '^\d+\.\d+(?:\.\d+)?$') {
    throw "Ungueltige Anwendungsversion: $appVersion"
}
$installerBaseFilename = 'manifest_ou_' + $appVersion.Replace('.', '_')
if (-not [string]::IsNullOrWhiteSpace($env:MANIFEST_INSTALLER_VARIANT)) {
    if ($env:MANIFEST_INSTALLER_VARIANT -notmatch '^[A-Za-z0-9_]+$') {
        throw 'Ungueltige Installer-Variante.'
    }
    $installerBaseFilename += '_' + $env:MANIFEST_INSTALLER_VARIANT
}
Write-Host "Version erkannt: $appVersion"
Write-Host "Pruefe Voraussetzungen und baue Offline-Installer..."

[System.IO.Directory]::CreateDirectory($buildDir) | Out-Null
$lockPath = Join-Path $buildDir '.inno_build.lock'
try {
    $buildLock = [System.IO.File]::Open(
        $lockPath,
        [System.IO.FileMode]::OpenOrCreate,
        [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::None
    )
}
catch {
    throw "Build-Sperre kann nicht geoeffnet werden (anderer Build oder fehlende Rechte): $($_.Exception.Message)"
}

$stageCreated = $false
$outputCreated = $false
try {
    if (-not $isccExe) {
        throw "Inno Setup Compiler nicht lauffaehig. Erwartet wird eine vollstaendige Compiler-Umgebung (inkl. ISCC.exe/ISCmplr.dll/Languages)."
    }
    Write-Host "Verwende Inno-Compiler: $isccExe"

    if (-not (Test-Path -LiteralPath $issFile -PathType Leaf)) {
        throw "Inno Setup Script fehlt: $issFile"
    }

    Write-Host 'Erzeuge frisches compiled ZIP fuer den Installer-Build...'
    $zipArgs = @{ ProjectRoot = $ProjectRoot; PackageName = $packageName }
    if ($Nuitka) { $zipArgs.Nuitka = $true }
    & (Join-Path $ProjectRoot 'tools\build_offline_compiled_installer_zip.ps1') @zipArgs
    if ($LASTEXITCODE -ne 0) {
        throw 'Compiled ZIP konnte nicht erzeugt werden.'
    }

    if (-not (Test-Path -LiteralPath $compiledZip -PathType Leaf)) {
        throw "Frisch erzeugtes compiled ZIP fehlt: $compiledZip"
    }

    if ($Nuitka) { Write-Host '[7/8] Installer erzeugen' }
    if ((Test-Path -LiteralPath $stageDir) -or (Test-Path -LiteralPath $compileOut)) {
        throw "Build-Verzeichnis existiert bereits. Bitte erneut starten: $stageDir"
    }
    [System.IO.Directory]::CreateDirectory($stageDir) | Out-Null
    $stageCreated = $true
    [System.IO.Directory]::CreateDirectory($installerOut) | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($compiledZip, $stageDir)

    if (Test-Path -LiteralPath $iconBuildScript -PathType Leaf) {
        $stagingPython = Join-Path $stageDir 'runtime\python\python.exe'
        $iconSource = Join-Path $stageDir 'app\static\img\HU_Bleistift.png'
        $iconTarget = Join-Path $stageDir 'app\static\img\manifest_ou.ico'
        & $stagingPython -B -c "import runpy, sys; from pathlib import Path; runpy.run_path(sys.argv[1])['build_icon'](Path(sys.argv[2]), Path(sys.argv[3]))" $iconBuildScript $iconSource $iconTarget
        if ($LASTEXITCODE -ne 0) {
            throw "Installer-Icon konnte im Staging nicht erstellt werden (Exit-Code $LASTEXITCODE)."
        }
    }

    # Nur der Runtime-Provisionierer wird ausgeliefert; Generator/Signer bleiben lokal.
    $licenseToolsTarget = Join-Path $stageDir 'tools\license'
    [System.IO.Directory]::CreateDirectory($licenseToolsTarget) | Out-Null
    $installSecretsSource = Join-Path $ProjectRoot 'tools\license\install_runtime_secrets.py'
    if (-not (Test-Path -LiteralPath $installSecretsSource -PathType Leaf)) {
        throw "Runtime-Secrets-Provisionierer fehlt: $installSecretsSource"
    }
    Copy-Item -LiteralPath $installSecretsSource -Destination (Join-Path $licenseToolsTarget 'install_runtime_secrets.py') -Force
    $provisionSource = Join-Path $ProjectRoot 'installer\inno\provision_runtime_secrets.py'
    if (-not (Test-Path -LiteralPath $provisionSource -PathType Leaf)) {
        throw "Installer-Provisionierer fehlt: $provisionSource"
    }
    Copy-Item -LiteralPath $provisionSource -Destination (Join-Path $licenseToolsTarget 'provision_runtime_secrets.py') -Force

    $taskbarPinScriptSrc = Join-Path $ProjectRoot 'tools\pin_taskbar.ps1'
    $taskbarPinScriptDst = Join-Path $stageDir 'tools\pin_taskbar.ps1'
    if (-not (Test-Path -LiteralPath $taskbarPinScriptSrc -PathType Leaf)) {
        throw "Taskleisten-Skript fehlt: $taskbarPinScriptSrc"
    }
    $taskbarPinDir = Split-Path -Parent $taskbarPinScriptDst
    [System.IO.Directory]::CreateDirectory($taskbarPinDir) | Out-Null
    Copy-Item -LiteralPath $taskbarPinScriptSrc -Destination $taskbarPinScriptDst -Force

    Assert-InstallerStageSafe -StageRoot $stageDir

    $hardeningScript = Join-Path $ProjectRoot 'tools\harden_installer_stage.py'
    $verifyArgs = @('verify', '--stage', $stageDir, '--project', $ProjectRoot, '--installer')
    if ($Nuitka) { $verifyArgs += '--native' }
    & $runtimePython -B $hardeningScript @verifyArgs
    if ($LASTEXITCODE -ne 0) {
        throw 'Installer-Staging hat die Sicherheitspruefung nicht bestanden.'
    }

    $packagedVersion = (& $runtimePython -B (Join-Path $stageDir 'app\version.pyc') | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $packagedVersion -cne $appVersion) {
        throw "Paketierte Version stimmt nicht mit der Build-Version ueberein: '$packagedVersion' statt '$appVersion'."
    }

    [System.IO.Directory]::CreateDirectory($compileOut) | Out-Null
    $outputCreated = $true
    if ($Nuitka) {
        $stagedIss = Join-Path $compileOut 'manifest_offline_setup.iss'
        $issText = [System.IO.File]::ReadAllText($issFile, [System.Text.Encoding]::UTF8)
        if ($issText -match '(?im)^\s*procedure\s+CurStepChanged\s*\(') {
            throw 'Inno-CurStepChanged ist bereits definiert; Bereinigung muss integriert werden.'
        }
        $nativeManifest = Get-Content -LiteralPath (Join-Path $stageDir 'native-build-manifest.json') -Raw | ConvertFrom-Json
        $nativeEntries = @($nativeManifest.files.PSObject.Properties)
        $checks = foreach ($entry in $nativeEntries) {
            $name = $entry.Name.Replace('/', '\')
            "    VerifyNativeFile('$name', '$($entry.Value)');"
        }
        $deletions = foreach ($entry in $nativeEntries) {
            if ($entry.Name -eq 'manifest_launcher.exe') {
                $name = 'manifest_launcher.pyc'
            } else {
                $name = $entry.Name.Replace('/', '\').Replace('.cp314-win_amd64.pyd', '.pyc')
            }
            "    DeleteObsoleteBytecode('$name');"
        }
        $issText += @'

procedure VerifyNativeFile(const Name, ExpectedHash: String);
var
  Path: String;
begin
  Path := ExpandConstant('{app}\' + Name);
  if not FileExists(Path) then
    RaiseException('Native Datei fehlt nach der Installation: ' + Path);
  if CompareText(GetSHA256OfFile(Path), ExpectedHash) <> 0 then
    RaiseException('Native Datei ist nach der Installation beschaedigt oder veraltet: ' + Path);
end;

procedure DeleteObsoleteBytecode(const Name: String);
var
  Path: String;
begin
  Path := ExpandConstant('{app}\' + Name);
  if FileExists(Path) and not DeleteFile(Path) then
    RaiseException('Veraltete Schutzdatei konnte nicht entfernt werden: ' + Path);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
'@
        $issText += "`r`n" + ($checks -join "`r`n") + "`r`n" + ($deletions -join "`r`n") + "`r`n"
        $issText += @'
  end;
end;
'@
        [System.IO.File]::WriteAllText($stagedIss, $issText, (New-Object System.Text.UTF8Encoding($false)))
        foreach ($image in @('manifest_wizard.bmp', 'manifest_wizard_small.png')) {
            Copy-Item -LiteralPath (Join-Path (Split-Path -Parent $issFile) $image) -Destination (Join-Path $compileOut $image)
        }
        $issFile = $stagedIss
    }
    Write-Host "Kompiliere Inno Setup mit: $isccExe"
    Write-Host "Stage-Verzeichnis: $stageDir"
    $isccArgs = @(
        "/DStageDir=`"$stageDir`"",
        "/DMyAppVersion=$appVersion",
        "/DInstallerBaseFilename=$installerBaseFilename",
        "/O`"$compileOut`"",
        "`"$issFile`""
    )
    $isccProcess = Start-Process -FilePath $isccExe -ArgumentList $isccArgs -NoNewWindow -Wait -PassThru
    if ($isccProcess.ExitCode -ne 0) {
        throw "Inno Setup Build fehlgeschlagen (Exit-Code $($isccProcess.ExitCode))."
    }

    $primaryInstaller = Join-Path $installerOut ($installerBaseFilename + '.exe')
    $newInstaller = Join-Path $compileOut ($installerBaseFilename + '.exe')
    if (-not (Test-Path -LiteralPath $newInstaller -PathType Leaf)) {
        throw "Neu gebauter Installer fehlt: $newInstaller"
    }
    if (Test-Path -LiteralPath $primaryInstaller -PathType Leaf) {
        $backupInstaller = Join-Path $compileOut 'previous-installer.bak'
        [System.IO.File]::Replace($newInstaller, $primaryInstaller, $backupInstaller)
    } else {
        [System.IO.File]::Move($newInstaller, $primaryInstaller)
    }

    Write-Host ''
    Write-Host 'Offline-Setup erfolgreich erstellt.'
    Write-Host "Installer: $primaryInstaller"
    Write-Host "Output-Ordner: $installerOut"
    if ($Nuitka) { Write-Host '[8/8] Fertig' }
}
finally {
    if ($buildLock) {
        $buildLock.Close()
        $buildLock.Dispose()
    }

    if ($stageCreated -and (Test-Path -LiteralPath $stageDir)) {
        try {
            Remove-Item -LiteralPath $stageDir -Recurse -Force
        }
        catch {
            Write-Warning "Konnte Stage-Verzeichnis nicht komplett entfernen: $stageDir"
        }
    }
    if ($outputCreated -and (Test-Path -LiteralPath $compileOut)) {
        try {
            Remove-Item -LiteralPath $compileOut -Recurse -Force
        }
        catch {
            Write-Warning "Konnte Ausgabe-Verzeichnis nicht komplett entfernen: $compileOut"
        }
    }
}
}
finally {
    if ($Nuitka) {
        $buildTimer.Stop()
        $elapsed = $buildTimer.Elapsed
        Write-Host ('Gesamtdauer: {0:00}:{1:00}:{2:00}' -f [int][Math]::Floor($elapsed.TotalHours), $elapsed.Minutes, $elapsed.Seconds)
    }
}
