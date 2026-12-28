; The installer of pyRIS (Inno Setup 6), made of dist/pyRIS:  iscc /DNumber=0.1.0rc1 packaging\pyris.iss
; An update and the removal leave what belongs to the user: users, data, logs, own setups, and the settings files of pyRIS that were changed on this computer.

#ifndef Number
  #error Which version? /DNumber=0.1.0
#endif

[Setup]
AppId={{7D0B3B0E-5C0B-4E0E-9B43-6E4C8B7E61D2}
AppName=pyRIS
AppVersion={#Number}
AppVerName=pyRIS {#Number}
AppPublisher=The authors of pyRIS
AppPublisherURL=https://github.com/KellerLabFMI/pyRIS
AppSupportURL=https://github.com/KellerLabFMI/pyRIS/issues
LicenseFile=..\LICENSE
; Not "Program Files": pyRIS keeps its settings, users and logs in its folder, for all who work at the setup
DefaultDirName={sd}\pyRIS
DisableDirPage=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; A recording may run: pyRIS is never closed from here
CloseApplications=no
RestartApplications=no
SetupLogging=yes
SetupIconFile=..\src\pyris\gui\logo\pyris.ico
UninstallDisplayIcon={app}\pyris.exe
OutputDir=..\dist
OutputBaseFilename=pyRIS-{#Number}-setup
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern

[Messages]
SelectDirDesc=Where should pyRIS be installed? Everybody who works at this setup must be able to write there.

[Tasks]
Name: icon; Description: "Icon on the desktop"
Name: pco; Description: "Cameras of pco (pco.edge, pco.panda), 10 MB"; GroupDescription: "Packages with libraries of the makers, downloaded from PyPI (pypi.org):"; Flags: unchecked
Name: harvesters; Description: "GenICam cameras (Basler, FLIR, Allied Vision), 2 MB"; GroupDescription: "Packages with libraries of the makers, downloaded from PyPI (pypi.org):"; Flags: unchecked
Name: pyxdaq; Description: "XDAQ of KonteX, 7 MB"; GroupDescription: "Packages with libraries of the makers, downloaded from PyPI (pypi.org):"; Flags: unchecked
Name: brainflow; Description: "Human EEG amplifiers (BrainFlow), 31 MB"; GroupDescription: "Packages with libraries of the makers, downloaded from PyPI (pypi.org):"; Flags: unchecked
Name: sensapex; Description: "Micromanipulators of Sensapex, 1 MB"; GroupDescription: "Packages with libraries of the makers, downloaded from PyPI (pypi.org):"; Flags: unchecked
Name: sonpy; Description: "Spike2 files of CED (.smrx), 1 MB"; GroupDescription: "Packages with libraries of the makers, downloaded from PyPI (pypi.org):"; Flags: unchecked

[Dirs]
; also for the other users of this computer
Name: "{app}"; Permissions: users-modify

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licences"
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\keller-lab-setups"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\labstyle"

[Files]
Source: "..\dist\pyRIS\*"; DestDir: "{app}"; Excludes: "\rigs,\devices,\shipped"; Flags: recursesubdirs ignoreversion
Source: "..\dist\pyRIS\rigs\*"; DestDir: "{app}\rigs"; Flags: recursesubdirs ignoreversion uninsneveruninstall; Check: NotChangedHere
Source: "..\dist\pyRIS\devices\*"; DestDir: "{app}\devices"; Flags: recursesubdirs ignoreversion uninsneveruninstall; Check: NotChangedHere
; last: until here it holds the files of the version before
Source: "..\dist\pyRIS\shipped\*"; DestDir: "{app}\shipped"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\pyRIS"; Filename: "{app}\pyris.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\pyRIS"; Filename: "{app}\pyris.exe"; WorkingDir: "{app}"; Tasks: icon

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\packages"

[Code]
var
  Kept: TStringList;

function InitializeSetup: Boolean;
begin
  Kept := TStringList.Create;
  Result := True;
end;

{ A program that runs cannot be opened for writing. Also one of another user of this computer, and one that only finishes a recording. }
function Locked(Name: String): Boolean;
var
  Exe: TFileStream;
  I: Integer;
begin
  Result := FileExists(Name);
  I := 0;
  while Result and (I < 5) do begin  { a scanner for viruses may hold it for a moment }
    if I > 0 then
      Sleep(1000);
    I := I + 1;
    try
      Exe := TFileStream.Create(Name, fmOpenReadWrite or fmShareDenyNone);
      Exe.Free;
      Result := False;
    except
      Log(Name + ': ' + GetExceptionMessage);
    end;
  end;
end;

function Runs(Folder: String): Boolean;
begin
  Result := Locked(Folder + '\pyris.exe') or Locked(Folder + '\pyris-console.exe');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if Runs(ExpandConstant('{app}')) then
    Result := 'pyRIS runs, or still finishes a recording. Close it, wait until its recordings are written, and try again. Nothing was changed.';
end;

{ For a file of rigs or devices: may the new version replace it? Not if somebody has changed it since it was installed. }
function NotChangedHere: Boolean;
var
  Here, Before, Name: String;
begin
  Here := ExpandConstant(CurrentFileName);
  Name := Copy(Here, Length(ExpandConstant('{app}\')) + 1, Length(Here));
  Before := ExpandConstant('{app}\shipped\') + Name;
  Result := True;
  if FileExists(Here) then begin
    Result := False;
    if FileExists(Before) then
      Result := GetSHA256OfFile(Here) = GetSHA256OfFile(Before);
    if not Result and (Kept.IndexOf(Name) < 0) then begin
      Kept.Add(Name);
      Log('Changed on this computer, stays as it is: ' + Name);
    end;
  end;
end;

procedure AddPackages;
var
  Names: array of String;
  Said: AnsiString;
  Words: String;
  I, Code: Integer;
begin
  Names := ['pco', 'harvesters', 'pyxdaq', 'brainflow', 'sensapex', 'sonpy'];
  Words := '';
  for I := 0 to GetArrayLength(Names) - 1 do
    if WizardIsTaskSelected(Names[I]) then
      Words := Words + ' ' + Names[I];
  if Words = '' then
    Exit;
  WizardForm.StatusLabel.Caption := 'Downloading packages from pypi.org...';
  Said := '';
  if not Exec(ExpandConstant('{app}\pyris-console.exe'), '--add' + Words, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) then
    Code := 1;
  LoadStringFromFile(ExpandConstant('{app}\packages\last.txt'), Said);
  Log('Packages: code ' + IntToStr(Code) + ', ' + String(Said));
  if Code <> 0 then
    SuppressibleMsgBox('pyRIS is installed, but not all of the packages:' + #13#10#13#10 + String(Said), mbError, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    AddPackages;
    if Kept.Count > 0 then
      SuppressibleMsgBox('These settings files were changed on this computer and stay as they are:' + #13#10#13#10 + Kept.Text + #13#10 +
        'The new version of each is in ' + ExpandConstant('{app}\shipped') + '. Compare them if pyRIS asks for a setting that is missing.', mbInformation, MB_OK, IDOK);
  end;
end;

function InitializeUninstall: Boolean;
begin
  Result := not Runs(ExpandConstant('{app}'));
  if not Result then
    SuppressibleMsgBox('pyRIS runs, or still finishes a recording. Close it, wait until its recordings are written, and try again. Nothing was changed.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DirExists(ExpandConstant('{app}')) then
    SuppressibleMsgBox('pyRIS is removed. Users, settings, setups, logs and whatever was recorded there stay in ' + ExpandConstant('{app}') + '.', mbInformation, MB_OK, IDOK);
end;
