#ifndef AppSource
  #error AppSource is required
#endif
#ifndef OutputDirectory
  #error OutputDirectory is required
#endif
#ifndef SetupBaseName
  #error SetupBaseName is required
#endif
#ifndef AppVersion
  #error AppVersion is required
#endif
#ifndef Bootstrapper
  #error Bootstrapper is required
#endif

[Setup]
AppId={{F7B08D3D-A808-4C86-8EE7-23904583C5D7}
AppName=Facto
AppVersion={#AppVersion}
AppPublisher=Facto
DefaultDirName={localappdata}\Programs\Facto
DefaultGroupName=Facto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputDirectory}
OutputBaseFilename={#SetupBaseName}
SetupIconFile=..\facto\assets\facto.ico
UninstallDisplayIcon={app}\Facto.exe
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
WizardSizePercent=110
DisableProgramGroupPage=yes
DisableWelcomePage=no
CloseApplications=no
RestartApplications=no
SetupMutex=FactoInstallation
CreateUninstallRegKey=not TestInstall
Uninstallable=not TestInstall

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"; Check: not TestInstall

[Files]
Source: "{#Bootstrapper}"; DestName: "MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Facto"; Filename: "{app}\Facto.exe"; WorkingDir: "{app}"; Check: not TestInstall
Name: "{autodesktop}\Facto"; Filename: "{app}\Facto.exe"; WorkingDir: "{app}"; Tasks: desktopicon; Check: not TestInstall

[Run]
Filename: "{app}\Facto.exe"; Description: "Ouvrir Facto"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent; Check: not TestInstall

[Code]
function TestInstall: Boolean;
begin
  Result := ExpandConstant('{param:FACTOTEST|0}') = '1';
end;

function WebViewInstalled: Boolean;
var
  Version: String;
  Key: String;
begin
  Key := 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := (RegQueryStringValue(HKLM32, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
  if not Result then
    Result := (RegQueryStringValue(HKCU, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
  Profile: String;
  MutexName: String;
begin
  Result := '';
  if DirExists(ExpandConstant('{app}\Donnees')) or DirExists(ExpandConstant('{app}\.facto')) then begin
    Result := 'Ce dossier contient des données Facto. Choisissez un dossier d''installation distinct pour les conserver.';
    Exit;
  end;
  Profile := Lowercase(ExpandConstant('{localappdata}\Facto'));
  MutexName := 'Local\Facto-' + Lowercase(Copy(GetSHA256OfString(Profile), 1, 24));
  if (not TestInstall) and CheckForMutexes(MutexName) then begin
    Result := 'Facto est ouvert. Fermez-le normalement pour terminer les sauvegardes, puis relancez l''installation.';
    Exit;
  end;
  if TestInstall or WebViewInstalled then Exit;
  WizardForm.PreparingLabel.Caption := 'Installation du composant Microsoft WebView2. Une connexion Internet est nécessaire.';
  ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
  if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then begin
    Result := 'Le composant Microsoft WebView2 n''a pas pu démarrer. Relancez l''installation.';
    Exit;
  end;
  if not WebViewInstalled then
    Result := 'Microsoft WebView2 n''a pas pu être installé. Vérifiez la connexion Internet, puis relancez l''installation.';
end;

procedure InitializeWizard;
begin
  WizardForm.WelcomeLabel2.Caption := 'Cet assistant installe Facto sur cet ordinateur.' + #13#10#13#10 +
    'Au premier lancement, choisissez votre dossier de documents. Les coordonnées de votre entreprise seront déjà renseignées dans un nouvel espace.' + #13#10#13#10 +
    'Fermez Facto avant de continuer. Vos dossiers de données restent conservés lors d''une mise à jour ou d''une désinstallation.';
end;
