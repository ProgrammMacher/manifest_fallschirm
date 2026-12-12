Option Explicit

Dim shell, fso, scriptDir, entryPy, entryPyc, startBat
Dim runtimeHome, activePythonw, configuredRuntimeHome
Dim entry, secretsPath, programData, installedSecretsPath

Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
Randomize
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)

entryPy = scriptDir & "\manifest_launcher.py"
entryPyc = scriptDir & "\manifest_launcher.pyc"
startBat = scriptDir & "\start_manifest_prod.bat"

entry = entryPy
If fso.FileExists(entryPyc) Then
	entry = entryPyc
End If

runtimeHome = scriptDir
configuredRuntimeHome = Trim(shell.Environment("Process").Item("MANIFEST_RUNTIME_HOME"))
programData = shell.ExpandEnvironmentStrings("%PROGRAMDATA%")
If Trim(programData) = "" Then
	programData = "C:\ProgramData"
End If
installedSecretsPath = programData & "\ManifestFallschirm\secrets\auth_config.json"

If fso.FileExists(installedSecretsPath) Then
	runtimeHome = programData & "\ManifestFallschirm"
	shell.Environment("Process").Item("MANIFEST_SECRETS_PATH") = installedSecretsPath
	secretsPath = installedSecretsPath
Else
	secretsPath = GetDefaultSecretsPath()
	shell.Environment("Process").Item("MANIFEST_SECRETS_PATH") = secretsPath
End If
If configuredRuntimeHome <> "" Then
	runtimeHome = configuredRuntimeHome
End If
shell.Environment("Process").Item("MANIFEST_RUNTIME_HOME") = runtimeHome

' Die mitgelieferte Runtime enthaelt bereits alle Abhaengigkeiten; es wird
' absichtlich keine venv unter Program Files angelegt oder benoetigt.
activePythonw = scriptDir & "\runtime\python\pythonw.exe"
If Not fso.FileExists(activePythonw) Then
	MsgBox "Die mitgelieferte Python-Runtime fehlt: " & activePythonw & vbCrLf & "Bitte MANIFeST OU neu installieren.", 16, "MANIFeST OU"
	Set shell = Nothing
	Set fso = Nothing
	WScript.Quit 1
End If

If Not fso.FileExists(secretsPath) Then
	If fso.FileExists(startBat) Then
		' Einmaliger Fallback mit sichtbarer Konsole fuer Lizenz-/Secrets-Einrichtung.
		shell.Run "cmd /c """ & startBat & """", 1, False
		Set shell = Nothing
		Set fso = Nothing
		WScript.Quit 0
	Else
		MsgBox "Secrets-Datei fehlt: " & secretsPath & vbCrLf & "Bitte start_manifest_prod.bat ausfuehren.", 16, "MANIFeST OU"
		Set shell = Nothing
		Set fso = Nothing
		WScript.Quit 1
	End If
End If

' Startmeldung (HTA ueber mshta.exe) VOR dem Launcher starten:
' Der Benutzer erhaelt dadurch sofort eine Rueckmeldung, waehrend
' Python-/Waitress-Start und Lizenzpruefung noch laufen.
LaunchSplash

shell.Run """" & activePythonw & """ """ & entry & """", 0, False
Set shell = Nothing
Set fso = Nothing

Function GetDefaultSecretsPath()
	GetDefaultSecretsPath = scriptDir & "\data\secrets\auth_config.json"
End Function

' Startet splash.hta ueber mshta.exe und uebergibt den Pfad der Signaldatei
' in %TEMP%. Der Launcher schreibt diese Datei, sobald der Server bereit ist;
' die HTA schliesst sich dann selbst (fruehestens nach 4 s, spaetestens 40 s).
Sub LaunchSplash()
	Dim splashPath, splashSignal, splashToken, tempDir
	splashPath = scriptDir & "\splash.hta"
	If Not fso.FileExists(splashPath) Then
		Exit Sub
	End If
	tempDir = shell.ExpandEnvironmentStrings("%TEMP%")
	If Trim(tempDir) = "" Then
		Exit Sub
	End If
	splashToken = NewSplashToken()
	splashSignal = tempDir & "\manifest_ou_splash_" & splashToken & ".ready"
	shell.Environment("Process").Item("MANIFEST_SPLASH_TOKEN") = splashToken
	shell.Environment("Process").Item("MANIFEST_SPLASH_SIGNAL") = splashSignal
	If fso.FileExists(splashSignal) Then
		On Error Resume Next
		fso.DeleteFile splashSignal, True
		On Error GoTo 0
	End If
	shell.Run "mshta.exe """ & splashPath & """", 1, False
End Sub

' Eindeutiges Token pro Start: Die Signaldatei kann so nicht aus einem
' vorherigen Start stammen (kein Loeschen/Abwarten von Altlasten noetig).
Function NewSplashToken()
	Dim raw, index, cleaned, character
	raw = CStr(Timer) & CStr(Int(Rnd() * 100000))
	cleaned = ""
	For index = 1 To Len(raw)
		character = Mid(raw, index, 1)
		If InStr("0123456789", character) > 0 Then
			cleaned = cleaned & character
		End If
	Next
	If cleaned = "" Then
		cleaned = "0"
	End If
	NewSplashToken = cleaned
End Function
