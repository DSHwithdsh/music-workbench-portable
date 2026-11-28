#define AppVersion "0.2.1"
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
DefaultDirName={localappdata}\Programs\MusicWorkbench
DefaultGroupName=Music 工作台
PrivilegesRequired=lowest
CreateUninstallRegKey=not PortableMode
UsePreviousAppDir=not PortableMode
DirExistsWarning=no
DisableDirPage=auto
AllowNoIcons=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
DisableReadyPage=yes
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
VersionInfoVersion=0.2.1.0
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
Source: "payload\MusicWorkbench\*"; DestDir: "{app}"; Excludes: "\settings.json,\Music,\logs,\tag-backups,\service-runtime,\tools\amdl\GUI-downloader\_internal\src\core\config.yaml"; Flags: ignoreversion recursesubdirs createallsubdirs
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
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Manager: String;
  ExitCode: Integer;
begin
  Result := '';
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
