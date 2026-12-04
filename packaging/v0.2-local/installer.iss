#define AppVersion "0.3.3"
[Code]
function PortableMode: Boolean;
begin
  Result := ExpandConstant('{param:portable|0}') = '1';
end;

[Setup]
AppId={{536C28F7-AC48-4543-A0DE-918B0E87D7CB}
AppName=Music 工作台
AppVersion={#AppVersion}
AppPublisher=DSHwithdsh
DefaultDirName={code:InitialDir}
DefaultGroupName=Music 工作台
PrivilegesRequired=lowest
CreateUninstallRegKey=not PortableMode
UsePreviousAppDir=not PortableMode
DirExistsWarning=no
DisableDirPage=no
AllowNoIcons=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
DisableReadyPage=no
WizardStyle=modern
Compression=lzma2/normal
SolidCompression=yes
OutputDir=release
OutputBaseFilename=MusicWorkbench-{#AppVersion}-Setup-x64
SetupIconFile=payload\MusicWorkbench\app.ico
UninstallDisplayIcon={app}\MusicWorkbench.exe
CloseApplications=yes
RestartApplications=no
UninstallDisplayName=Music 工作台 {#AppVersion}
VersionInfoVersion={#AppVersion}.0
VersionInfoDescription=Music 工作台安装程序
InfoBeforeFile=安装提示.txt

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "setupservice"; Description: "安装完成后准备 WSL1 解密服务"; Flags: unchecked; Check: not PortableMode and not WizardSilent
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\service-tools"
Type: filesandordirs; Name: "{app}\source"
Type: files; Name: "{group}\Music 工作台 v*.lnk"; Check: not PortableMode
Type: files; Name: "{autodesktop}\Music 工作台 v*.lnk"; Check: not PortableMode

[Files]
Source: "payload\MusicWorkbench\*"; DestDir: "{app}"; Excludes: "account-cred.json,\config.yaml,\settings.json,\Music,\logs,\tag-backups,\service-runtime,\tools\amdl\GUI-downloader\_internal\src\core\config.yaml"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "payload\MusicWorkbench\tools\amdl\GUI-downloader\_internal\src\core\config.yaml"; DestDir: "{app}\tools\amdl\GUI-downloader\_internal\src\core"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{group}\Music 工作台"; Filename: "{app}\MusicWorkbench.exe"; WorkingDir: "{app}"; Check: not PortableMode
Name: "{group}\使用说明"; Filename: "{app}\使用说明.md"; Check: not PortableMode
Name: "{group}\卸载 Music 工作台"; Filename: "{uninstallexe}"; Check: not PortableMode
Name: "{autodesktop}\Music 工作台"; Filename: "{app}\MusicWorkbench.exe"; WorkingDir: "{app}"; Tasks: desktopicon; Check: not PortableMode

[Run]
Filename: "{app}\service-tools\ServiceManager.exe"; Parameters: "--setup --gui"; WorkingDir: "{app}"; Tasks: setupservice; Check: not PortableMode; Flags: nowait skipifsilent
Filename: "{app}\MusicWorkbench.exe"; Description: "启动 Music 工作台 v{#AppVersion}"; Flags: nowait postinstall skipifsilent

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{536C28F7-AC48-4543-A0DE-918B0E87D7CB}_is1';
var
  RegisteredDir, RegisteredVersion, LastTaskDir: String;

function InitializeSetup: Boolean;
begin
  RegQueryStringValue(HKCU, UninstallKey, 'InstallLocation', RegisteredDir);
  RegQueryStringValue(HKCU, UninstallKey, 'DisplayVersion', RegisteredVersion);
  Result := True;
end;

function InitialDir(Param: String): String;
begin
  Result := ExpandConstant('{localappdata}\Programs\MusicWorkbench');
  if not PortableMode and (RegisteredDir <> '') and DirExists(RegisteredDir) then
    Result := RemoveBackslashUnlessRoot(RegisteredDir);
end;

function TakePart(var S: String; Separator: String): String;
var
  P: Integer;
begin
  P := Pos(Separator, S);
  if P = 0 then begin
    Result := S;
    S := '';
  end else begin
    Result := Copy(S, 1, P - 1);
    Delete(S, 1, P);
  end;
end;

function Digits(S: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  if S = '' then Exit;
  for I := 1 to Length(S) do
    if (S[I] < '0') or (S[I] > '9') then Exit;
  Result := True;
end;

function CompareNumbers(A, B: String): Integer;
begin
  while Copy(A, 1, 1) = '0' do Delete(A, 1, 1);
  while Copy(B, 1, 1) = '0' do Delete(B, 1, 1);
  Result := Length(A) - Length(B);
  if Result = 0 then Result := CompareStr(A, B);
end;

function CompareVersionStrings(A, B: String): Integer;
var
  CoreA, CoreB, X, Y: String;
begin
  A := Trim(A);
  B := Trim(B);
  if Lowercase(Copy(A, 1, 1)) = 'v' then Delete(A, 1, 1);
  if Lowercase(Copy(B, 1, 1)) = 'v' then Delete(B, 1, 1);
  CoreA := TakePart(A, '+');
  CoreB := TakePart(B, '+');
  A := CoreA;
  B := CoreB;
  CoreA := TakePart(A, '-');
  CoreB := TakePart(B, '-');
  Result := 0;
  while (CoreA <> '') or (CoreB <> '') do begin
    X := TakePart(CoreA, '.');
    Y := TakePart(CoreB, '.');
    Result := CompareNumbers(X, Y);
    if Result <> 0 then Exit;
  end;
  if A = '' then begin
    if B <> '' then Result := 1;
    Exit;
  end;
  if B = '' then begin Result := -1; Exit; end;
  while (A <> '') and (B <> '') do begin
    X := TakePart(A, '.');
    Y := TakePart(B, '.');
    if Digits(X) and Digits(Y) then Result := CompareNumbers(X, Y)
    else if Digits(X) then Result := -1
    else if Digits(Y) then Result := 1
    else Result := CompareStr(X, Y);
    if Result <> 0 then Exit;
  end;
  if A <> '' then Result := 1 else if B <> '' then Result := -1;
end;

function InstallMode(TargetDir: String; var DetectedVer: String): String;
var
  Dir, Marker: String;
  Raw: AnsiString;
  MatchesRegistry, HasExe: Boolean;
begin
  Dir := AddBackslash(TargetDir);
  MatchesRegistry := (RegisteredDir <> '') and
    (CompareText(Dir, AddBackslash(RegisteredDir)) = 0);
  Marker := Dir + '.music-workbench-installer';
  HasExe := FileExists(Dir + 'MusicWorkbench.exe');
  DetectedVer := '';
  if LoadStringFromFile(Marker, Raw) then DetectedVer := Trim(String(Raw));
  if (DetectedVer = '') and MatchesRegistry then DetectedVer := Trim(RegisteredVersion);
  if DetectedVer <> '' then begin
    Result := 'update';
    if CompareVersionStrings(DetectedVer, '{#AppVersion}') > 0 then Result := 'downgrade';
  end else if HasExe or MatchesRegistry or FileExists(Marker) or
      FileExists(Dir + 'settings.json') or FileExists(Dir + 'service-runtime\service.json') then begin
    Result := 'update';
    if HasExe then DetectedVer := 'portable';
  end else Result := 'fresh';
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  Mode, Ver: String;
begin
  Mode := InstallMode(WizardDirValue, Ver);
  if Ver = '' then Ver := '版本未知';
  if Mode = 'update' then
    Result := '检测到已安装版本（' + Ver + '），本次将执行无损更新到 v{#AppVersion}'
  else if Mode = 'downgrade' then
    Result := '检测到较新版本（' + Ver + '），本次将降级安装到 v{#AppVersion}'
  else Result := '全新安装 v{#AppVersion}';
  if Mode <> 'fresh' then Result := Result + NewLine +
    '保留 settings.json、config.yaml、Music、logs、tag-backups、service-runtime 及本地加密保存的登录信息。';
  Result := Result + NewLine + NewLine + MemoDirInfo;
  if MemoGroupInfo <> '' then Result := Result + NewLine + MemoGroupInfo;
  if MemoTasksInfo <> '' then Result := Result + NewLine + MemoTasksInfo;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Mode, Ver: String;
begin
  if (CurPageID <> wpSelectDir) and (CurPageID <> wpSelectTasks) and
     (CurPageID <> wpReady) then Exit;
  Mode := InstallMode(WizardDirValue, Ver);
  if CurPageID = wpSelectTasks then begin
    if (CompareText(LastTaskDir, WizardDirValue) <> 0) and (Mode = 'update') and
        FileExists(AddBackslash(WizardDirValue) + 'service-runtime\service.json') then
      WizardSelectTasks('!setupservice');
    LastTaskDir := WizardDirValue;
  end;
  if CurPageID = wpReady then begin
    if Mode = 'update' then WizardForm.NextButton.Caption := '立即更新'
    else if Mode = 'downgrade' then WizardForm.NextButton.Caption := '降级安装'
    else WizardForm.NextButton.Caption := '安装';
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Ver: String;
begin
  Result := True;
  if (CurPageID = wpReady) and not WizardSilent then
    if InstallMode(WizardDirValue, Ver) = 'downgrade' then
      Result := MsgBox('当前版本为 ' + Ver + '。确定降级到 v{#AppVersion}？',
                       mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Manager, Mode, DetectedVer, TargetDir: String;
  ExitCode: Integer;
begin
  Result := '';
  TargetDir := ExpandConstant('{app}');
  Mode := InstallMode(TargetDir, DetectedVer);
  Log(Format('InstallMode=%s DetectedVersion=%s TargetDir=%s', [Mode, DetectedVer, TargetDir]));
  if FileExists(ExpandConstant('{app}\apple_music_ui.py')) then
  begin
    Result := '此目录包含开发版源码。请选择安装版或便携版的程序目录，或选择新目录。';
    Exit;
  end;

  Manager := ExpandConstant('{app}\service-tools\ServiceManager.exe');
  if FileExists(Manager) then
  begin
    if Exec(Manager, '--stop', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ExitCode) then
      Log(Format('ServiceManager --stop exited with code %d.', [ExitCode]))
    else
      Log(Format('Could not launch ServiceManager --stop (error %d).', [ExitCode]));
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    if not SaveStringToFile(ExpandConstant('{app}\.music-workbench-installer'), '{#AppVersion}' + #10, False) then
      RaiseException('无法写入安装版本标记。');
end;
