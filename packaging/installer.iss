; Inno Setup script for TwitchStreamSummarySetup.exe. Built by build.ps1, which passes
; /DAppVersion=<version> and expects build\exe\TwitchStreamSummary.exe to exist.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; Keep this AppId the same in every version, so new versions upgrade the old one.
AppId={{6F1B2C7E-4D3A-4B8E-9C21-5A7E0D9F3B64}
AppName=Twitch Stream Summary
AppVersion={#AppVersion}
AppVerName=Twitch Stream Summary {#AppVersion}
AppPublisher=festerwi
; Install for the current user only, so no administrator rights or UAC prompt are needed.
PrivilegesRequired=lowest
DefaultDirName={autopf}\Twitch Stream Summary
DefaultGroupName=Twitch Stream Summary
DisableProgramGroupPage=yes
UninstallDisplayName=Twitch Stream Summary
UninstallDisplayIcon={app}\TwitchStreamSummary.exe
OutputDir=..\dist
OutputBaseFilename=TwitchStreamSummarySetup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\build\exe\TwitchStreamSummary.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "INSTALL.md"; DestDir: "{app}"; DestName: "How to use.md"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Twitch Stream Summary"; Filename: "{app}\TwitchStreamSummary.exe"
Name: "{autodesktop}\Twitch Stream Summary"; Filename: "{app}\TwitchStreamSummary.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TwitchStreamSummary.exe"; Description: "Start Twitch Stream Summary now"; Flags: nowait postinstall skipifsilent

[InstallDelete]
; A Claude API key saved by version 0.1.x, which used Claude for the summary.
Type: files; Name: "{userappdata}\TwitchStreamSummary\settings.json"

[UninstallDelete]
; The Twitch sign-in. Saved chats in Documents\Twitch Stream Summary are kept.
Type: filesandordirs; Name: "{userappdata}\TwitchStreamSummary"
