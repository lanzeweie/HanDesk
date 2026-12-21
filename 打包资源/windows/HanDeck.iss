; HanDeck 服务端 Windows 安装包（Inno Setup 6）
;
; 由 ..\windows-build.ps1 调用：
;   ISCC.exe /DAppVersion=1.0.0 /DAppVersion4=1.0.0.0 /DSourceDir=<stage> /DOutputDir=<packages> /DOutputBase=<name> HanDeck.iss
; 下面的 #ifndef 默认值只用于在这个目录里单独编译试跑。
;
; 安装布局与绿色包完全一致：程序文件散装在 {app} 下（不是单文件解压壳）。
;
; 编码：UTF-8（无 BOM）。Inno Setup 6.3 起 .iss 支持不带 BOM 的 UTF-8（6.3 之前会
; 按 ANSI/GBK 读，中文全变乱码——本文件用 6.7.3 编译）。保存时务必保持 UTF-8。

#define MyAppName "HanDeck"
#define MyAppExeName "HanDeckServer.exe"
#define MyAppPublisher "涵涵大王 (lanzeweie)"
#define MyAppContact "lanzeweie@foxmail.com"
#define MyAppURL "https://github.com/lanzeweie/HanDesk"

; 简体中文语言包是否随包编译。它同时决定快捷方式的显示名：
; 语言包缺失时安装器只有英文界面，快捷方式也跟着留在 HanDeck。
#define HasSimplifiedChinese FileExists(AddBackslash(SourcePath) + "languages\ChineseSimplified.isl")

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
; 安装包自身的文件版本必须四段，Inno 不接受三段。
#ifndef AppVersion4
  #define AppVersion4 "1.0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\win-x64\HanDeck"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist\packages"
#endif
#ifndef OutputBase
  #define OutputBase "HanDeck-" + AppVersion + "-win-x64-setup"
#endif

