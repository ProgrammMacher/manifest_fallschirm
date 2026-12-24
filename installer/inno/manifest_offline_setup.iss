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
AppVerName={#MyAppName} {#MyAppVersion}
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
WizardImageBackColor=#F5F6FA
WizardSmallImageFile=manifest_wizard_small.png
WizardSmallImageBackColor=#F5F6FA
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile={#StageDir}\app\static\img\manifest_ou.ico
UninstallDisplayIcon={app}\app\static\img\manifest_ou.ico

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Messages]
WelcomeLabel1=Willkommen bei [name]
WelcomeLabel2=Dieser Assistent installiert [name/ver] auf Ihrem Computer.%n%nBitte beenden Sie andere Anwendungen, bevor Sie fortfahren.
PreparingDesc=Die Installation von [name/ver] wird vorbereitet. Bitte warten Sie.
InstallingLabel=[name/ver] wird installiert. Bitte warten Sie, während Dateien aktualisiert werden.
FinishedHeadingLabel=Installation von [name] abgeschlossen
FinishedLabel=[name/ver] wurde erfolgreich installiert. Sie können die Anwendung jetzt starten.
ClickFinish=Klicken Sie auf "Fertigstellen", um den Assistenten zu beenden.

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
const
  { TColor uses BGR: #D60000, #1F1F1F, #505050, #F5F6FA and #D2D6DC. }
  COLOR_BRAND_RED = $000000D6;
  COLOR_TEXT_DARK = $001F1F1F;
  COLOR_TEXT_MUTED = $00505050;
  COLOR_SURFACE_LIGHT = $00FAF6F5;
  COLOR_BORDER_LIGHT = $00DCD6D2;
  COLOR_SIDEBAR_INACTIVE = $00B4B4B4;

var
  LicensePage: TInputQueryWizardPage;
  PasswordPage: TInputQueryWizardPage;
  PasswordFrames: array[0..3] of TPanel;
  SidebarPanel, SidebarAccentPanel, SidebarPhaseMarkerPanel: TPanel;
  SidebarBrandLabel, SidebarSectionLabel: TNewStaticText;
  SidebarPhasePreparationLabel, SidebarPhaseInstallationLabel: TNewStaticText;
  SidebarPhaseFinishLabel: TNewStaticText;
  PreparationStatusPanel, PreparationAccentPanel: TPanel;
  SidebarWidth: Integer;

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
      PasswordFrames[I].Color := COLOR_BRAND_RED;
end;

procedure PasswordEditExit(Sender: TObject);
var
  I: Integer;
begin
  for I := 0 to 3 do
    if Sender = PasswordPage.Edits[I] then
      PasswordFrames[I].Color := COLOR_BORDER_LIGHT;
end;

function CreateSidebarLabel(const ACaption: String; ATop, AFontSize: Integer;
  ABold: Boolean): TNewStaticText;
var
  L: TNewStaticText;
begin
  L := TNewStaticText.Create(SidebarPanel);
  L.Parent := SidebarPanel;
  L.Left := ScaleX(16);
  L.Top := ATop;
  L.Width := SidebarWidth - ScaleX(32);
  L.Anchors := [akLeft, akTop, akRight];
  L.AutoSize := False;
  L.WordWrap := True;
  L.Color := clBlack;
  L.Font.Name := 'Segoe UI';
  L.Font.Size := AFontSize;
  L.Font.Color := clWhite;
  if ABold then
    L.Font.Style := [fsBold]
  else
    L.Font.Style := [];
  L.Caption := ACaption;
  WizardForm.AdjustLabelHeight(L);
  Result := L;
end;

procedure UpdateInstallPhase(const PageID: Integer);
var
  ActiveLabel: TNewStaticText;
begin
  if not Assigned(SidebarPhaseMarkerPanel) then
    exit;

  SidebarPhasePreparationLabel.Font.Color := COLOR_SIDEBAR_INACTIVE;
  SidebarPhasePreparationLabel.Font.Style := [];
  SidebarPhaseInstallationLabel.Font.Color := COLOR_SIDEBAR_INACTIVE;
  SidebarPhaseInstallationLabel.Font.Style := [];
  SidebarPhaseFinishLabel.Font.Color := COLOR_SIDEBAR_INACTIVE;
  SidebarPhaseFinishLabel.Font.Style := [];

  if PageID = wpInstalling then
    ActiveLabel := SidebarPhaseInstallationLabel
  else if PageID = wpFinished then
    ActiveLabel := SidebarPhaseFinishLabel
  else
    ActiveLabel := SidebarPhasePreparationLabel;

  ActiveLabel.Font.Color := clWhite;
  ActiveLabel.Font.Style := [fsBold];
  SidebarPhaseMarkerPanel.Top := ActiveLabel.Top;
  SidebarPhaseMarkerPanel.Height := ActiveLabel.Height;
  SidebarPhaseMarkerPanel.Visible := True;
end;

procedure CreateSidebar;
var
  OriginalWidth, PhaseTop: Integer;
begin
  OriginalWidth := WizardForm.ClientWidth;
  SidebarWidth := (OriginalWidth * 25) div 100;

  { Keep the existing content width and add a separate left column. }
  WizardForm.OuterNotebook.Anchors := [akLeft, akTop, akBottom];
  WizardForm.ClientWidth := OriginalWidth + SidebarWidth;
  WizardForm.OuterNotebook.Left := SidebarWidth;

  WizardForm.MainPanel.Color := COLOR_SURFACE_LIGHT;
  WizardForm.WelcomePage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.InnerPage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.ReadyPage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.SelectDirPage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.SelectTasksPage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.PreparingPage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.InstallingPage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.InfoAfterPage.Color := COLOR_SURFACE_LIGHT;
  WizardForm.FinishedPage.Color := COLOR_SURFACE_LIGHT;

  SidebarPanel := TPanel.Create(WizardForm);
  SidebarPanel.Parent := WizardForm;
  SidebarPanel.BevelOuter := bvNone;
  SidebarPanel.StyleElements := [];
  SidebarPanel.Color := clBlack;
  SidebarPanel.Anchors := [akLeft, akTop, akBottom];
  SidebarPanel.SetBounds(0, 0, SidebarWidth, WizardForm.ClientHeight);
  SidebarPanel.SendToBack;

  SidebarAccentPanel := TPanel.Create(SidebarPanel);
  SidebarAccentPanel.Parent := SidebarPanel;
  SidebarAccentPanel.BevelOuter := bvNone;
  SidebarAccentPanel.StyleElements := [];
  SidebarAccentPanel.Color := COLOR_BRAND_RED;
  SidebarAccentPanel.Anchors := [akTop, akRight, akBottom];
  SidebarAccentPanel.SetBounds(SidebarWidth - ScaleX(4), 0,
    ScaleX(4), SidebarPanel.ClientHeight);

  SidebarBrandLabel := CreateSidebarLabel('MANIFeST OU', ScaleY(24),
    WizardForm.PageNameLabel.Font.Size + 4, True);
  SidebarSectionLabel := CreateSidebarLabel('INSTALLATION',
    SidebarBrandLabel.Top + SidebarBrandLabel.Height + ScaleY(12),
    WizardForm.PageDescriptionLabel.Font.Size, True);

  PhaseTop := SidebarSectionLabel.Top + SidebarSectionLabel.Height + ScaleY(28);
  SidebarPhasePreparationLabel := CreateSidebarLabel('Vorbereitung', PhaseTop,
    WizardForm.PageDescriptionLabel.Font.Size, False);
  SidebarPhaseInstallationLabel := CreateSidebarLabel('Installation',
    SidebarPhasePreparationLabel.Top + SidebarPhasePreparationLabel.Height + ScaleY(12),
    WizardForm.PageDescriptionLabel.Font.Size, False);
  SidebarPhaseFinishLabel := CreateSidebarLabel('Abschluss',
    SidebarPhaseInstallationLabel.Top + SidebarPhaseInstallationLabel.Height + ScaleY(12),
    WizardForm.PageDescriptionLabel.Font.Size, False);

  SidebarPhaseMarkerPanel := TPanel.Create(SidebarPanel);
  SidebarPhaseMarkerPanel.Parent := SidebarPanel;
  SidebarPhaseMarkerPanel.BevelOuter := bvNone;
  SidebarPhaseMarkerPanel.StyleElements := [];
  SidebarPhaseMarkerPanel.Color := COLOR_BRAND_RED;
  SidebarPhaseMarkerPanel.Anchors := [akLeft, akTop];
  SidebarPhaseMarkerPanel.SetBounds(0, SidebarPhasePreparationLabel.Top,
    ScaleX(4), SidebarPhasePreparationLabel.Height);

  WizardForm.BeveledLabel.Enabled := True;
  WizardForm.BeveledLabel.Color := clBlack;
  WizardForm.BeveledLabel.Font.Color := clWhite;
  WizardForm.BeveledLabel.Left := ScaleX(16);
  WizardForm.BeveledLabel.Width := SidebarWidth - ScaleX(32);
  WizardForm.BeveledLabel.AutoSize := False;
  WizardForm.BeveledLabel.WordWrap := True;
  WizardForm.AdjustLabelHeight(WizardForm.BeveledLabel);
  WizardForm.BeveledLabel.Top := WizardForm.ClientHeight -
    WizardForm.BeveledLabel.Height - ScaleY(12);
end;

procedure CreatePreparationStatusArea;
begin
  PreparationStatusPanel := TPanel.Create(WizardForm.PreparingPage);
  PreparationStatusPanel.Parent := WizardForm.PreparingPage;
  PreparationStatusPanel.BevelOuter := bvNone;
  PreparationStatusPanel.StyleElements := [];
  PreparationStatusPanel.Color := clWindow;
  PreparationStatusPanel.Anchors := [akLeft, akTop, akRight, akBottom];
  PreparationStatusPanel.SetBounds(0, 0, WizardForm.PreparingPage.ClientWidth,
    WizardForm.PreparingPage.ClientHeight);
  PreparationStatusPanel.SendToBack;

  PreparationAccentPanel := TPanel.Create(WizardForm.PreparingPage);
  PreparationAccentPanel.Parent := WizardForm.PreparingPage;
  PreparationAccentPanel.BevelOuter := bvNone;
  PreparationAccentPanel.StyleElements := [];
  PreparationAccentPanel.Color := COLOR_BRAND_RED;
  PreparationAccentPanel.Anchors := [akLeft, akTop, akBottom];
  PreparationAccentPanel.SetBounds(0, 0, ScaleX(4),
    WizardForm.PreparingPage.ClientHeight);

  WizardForm.PreparingErrorBitmapImage.Left := ScaleX(4);
  WizardForm.PreparingLabel.Left := ScaleX(24);
  WizardForm.PreparingLabel.Top := ScaleY(12);
  WizardForm.PreparingLabel.Width := WizardForm.PreparingPage.ClientWidth - ScaleX(48);
  WizardForm.PreparingLabel.Font.Size := WizardForm.PageDescriptionLabel.Font.Size + 1;
  WizardForm.PreparingLabel.Font.Color := COLOR_TEXT_DARK;
  WizardForm.AdjustLabelHeight(WizardForm.PreparingLabel);
end;

procedure CreateCorporateLayout;
begin
  CreateSidebar;
  CreatePreparationStatusArea;
  UpdateInstallPhase(WizardForm.CurPageID);
end;

procedure InitializeWizard;
var
  HintHeaderLabel, HintBodyLabel: TNewStaticText;
  RowHeight, RowTop, FrameWidth, I: Integer;
  HintTop: Integer;
begin
  WizardForm.Caption := 'MANIFeST OU {#MyAppVersion} – Installation';
  WizardForm.BeveledLabel.Caption := ' MANIFeST OU {#MyAppVersion} ';
  WizardForm.BeveledLabel.Font.Name := 'Segoe UI';
  WizardForm.BeveledLabel.Font.Color := COLOR_BRAND_RED;
  WizardForm.BeveledLabel.Font.Style := [fsBold];
  WizardForm.PageNameLabel.Font.Name := 'Segoe UI';
  WizardForm.PageNameLabel.Font.Color := COLOR_TEXT_DARK;
  WizardForm.PageNameLabel.Font.Style := [fsBold];
  WizardForm.PageDescriptionLabel.Font.Name := 'Segoe UI';
  WizardForm.PageDescriptionLabel.Font.Color := COLOR_TEXT_MUTED;
  WizardForm.PreparingLabel.Font.Name := 'Segoe UI';
  WizardForm.PreparingLabel.Font.Color := COLOR_TEXT_MUTED;
  WizardForm.StatusLabel.Font.Name := 'Segoe UI';
  WizardForm.StatusLabel.Font.Color := COLOR_TEXT_MUTED;

  LicensePage := CreateInputQueryPage(
    wpSelectDir,
    'Lizenzschluessel',
    'Bitte Lizenzschluessel eingeben',
    'Der Schluessel wird lokal gespeichert und bei jedem Start geprueft.'
  );
  LicensePage.Add('Lizenzschluessel:', False);
  LicensePage.Surface.Color := COLOR_SURFACE_LIGHT;
  LicensePage.PromptLabels[0].Font.Name := 'Segoe UI';
  LicensePage.PromptLabels[0].Font.Color := COLOR_TEXT_DARK;
  LicensePage.Edits[0].Font.Name := 'Segoe UI';
  LicensePage.Edits[0].Font.Color := COLOR_TEXT_DARK;
  LicensePage.Edits[0].Color := clWindow;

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
  PasswordPage.Surface.Color := COLOR_SURFACE_LIGHT;

  for I := 0 to 3 do
  begin
    PasswordPage.PromptLabels[I].Font.Name := 'Segoe UI';
    PasswordPage.PromptLabels[I].Font.Color := COLOR_TEXT_DARK;
    PasswordPage.PromptLabels[I].Font.Style := [fsBold];
    PasswordPage.Edits[I].Font.Name := 'Segoe UI';
    PasswordPage.Edits[I].Font.Color := COLOR_TEXT_DARK;
    PasswordPage.Edits[I].Color := clWindow;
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
    PasswordFrames[I].Color := COLOR_BORDER_LIGHT;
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
  HintHeaderLabel.Font.Name := 'Segoe UI';
  HintHeaderLabel.Font.Color := COLOR_BRAND_RED;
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
  HintBodyLabel.Font.Name := 'Segoe UI';
  HintBodyLabel.Font.Color := COLOR_TEXT_MUTED;
  HintBodyLabel.Font.Size := HintBodyLabel.Font.Size + 1;
  HintBodyLabel.Caption :=
    'Bitte beide Passwoerter sicher aufbewahren: Sie werden fuer administrative ' +
    'Funktionen benoetigt. Sie sind nur als Hash gespeichert und nicht anzeigbar. Bei Verlust ' +
    'ist eine erneute Runtime-Konfiguration erforderlich.';
  CreateCorporateLayout;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  UpdateInstallPhase(CurPageID);
  if CurPageID = wpReady then
  begin
    if FileExists(ProgramDataSecretsPath('')) then
      WizardForm.PageDescriptionLabel.Caption :=
        'Bestehende Installation wird aktualisiert. Daten, Lizenz und Sicherungen bleiben erhalten.'
    else
      WizardForm.PageDescriptionLabel.Caption :=
        'MANIFeST OU {#MyAppVersion} wird installiert. Prüfen Sie den Zielordner und klicken Sie auf Installieren.';
  end;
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

procedure SetPreparationStatus(const StatusText: String);
begin
  WizardForm.PreparingLabel.Caption := StatusText;
  WizardForm.PreparingLabel.WordWrap := True;
  WizardForm.PreparingLabel.Visible := True;
  WizardForm.AdjustLabelHeight(WizardForm.PreparingLabel);
  WizardForm.PreparingLabel.Update;
  WizardForm.Update;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  L, A, AC, D, DC: String;
  tempRoot, pythonExe, scriptPath, errorPath, paramsLine, oldPythonHome, oldPythonPath: String;
  errorText: AnsiString;
  resultCode: Integer;
  execOk: Boolean;
begin
  SetPreparationStatus(
    'MANIFeST OU wird für die Installation vorbereitet.' #13#10 +
    'Die Installation prüft Lizenz und Laufzeitkonfiguration.' #13#10 +
    'Dieser Vorgang kann einen Moment dauern – bitte warten Sie.');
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

  SetPreparationStatus('Erforderliche Prüfdateien werden bereitgestellt – bitte warten …');
  try
    ExtractTemporaryFiles('{app}\runtime\python\*');
    ExtractTemporaryFiles('{app}\app\*');
    ExtractTemporaryFiles('{app}\tools\license\*');
  except
    Result := 'Installationsdateien fuer die Runtime-Pruefung konnten nicht entpackt werden: ' + GetExceptionMessage;
    exit;
  end;

  SetPreparationStatus('Lizenz und Laufzeitkonfiguration werden geprüft …');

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
  SetPreparationStatus('Installationsdaten werden geprüft und gespeichert …');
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
