; Per-user development installation. Vault data lives outside {app}.
[Setup]
AppId=ContactManagerDesktop
AppName=Contact Manager
AppVersion={#AppVersion}
VersionInfoVersion={#FileVersion}
VersionInfoDescription=Contact Manager development installer
AppPublisher=Contact Manager
DefaultDirName={localappdata}\Programs\Contact Manager
DefaultGroupName=Contact Manager
DisableDirPage=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
AppMutex=Local\ContactManagerDesktop
CloseApplications=no
RestartApplications=no
SetupIconFile=contact-manager.ico
UninstallDisplayIcon={app}\Contact Manager.exe
OutputDir={#ArtifactDir}
OutputBaseFilename={#ArtifactName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Contact Manager"; Filename: "{app}\Contact Manager.exe"; WorkingDir: "{app}"
Name: "{userprograms}\Contact Manager notices"; Filename: "{app}\_internal\Third-party notices"; WorkingDir: "{app}"
