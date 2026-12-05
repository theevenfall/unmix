; UnMIX's Windows installer (Inno Setup 6.7). Built by scripts.build_installer, which
; stages the app, uv and ffmpeg and passes AppName, AppVersion, Stage, Work, Out and
; Icon: run that, not this file. Details: docs/installers.md.
;
; Per user, no administrator: everything goes into %LOCALAPPDATA%\Programs\UnMIX, the
; Python uv downloads and its cache included, so uninstalling leaves nothing of it
; behind. The library (songs, settings) lives in the user's cache folder and stays.

#ifndef AppName
  #error Run scripts.build_installer: it defines AppName, AppVersion, Stage, Work, Out, Icon
#endif

#define Launch "run --frozen --no-dev run_web.pyw"

[Setup]
; Never change AppId: it is how an update finds the installed copy.
AppId={{6F0D3B6E-8E4A-4C21-9A57-2E1B7C5D9F10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=The Evenfall
AppPublisherURL=https://github.com/theevenfall/unmix
AppSupportURL=https://github.com/theevenfall/unmix/issues
DefaultDirName={localappdata}\Programs\{#AppName}
; The folder is fixed: uninstalling deletes it whole, so it must be ours alone.
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Out}
OutputBaseFilename={#AppName}-{#AppVersion}-setup
SetupIconFile={#Stage}\{#Icon}
UninstallDisplayIcon={app}\{#Icon}
UninstallDisplayName={#AppName}
WizardStyle=modern dark
WizardImageFile={#Work}\wizard.png
WizardSmallImageFile={#Work}\wizard-small.png
WizardImageStretch=no
WizardImageBackColor=#14161a
Compression=lzma2/ultra64
SolidCompression=yes
; RedirectionGuard keeps an elevated Setup from following a user's junctions; this one
; runs as the user (no privilege to escalate), and uv makes junctions in its Python
; folder that the guard then refuses (error 448).
RedirectionGuard=no
; The app's own server keeps files open: Setup stops it itself (StopRunningCopy).
CloseApplications=no
ShowLanguageDialog=auto

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
es.SyncTitle=Descargando los componentes
es.SyncText=UnMIX baja Python y sus bibliotecas de separación (unos 3 GB). Puede tardar varios minutos: no cierres esta ventana.
es.SyncFailed=No se pudieron descargar los componentes de UnMIX. Revisá la conexión a Internet.%n%nEl detalle está en:%n%1
es.Launch=Abrir UnMIX
es.DeleteLibrary=¿Borrar también tu biblioteca de UnMIX (las canciones separadas, sus ajustes y las copias de seguridad)?%n%nSi pensás volver a instalarlo, elegí No y la vas a encontrar como estaba.
en.SyncTitle=Downloading the components
en.SyncText=UnMIX is getting Python and its separation libraries (about 3 GB). It can take several minutes: don't close this window.
en.SyncFailed=UnMIX's components could not be downloaded. Check the Internet connection.%n%nThe details are in:%n%1
en.Launch=Open UnMIX
en.DeleteLibrary=Delete your UnMIX library too (the separated songs, their settings and the backups)?%n%nIf you plan to install it again, choose No and you'll find it as it was.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; An update brings the whole code again: nothing the new version dropped stays.
Type: filesandordirs; Name: "{app}\src"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\uv\uvw.exe"; Parameters: "{#Launch}"; WorkingDir: "{app}"; IconFilename: "{app}\{#Icon}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\uv\uvw.exe"; Parameters: "{#Launch}"; WorkingDir: "{app}"; IconFilename: "{app}\{#Icon}"; Tasks: desktopicon

[Run]
Filename: "{app}\uv\uvw.exe"; Parameters: "{#Launch}"; WorkingDir: "{app}"; Description: "{cm:Launch}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; What uv and Python wrote after installing: the environment, Python, uv's cache.
Type: filesandordirs; Name: "{app}"

[Code]
var
  SyncPage: TOutputMarqueeProgressWizardPage;
  SyncLog: String;
  SyncFailed: Boolean;

{ Ends UnMIX's processes run from this folder (its server, a separation), so their
  files can be replaced or deleted. }
procedure StopRunningCopy();
var
  Folder: String;
  Code: Integer;
begin
  Folder := ExpandConstant('{app}');
  StringChangeEx(Folder, '''', '''''', True);
  Exec('powershell.exe', '-NoProfile -NonInteractive -Command "Get-Process | ' +
    'Where-Object { $_.Path -and $_.Path.StartsWith(''' + Folder + '\'', ' +
    '[StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningCopy();
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  StopRunningCopy();
  Result := True;
end;

function SetEnvironmentVariable(Name, Value: String): BOOL;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

procedure SyncOutput(const S: String; const Error, FirstLine: Boolean);
begin
  SaveStringToFile(SyncLog, S + #13#10, True);
  if Trim(S) <> '' then
    SyncPage.Msg2Label.Caption := Trim(S);
end;

{ uv sync: Python and the locked packages. Shows uv's lines as they come. }
function SyncComponents(): Boolean;
var
  Code: Integer;
begin
  SyncLog := ExpandConstant('{app}\install.log');
  SaveStringToFile(SyncLog, '', False);
  { For this sync only: Python and uv's cache inside the app's folder (uninstalling
    takes them along), and only a Python uv installs itself, never one found on the
    machine. The environment remembers where its Python is: later starts need none of
    it. Not a uv.toml: one beside pyproject.toml hides its [tool.uv] (the CUDA index). }
  SetEnvironmentVariable('UV_PYTHON_INSTALL_DIR', ExpandConstant('{app}\.uv\python'));
  SetEnvironmentVariable('UV_CACHE_DIR', ExpandConstant('{app}\.uv\cache'));
  SetEnvironmentVariable('UV_PYTHON_PREFERENCE', 'only-managed');
  SyncPage.Show;
  try
    SyncPage.Animate;
    Result := ExecAndLogOutput(ExpandConstant('{app}\uv\uv.exe'),
      'sync --frozen --no-dev --no-progress', ExpandConstant('{app}'), SW_HIDE,
      ewWaitUntilTerminated, Code, @SyncOutput) and (Code = 0);
  finally
    SyncPage.Hide;
  end;
end;

procedure InitializeWizard();
begin
  SyncPage := CreateOutputMarqueeProgressPage(CustomMessage('SyncTitle'),
    CustomMessage('SyncText'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    repeat
      SyncFailed := not SyncComponents();
    until not SyncFailed or (SuppressibleMsgBox(
      FmtMessage(CustomMessage('SyncFailed'), [SyncLog]),
      mbError, MB_RETRYCANCEL, IDCANCEL) <> IDRETRY);
  end;
end;

{ The library (paths.work_dir(): songs, settings, backups, logs) lives apart, in
  %LOCALAPPDATA%\unmix: it goes only when the user says so, No being the default.
  A silent uninstall keeps it. }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent and
     (MsgBox(CustomMessage('DeleteLibrary'), mbConfirmation,
       MB_YESNO or MB_DEFBUTTON2) = IDYES) then
    DelTree(ExpandConstant('{localappdata}\unmix'), True, True, True);
end;

{ A silent install (the CI's) must not end well without its components. }
function GetCustomSetupExitCode(): Integer;
begin
  if SyncFailed then
    Result := 10
  else
    Result := 0;
end;
