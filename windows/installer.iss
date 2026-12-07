#define MyAppName "mengboost"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "mengboost"
#define MyAppExeName "mengboost.exe"

[Setup]
AppId={{9AFA0D2C-3B41-4B8A-9A4C-1B9A27C3D601}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\mengboost
DefaultGroupName=mengboost
OutputDir=..\Output
OutputBaseFilename=mengboost-Setup
SetupIconFile=mengboost.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
ArchitecturesInstallIn64BitMode=x64
ArchitecturesAllowed=x64
PrivilegesRequired=lowest
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Files]
Source: "..\publish\windows\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\mengboost"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\mengboost"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительные задачи:"; Flags: checkedonce

[Run]
Filename: "{app}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Установка компонента отображения приложения..."; Flags: waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить mengboost"; Flags: postinstall nowait skipifsilent
