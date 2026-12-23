#define MyAppName "MANIFeST OU"
#ifndef MyAppVersion
  #error MyAppVersion muss vom Installer-Build gesetzt werden.
#endif
#ifndef InstallerBaseFilename
  #error InstallerBaseFilename muss vom Installer-Build gesetzt werden.
#endif
#define MyAppPublisher "MANIFeST"
#define MyAppExeName "start_manifest_prod.vbs"
#ifndef StageDir
  #define StageDir "..\\..\\build\\inno_stage"
#endif

[Setup]
AppId={{A8C3B004-9B21-4BE2-B54A-97E0C28C2AA1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\MANIFeST OU
DefaultGroupName=MANIFeST OU
DisableProgramGroupPage=yes
OutputDir=..\..\build\installer
OutputBaseFilename={#InstallerBaseFilename}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
WizardImageFile=manifest_wizard.bmp
WizardSmallImageFile=manifest_wizard_small.png
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile={#StageDir}\app\static\img\manifest_ou.ico
UninstallDisplayIcon={app}\app\static\img\manifest_ou.ico

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs

[InstallDelete]
Type: files; Name: "{app}\setup_start_manifest.bat"
Type: files; Name: "{app}\diagnose_pdf_runtime.bat"
Type: files; Name: "{app}\run_migrations.pyc"
Type: files; Name: "{app}\app\templates\load\debug.html"
Type: files; Name: "{app}\app\helpers\file_utils vielleicht löschen.pyc"
Type: files; Name: "{app}\app\static\pwa\js\connect-löschen-kann-weg.js"
Type: files; Name: "{app}\app\static\pwa\js\connect_ui-löschen-kann.weg.js"
Type: files; Name: "{app}\migrations\20260403_add_fuel_required_to_load.pyc"
Type: files; Name: "{app}\migrations\20260410_add_email_audit_fields_to_invoice.pyc"
Type: files; Name: "{app}\migrations\20260419_remove_flugplatz_from_pricing.pyc"
Type: files; Name: "{app}\migrations\20260506_add_smtp_fallback_host_to_billing_config.pyc"
Type: files; Name: "{app}\migrations\cleanup_billing_price_status_codes.pyc"
Type: files; Name: "{app}\migrations\db_migrations.pyc"
Type: files; Name: "{app}\migrations\list_tables.pyc"
Type: files; Name: "{app}\migrations\migrate_billing_config_mail_fields.pyc"
Type: files; Name: "{app}\migrations\migrate_billing_orga_rules.pyc"
Type: files; Name: "{app}\migrations\migrate_billing_orga_rules_v2.pyc"
Type: files; Name: "{app}\migrations\migrate_billing_price_period_overlap_policy.pyc"
Type: files; Name: "{app}\runtime\python\Scripts\alembic.exe"
Type: files; Name: "{app}\runtime\python\Scripts\email_validator.exe"
Type: files; Name: "{app}\runtime\python\Scripts\flask.exe"
Type: files; Name: "{app}\runtime\python\Scripts\fonttools.exe"
Type: files; Name: "{app}\runtime\python\Scripts\mako-render.exe"
Type: files; Name: "{app}\runtime\python\Scripts\normalizer.exe"
Type: files; Name: "{app}\runtime\python\Scripts\pip.exe"
Type: files; Name: "{app}\runtime\python\Scripts\pip3.14.exe"
Type: files; Name: "{app}\runtime\python\Scripts\pip3.exe"
Type: files; Name: "{app}\runtime\python\Scripts\pyftmerge.exe"
Type: files; Name: "{app}\runtime\python\Scripts\pyftsubset.exe"
Type: files; Name: "{app}\runtime\python\Scripts\qr.exe"
Type: files; Name: "{app}\runtime\python\Scripts\ttx.exe"
Type: files; Name: "{app}\runtime\python\Scripts\waitress-serve.exe"
Type: files; Name: "{app}\runtime\python\Scripts\weasyprint.exe"

[Dirs]
Name: "{commonappdata}\ManifestFallschirm"; Permissions: users-modify
Name: "{commonappdata}\ManifestFallschirm\secrets"; Permissions: users-modify
Name: "{commonappdata}\ManifestFallschirm\logs"; Permissions: users-modify
Name: "{commonappdata}\ManifestFallschirm\data"; Permissions: users-modify
Name: "{commonappdata}\ManifestFallschirm\data\database"; Permissions: users-modify
Name: "{commonappdata}\ManifestFallschirm\uploads"; Permissions: users-modify
Name: "{commonappdata}\ManifestFallschirm\session_data"; Permissions: users-modify

[Tasks]
Name: "desktopicon"; Description: "Desktop-Symbol erstellen"; GroupDescription: "Zusaetzliche Symbole:"; Flags: unchecked
Name: "taskbarpin"; Description: "An Taskleiste anheften (wenn unterstuetzt)"; GroupDescription: "Zusaetzliche Symbole:"; Flags: unchecked

[Icons]
Name: "{group}\MANIFeST OU"; Filename: "{app}\start_manifest_prod.vbs"; IconFilename: "{app}\app\static\img\manifest_ou.ico"
Name: "{autodesktop}\MANIFeST OU"; Filename: "{app}\start_manifest_prod.vbs"; IconFilename: "{app}\app\static\img\manifest_ou.ico"; Tasks: desktopicon

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\tools\pin_taskbar.ps1"" -TargetPath ""{app}\start_manifest_prod.vbs"""; StatusMsg: "Optionales Taskleisten-Pinning wird ausgefuehrt..."; Flags: runhidden waituntilterminated skipifsilent runasoriginaluser; Tasks: taskbarpin
; shellexec (statt direktem wscript.exe-Aufruf als Kindprozess von Setup.exe)
; ist zwingend noetig: ohne shellexec haengt der gestartete Prozessbaum
; (wscript.exe -> pythonw.exe -> Waitress) als Kindprozess am Job-Object von
; Setup.exe und wird von Windows beim Beenden von Setup.exe (Klick auf
; "Fertigstellen") sofort mitbeendet - "nowait" verhindert das NICHT, es
; sorgt nur dafuer, dass Setup nicht auf das Prozessende wartet. Per
; shellexec uebernimmt stattdessen der Windows-Shell-Broker den Start,
; genau wie beim manuellen Doppelklick auf die Desktop-Verknuepfung, und der
; Prozess bleibt nach Setup-Ende am Leben.
Filename: "{app}\start_manifest_prod.vbs"; Description: "MANIFeST OU starten"; Flags: postinstall shellexec nowait skipifsilent

[UninstallRun]
; Laeuft VOR dem Entfernen der Dateien: bittet einen eventuell noch
; laufenden Produktivserver um sauberes Beenden und wartet kurz, bis der
; Port frei ist. Verhindert, dass geladene DLLs/PYDs der Runtime (python.exe,
; python314.dll, native Erweiterungsmodule) die Deinstallation blockieren und
; Hunderte Dateien zurueckbleiben.
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$ErrorActionPreference = 'SilentlyContinue'; try {{ Invoke-WebRequest -Uri 'http://127.0.0.1:5000/pwa/runtime/shutdown' -Method POST -TimeoutSec 2 -UseBasicParsing | Out-Null }} catch {{}}; for ($i = 0; $i -lt 20; $i++) {{ $portOpen = $false; try {{ $c = New-Object System.Net.Sockets.TcpClient; $c.Connect('127.0.0.1', 5000); $portOpen = $true; $c.Close() }} catch {{}}; if (-not $portOpen) {{ break }}; Start-Sleep -Milliseconds 250 }}"""; Flags: runhidden waituntilterminated

[Code]
var
  LicensePage: TInputQueryWizardPage;
  PasswordPage: TInputQueryWizardPage;
  PasswordFrames: array[0..3] of TPanel;
  PreparationInfoLabel: TNewStaticText;

function SetEnvironmentVariable(lpName, lpValue: String): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

function IsSilentInstall: Boolean;
begin
  Result := WizardSilent();
end;

function ParamValue(const ParamName: String): String;
begin
  Result := Trim(ExpandConstant('{param:' + ParamName + '|}'));
end;

function EffectiveLicenseKey: String;
begin
  Result := ParamValue('LICENSEKEY');
  if Result = '' then
    Result := Trim(LicensePage.Values[0]);
end;

function EffectiveAdminPassword: String;
begin
  Result := ParamValue('ADMINPASSWORD');
  if Result = '' then
    Result := PasswordPage.Values[0];
end;

function EffectiveAdminPasswordConfirm: String;
begin
  Result := ParamValue('ADMINPASSWORD');
  if Result = '' then
    Result := PasswordPage.Values[1];
end;

function EffectiveDbAdminPassword: String;
begin
  Result := ParamValue('DBADMINPASSWORD');
  if Result = '' then
    Result := PasswordPage.Values[2];
end;

function EffectiveDbAdminPasswordConfirm: String;
begin
  Result := ParamValue('DBADMINPASSWORD');
  if Result = '' then
    Result := PasswordPage.Values[3];
end;

function ProgramDataRoot: String;
begin
  Result := ExpandConstant('{commonappdata}\ManifestFallschirm');
end;

function ProgramDataSecretsPath(Param: String): String;
begin
  Result := ProgramDataRoot() + '\secrets\auth_config.json';
end;

procedure PasswordEditEnter(Sender: TObject);
var
  I: Integer;
begin
  for I := 0 to 3 do
    if Sender = PasswordPage.Edits[I] then
      PasswordFrames[I].Color := clHighlight;
end;

procedure PasswordEditExit(Sender: TObject);
var
  I: Integer;
begin
  for I := 0 to 3 do
    if Sender = PasswordPage.Edits[I] then
      PasswordFrames[I].Color := clWindowFrame;
end;

procedure InitializeWizard;
var
  HintHeaderLabel, HintBodyLabel: TNewStaticText;
  RowHeight, RowTop, FrameWidth, I: Integer;
  HintTop: Integer;
begin
  LicensePage := CreateInputQueryPage(
    wpSelectDir,
    'Lizenzschluessel',
    'Bitte Lizenzschluessel eingeben',
    'Der Schluessel wird lokal gespeichert und bei jedem Start geprueft.'
  );
  LicensePage.Add('Lizenzschluessel:', False);

  PasswordPage := CreateInputQueryPage(
    LicensePage.ID,
    'Admin-Konfiguration',
    'Admin- und DB-Admin-Passwort setzen',
    'Jedes Passwort bitte zur Kontrolle zweimal eingeben.'
  );
  PasswordPage.Add('Admin-Passwort:', False);
  PasswordPage.Add('Admin-Passwort wiederholen:', False);
  PasswordPage.Add('DB-Admin-Passwort:', False);
  PasswordPage.Add('DB-Admin-Passwort wiederholen:', False);

  for I := 0 to 3 do
  begin
    PasswordPage.PromptLabels[I].Font.Style := [fsBold];
    PasswordPage.Edits[I].Font.Size := PasswordPage.Edits[I].Font.Size + 3;
    PasswordPage.Edits[I].BorderStyle := bsSingle;
    PasswordPage.Edits[I].OnEnter := @PasswordEditEnter;
    PasswordPage.Edits[I].OnExit := @PasswordEditExit;
  end;
  FrameWidth := ScaleX(3);
  RowHeight := PasswordPage.PromptLabels[0].Height + PasswordPage.Edits[0].Height + ScaleY(12);
  for I := 0 to 3 do
  begin
    RowTop := I * RowHeight;
    PasswordPage.PromptLabels[I].Top := RowTop;
    PasswordPage.Edits[I].Top := RowTop + PasswordPage.PromptLabels[I].Height + ScaleY(4);
    PasswordFrames[I] := TPanel.Create(PasswordPage);
    PasswordFrames[I].Parent := PasswordPage.Surface;
    PasswordFrames[I].BevelOuter := bvNone;
    PasswordFrames[I].StyleElements := [];
    PasswordFrames[I].Color := clWindowFrame;
    PasswordFrames[I].SetBounds(PasswordPage.Edits[I].Left,
      PasswordPage.Edits[I].Top - ScaleY(2), PasswordPage.Edits[I].Width,
      PasswordPage.Edits[I].Height + ScaleY(4));
    PasswordFrames[I].SendToBack;
    PasswordPage.Edits[I].Left := PasswordPage.Edits[I].Left + FrameWidth;
    PasswordPage.Edits[I].Width := PasswordPage.Edits[I].Width - 2 * FrameWidth;
  end;

  HintTop := 4 * RowHeight + ScaleY(6);

  HintHeaderLabel := TNewStaticText.Create(PasswordPage);
  HintHeaderLabel.Parent := PasswordPage.Surface;
  HintHeaderLabel.Left := 0;
  HintHeaderLabel.Top := HintTop;
  HintHeaderLabel.Width := PasswordPage.Surface.Width;
  HintHeaderLabel.AutoSize := True;
  HintHeaderLabel.Font.Style := [fsBold];
  HintHeaderLabel.Font.Size := HintHeaderLabel.Font.Size + 1;
  HintHeaderLabel.Caption := 'Wichtig:';

  HintBodyLabel := TNewStaticText.Create(PasswordPage);
  HintBodyLabel.Parent := PasswordPage.Surface;
  HintBodyLabel.Left := 0;
  HintBodyLabel.Top := HintHeaderLabel.Top + HintHeaderLabel.Height + ScaleY(4);
  HintBodyLabel.Width := PasswordPage.Surface.Width;
  { Hoehe fuellt den verbleibenden, tatsaechlich sichtbaren Platz der Seite
    (statt einer festen Pixelzahl), damit auf keiner Aufloesung/DPI-Stufe
    Text unten abgeschnitten wird. }
  HintBodyLabel.Height := PasswordPage.Surface.Height - HintBodyLabel.Top;
  HintBodyLabel.AutoSize := False;
  HintBodyLabel.WordWrap := True;
  HintBodyLabel.Font.Size := HintBodyLabel.Font.Size + 1;
  HintBodyLabel.Caption :=
    'Bitte beide Passwoerter sicher aufbewahren: Sie werden fuer administrative ' +
    'Funktionen benoetigt. Sie sind nur als Hash gespeichert und nicht anzeigbar. Bei Verlust ' +
    'ist eine erneute Runtime-Konfiguration erforderlich.';

  PreparationInfoLabel := TNewStaticText.Create(WizardForm);
  PreparationInfoLabel.Parent := WizardForm;
  PreparationInfoLabel.Left := ScaleX(20);
  PreparationInfoLabel.Top := WizardForm.PageNameLabel.Top + WizardForm.PageNameLabel.Height + ScaleY(40);
  PreparationInfoLabel.Width := WizardForm.ClientWidth - ScaleX(40);
  PreparationInfoLabel.AutoSize := False;
  PreparationInfoLabel.WordWrap := True;
  PreparationInfoLabel.Font.Size := 11;
  PreparationInfoLabel.Font.Style := [fsBold];
  PreparationInfoLabel.Visible := False;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpPreparing then
    PreparationInfoLabel.Visible := True
  else if CurPageID = wpInstalling then
    PreparationInfoLabel.Visible := False;
end;

function AlternateConfigurationExists: Boolean;
var
  customSecrets, customHome: String;
begin
  customSecrets := Trim(GetEnv('MANIFEST_SECRETS_PATH'));
  customHome := Trim(GetEnv('MANIFEST_RUNTIME_HOME'));
  Result := FileExists(ExpandConstant('{app}\data\secrets\auth_config.json')) or
    ((customSecrets <> '') and FileExists(customSecrets)) or
    ((customHome <> '') and (FileExists(AddBackslash(customHome) + 'secrets\auth_config.json') or
      FileExists(AddBackslash(customHome) + 'data\secrets\auth_config.json')));
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if (PageID = LicensePage.ID) or (PageID = PasswordPage.ID) then
    Result := FileExists(ProgramDataSecretsPath('')) or AlternateConfigurationExists();
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  L, A, AC, D, DC: String;
begin
  Result := True;
  if FileExists(ProgramDataSecretsPath('')) then
    exit;

  if CurPageID = LicensePage.ID then
  begin
    L := EffectiveLicenseKey();
    if L = '' then
    begin
      MsgBox('Bitte Lizenzschluessel eingeben.', mbError, MB_OK);
      Result := False;
      exit;
    end;
  end;

  if CurPageID = PasswordPage.ID then
  begin
    A := EffectiveAdminPassword();
    AC := EffectiveAdminPasswordConfirm();
    D := EffectiveDbAdminPassword();
    DC := EffectiveDbAdminPasswordConfirm();

    if Length(A) = 0 then
    begin
      MsgBox('Admin-Passwort darf nicht leer sein.', mbError, MB_OK);
      Result := False;
      exit;
    end;

    if Length(AC) = 0 then
    begin
      MsgBox('Bitte das Admin-Passwort zur Kontrolle erneut eingeben.', mbError, MB_OK);
      Result := False;
      exit;
    end;

    if A <> AC then
    begin
      MsgBox(
        'Die beiden Eingaben fuer das Admin-Passwort stimmen nicht ueberein.' + #13#10 +
        'Bitte geben Sie das Passwort erneut ein.',
        mbError, MB_OK
      );
      Result := False;
      exit;
    end;

    if Length(D) = 0 then
    begin
      MsgBox('DB-Admin-Passwort darf nicht leer sein.', mbError, MB_OK);
      Result := False;
      exit;
    end;

    if Length(DC) = 0 then
    begin
      MsgBox('Bitte das DB-Admin-Passwort zur Kontrolle erneut eingeben.', mbError, MB_OK);
      Result := False;
      exit;
    end;

    if D <> DC then
    begin
      MsgBox(
        'Die beiden Eingaben fuer das DB-Admin-Passwort stimmen nicht ueberein.' + #13#10 +
        'Bitte geben Sie das Passwort erneut ein.',
        mbError, MB_OK
      );
      Result := False;
      exit;
    end;
  end;
end;

procedure ClearInstallSecretsEnv;
begin
  SetEnvironmentVariable('MANIFEST_INSTALL_LICENSE_KEY', '');
  SetEnvironmentVariable('MANIFEST_INSTALL_ADMIN_PASSWORD', '');
  SetEnvironmentVariable('MANIFEST_INSTALL_ADMIN_PASSWORD_CONFIRM', '');
  SetEnvironmentVariable('MANIFEST_INSTALL_DB_ADMIN_PASSWORD', '');
  SetEnvironmentVariable('MANIFEST_INSTALL_DB_ADMIN_PASSWORD_CONFIRM', '');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  L, A, AC, D, DC: String;
  tempRoot, pythonExe, scriptPath, errorPath, paramsLine, oldPythonHome, oldPythonPath: String;
  errorText: AnsiString;
  resultCode: Integer;
  execOk: Boolean;
begin
  PreparationInfoLabel.Caption :=
    'MANIFeST OU wird fuer die Installation vorbereitet.' #13#10 +
    'Die Installation prueft Lizenz und Laufzeitkonfiguration.' #13#10 +
    'Dieser Vorgang kann einen Moment dauern - bitte warten Sie.';
  WizardForm.Update;
  Result := '';
  if not FileExists(ProgramDataSecretsPath('')) then
  begin
    if AlternateConfigurationExists() then
    begin
      Result := 'Eine bestehende Konfiguration liegt nicht im ProgramData-Standardpfad. ' +
        'Das Upgrade wird zum Schutz der bisherigen Daten abgebrochen. ' +
        'Bitte den bisherigen Datenpfad vollstaendig sichern und die Migration mit dem Administrator planen.';
      exit;
    end;
    L := EffectiveLicenseKey();
    A := EffectiveAdminPassword();
    AC := EffectiveAdminPasswordConfirm();
    D := EffectiveDbAdminPassword();
    DC := EffectiveDbAdminPasswordConfirm();

    if L = '' then
    begin
      Result := 'Lizenzschluessel fehlt.';
      exit;
    end;

    if Length(A) = 0 then
    begin
      Result := 'Admin-Passwort darf nicht leer sein.';
      exit;
    end;

    if A <> AC then
    begin
      Result := 'Die beiden Eingaben fuer das Admin-Passwort stimmen nicht ueberein.';
      exit;
    end;

    if Length(D) = 0 then
    begin
      Result := 'DB-Admin-Passwort darf nicht leer sein.';
      exit;
    end;

    if D <> DC then
    begin
      Result := 'Die beiden Eingaben fuer das DB-Admin-Passwort stimmen nicht ueberein.';
      exit;
    end;
  end;

  PreparationInfoLabel.Caption := 'Erforderliche Pruefdateien werden bereitgestellt – bitte warten …';
  WizardForm.Update;
  try
    ExtractTemporaryFiles('{app}\runtime\python\*');
    ExtractTemporaryFiles('{app}\app\*');
    ExtractTemporaryFiles('{app}\tools\license\*');
  except
    Result := 'Installationsdateien fuer die Runtime-Pruefung konnten nicht entpackt werden: ' + GetExceptionMessage;
    exit;
  end;

  PreparationInfoLabel.Caption := 'Lizenz und Laufzeitkonfiguration werden geprueft …';
  WizardForm.Update;

  tempRoot := ExpandConstant('{tmp}') + '\{app}';
  pythonExe := tempRoot + '\runtime\python\python.exe';
  scriptPath := tempRoot + '\tools\license\provision_runtime_secrets.py';
  errorPath := ExpandConstant('{tmp}\runtime-provision-error.txt');
  oldPythonHome := GetEnv('PYTHONHOME');
  oldPythonPath := GetEnv('PYTHONPATH');

  { Secrets travel via environment variables, not command-line arguments,
    so they are not visible in process listings of other local admins. }
  if not (SetEnvironmentVariable('MANIFEST_INSTALL_LICENSE_KEY', EffectiveLicenseKey()) and
    SetEnvironmentVariable('MANIFEST_INSTALL_ADMIN_PASSWORD', EffectiveAdminPassword()) and
    SetEnvironmentVariable('MANIFEST_INSTALL_ADMIN_PASSWORD_CONFIRM', EffectiveAdminPasswordConfirm()) and
    SetEnvironmentVariable('MANIFEST_INSTALL_DB_ADMIN_PASSWORD', EffectiveDbAdminPassword()) and
    SetEnvironmentVariable('MANIFEST_INSTALL_DB_ADMIN_PASSWORD_CONFIRM', EffectiveDbAdminPasswordConfirm()) and
    SetEnvironmentVariable('PYTHONHOME', tempRoot + '\runtime\python') and
    SetEnvironmentVariable('PYTHONPATH', tempRoot)) then
  begin
    ClearInstallSecretsEnv;
    SetEnvironmentVariable('PYTHONHOME', oldPythonHome);
    SetEnvironmentVariable('PYTHONPATH', oldPythonPath);
    Result := 'Installationsdaten konnten nicht an die Runtime-Pruefung uebergeben werden.';
    exit;
  end;
  paramsLine := '-s -B "' + scriptPath + '" --secrets-path "' + ProgramDataSecretsPath('') +
    '" --error-file "' + errorPath + '"';
  PreparationInfoLabel.Caption := 'Installationsdaten werden geprueft und gespeichert …';
  WizardForm.Update;
  try
    execOk := Exec(pythonExe, paramsLine, tempRoot, SW_HIDE, ewWaitUntilTerminated, resultCode);
  finally
    ClearInstallSecretsEnv;
    SetEnvironmentVariable('PYTHONHOME', oldPythonHome);
    SetEnvironmentVariable('PYTHONPATH', oldPythonPath);
  end;

  if not execOk then
  begin
    Result := 'Die Runtime-Pruefung konnte nicht gestartet werden. Die Installation wurde nicht begonnen.';
    exit;
  end;
  if resultCode <> 0 then
  begin
    Result := 'Die Runtime-Pruefung ist fehlgeschlagen (Code ' + IntToStr(resultCode) + ').';
    if LoadStringFromFile(errorPath, errorText) then
      Result := Result + #13#10 + UTF8Decode(errorText);
    Result := Result + #13#10 +
      'Bitte eine gueltige Konfiguration aus einer Sicherung wiederherstellen oder den Administrator kontaktieren.';
    exit;
  end;
  if not FileExists(ProgramDataSecretsPath('')) then
  begin
    Result := 'Die Runtime-Konfiguration wurde nicht erzeugt. Die Installation wurde nicht begonnen.';
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  dataRoot: String;
  shouldDelete: Boolean;
begin
  if CurUninstallStep <> usUninstall then
    exit;

  dataRoot := ProgramDataRoot();
  if not DirExists(dataRoot) then
    exit;

  shouldDelete := False;
  if ParamValue('CLEANPROGRAMDATA') = '1' then
  begin
    shouldDelete := True;
  end
  else if UninstallSilent then
  begin
    shouldDelete := False;
  end
  else
  begin
    if MsgBox(
      'Sollen ProgramData-Dateien geloescht werden?' + #13#10 +
      dataRoot + #13#10 +
      '(Nein = Lizenz/Backups/Config behalten)',
      mbConfirmation,
      MB_YESNO
    ) = IDYES then
    begin
      shouldDelete := True;
    end;
  end;

  if shouldDelete then
  begin
    DelTree(dataRoot, True, True, True);
  end;
end;