[Setup]
; AppId 标识同一个产品的升级链路，绝不要给别的软件复用。
AppId={{A7E3C41F-5D82-4B6A-9C13-8F2B7D05E946}
; 下面几个带 {cm:} 的都只是界面上的显示名（向导标题、控制面板卸载列表），
; 升级链路认的是上面的 AppId，安装路径走 DefaultDirName，都不受语言影响。
AppName={cm:AppDisplayName}
AppVersion={#AppVersion}
AppVerName={cm:AppDisplayName} {#AppVersion}
VersionInfoVersion={#AppVersion4}
AppPublisher={#MyAppPublisher}
AppContact={#MyAppContact}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
VersionInfoCompany={#MyAppPublisher}
; 版本资源是编译期写进 exe 的，吃不到运行期语言，这里显式写死；
; 不写的话 Inno 会因为 AppName 含常量而把它留空。
VersionInfoProductName={#MyAppName}
VersionInfoDescription={#MyAppName} Setup
VersionInfoCopyright=Copyright © 2026 涵涵大王
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={cm:AppDisplayName}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; 服务端是托盘常驻程序，per-user 安装就够，不需要 UAC；向导里仍可切成全员安装。
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBase}
SetupIconFile=..\..\server\assets\handeck.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 升级时先让 Restart Manager 帮忙关掉占着文件的旧实例。
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no
AllowNoIcons=yes

[Languages]
; 英文在前做兜底；简体中文系统会自动选中中文（ShowLanguageDialog=no 时按系统 UI 语言匹配）。
;
; 中文包是官方 istrans 页面下载后放在本目录 languages\ 下的（UTF-8 with BOM）。
; 不要改成 compiler:Languages\ChineseSimplified.isl —— Inno Setup 6.7.3 自带的
; Languages\ 目录里只有 29 个语言，**没有简体中文**，那样写会整包编译失败。
Name: "english"; MessagesFile: "compiler:Default.isl"
#if HasSimplifiedChinese
Name: "chinesesimplified"; MessagesFile: "languages\ChineseSimplified.isl"
#endif

[CustomMessages]
; 中文界面显示「涵涵轻控」，其余语言一律 HanDeck。这个值同时用于：
;   安装向导标题、控制面板卸载列表、开始菜单两条快捷方式、桌面快捷方式、完成页的启动勾选框。
; 程序组目录名和安装路径都是固定的 HanDeck，不跟语言走——它们是路径，变了就等于换了套产品。
; 不带语言前缀的行是所有语言的兜底值；chinesesimplified. 前缀只在简体中文界面生效。
AppDisplayName=HanDeck
#if HasSimplifiedChinese
chinesesimplified.AppDisplayName=涵涵轻控
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; 整个绿色包目录：exe + 散装 dll/pyd + assets\ + editor\static\ + 文档。
; 配对记录、自定指令、日志都在 %LOCALAPPDATA%\HanDeck，不在包里，升级和重装都不会覆盖。
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[UninstallDelete]
; 老版本把数据写在安装目录的 data\ 下（后来才迁到 %LOCALAPPDATA%）。
; 这些文件不是安装器放的，卸载器不会认领，必须显式清掉，否则整个 data\ 残留。
Type: filesandordirs; Name: "{app}\data"
; 安装目录本身也收掉：运行期生成的文件（日志转储、临时文件）安装器同样不认领，
; 只删「它放进去的那些」就会留下半空目录，下次重装还会弹「文件夹已存在」。
Type: filesandordirs; Name: "{app}"

[Icons]
; 快捷方式的显示名一律跟随界面语言（中文「涵涵轻控」），只有程序组目录名固定 HanDeck。
Name: "{group}\{cm:AppDisplayName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{cm:AppDisplayName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{cm:AppDisplayName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{cm:AppDisplayName}}"; Flags: nowait postinstall skipifsilent

[Code]
var
  RemoveData: Boolean;

{ 安装更新交给 Restart Manager。卸载时只关闭本安装目录对应的进程。 }
procedure CloseInstalledServer();
var
  Locator, Service, Items, Item: Variant;
  I: Integer;
  InstalledExe: String;
begin
  InstalledExe := ExpandConstant('{app}\{#MyAppExeName}');
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Service := Locator.ConnectServer('.', 'root\cimv2');
    Items := Service.ExecQuery('SELECT * FROM Win32_Process WHERE Name="{#MyAppExeName}"');
    for I := 0 to Items.Count - 1 do
    begin
      Item := Items.ItemIndex(I);
      if not VarIsNull(Item.ExecutablePath) then
        if CompareText(Item.ExecutablePath, InstalledExe) = 0 then
          Item.Terminate(0);
    end;
  except
    Log('Could not close the installed HanDeck process: ' + GetExceptionMessage);
  end;
end;

{ 快捷方式在中文界面叫「涵涵轻控」，但安装器只认得自己这次写下的文件名：
  旧版本留下的 HanDeck.lnk 没有对应条目，升级时不会被清理，开始菜单和桌面都会各多一个。
  这里等图标全部建好（ssPostInstall）后按旧名字删一遍。
  新名字仍是 HanDeck 时（非中文界面）直接退出，不做任何事。 }
procedure RemoveRenamedShortcuts();
var
  Folder, Desktop: String;
begin
  if CompareText(ExpandConstant('{cm:AppDisplayName}'), '{#MyAppName}') = 0 then
    Exit;

  { 开始菜单：旧的主快捷方式，以及旧的那条「卸载 HanDeck」。 }
  Folder := ExpandConstant('{group}');
  if Folder <> '' then
  begin
    Folder := AddBackslash(Folder);
    DeleteFile(Folder + '{#MyAppName}.lnk');
    DeleteFile(Folder + ExpandConstant('{cm:UninstallProgram,{#MyAppName}}') + '.lnk');
  end;

  { 桌面：不论这次有没有勾选桌面图标，旧名字那个都该走——勾了有新的顶上，没勾正好清掉。 }
  Desktop := ExpandConstant('{autodesktop}');
  if Desktop <> '' then
    DeleteFile(AddBackslash(Desktop) + '{#MyAppName}.lnk');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    RemoveRenamedShortcuts();
end;

{ 卸载前的询问：默认「否」，也就是默认保留个人数据，重装后还能接着用。
  Inno 的卸载器没有安装向导那种自定义页（CreateCustomPage 只在安装器里存在，
  在卸载器里调用会抛 Type Mismatch），所以这个选项用确认框表达。 }
function InitializeUninstall(): Boolean;
begin
  Result := True;
  RemoveData := False;
  { 静默卸载不打扰用户，按「保留个人数据」处理。 }
  if UninstallSilent() then
    Exit;

  RemoveData := MsgBox(
    '卸载 ' + ExpandConstant('{cm:AppDisplayName}') + ' 时，是否同时移除个人数据？' + #13#10#13#10 +
    '个人数据包括已配对的手机、自定指令和运行日志，保存在 ' +
    ExpandConstant('{localappdata}') + '\HanDeck。' + #13#10#13#10 +
    '选择「否」会保留这些数据，下次安装还能接着用。',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;

procedure RemoveUserDataDir();
var
  DataDir: String;
begin
  DataDir := ExpandConstant('{localappdata}') + '\HanDeck';
  { 安装目录万一就在数据目录里，交给安装器自己删文件，这里别越界删整棵。 }
  if Pos(AddBackslash(DataDir), AddBackslash(ExpandConstant('{app}'))) = 1 then
    Exit;
  if DirExists(DataDir) then
    DelTree(DataDir, True, True, True);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  LaunchCommand, InstalledExe: String;
begin
  if CurUninstallStep = usUninstall then
    CloseInstalledServer();

  if CurUninstallStep = usPostUninstall then
  begin
    { 自启项是程序运行期写进 Run 的，卸载时进程已被结束，只能在这里清掉，
      否则注册表留一条指向已删除 exe 的启动项。 }
    InstalledExe := ExpandConstant('{app}\{#MyAppExeName}');
    if RegQueryStringValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run',
         'HanDeck', LaunchCommand) then
      if (CompareText(LaunchCommand, '"' + InstalledExe + '"') = 0) or
         (CompareText(LaunchCommand, InstalledExe) = 0) then
        RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'HanDeck');

    if RemoveData then
      RemoveUserDataDir();
  end;
end;
