; Speaker identification for both installers (phases 56, 57): an optional task downloads the
; speaker runtime into %LOCALAPPDATA%\VozAta\speakers (`vozata-engine speakers install`; when it is
; already there, a ticked task updates it if its pinned versions are older, phase 68), and the
; uninstaller removes it, and the CUDA libraries of gpu.iss (phase 58), unless the other installer
; (VozAta / VozAta Worker) still uses them.
; The including script defines SpeakersWorkDir (where the engine reads its .env) and OtherAppId (the
; other product's AppId), and the SpeakersTask message (how to download it later differs).

; the downloaded runtimes; a test build points it elsewhere (maintenance-test.ps1)
#ifndef RuntimesDir
  #define RuntimesDir "{localappdata}\VozAta"
#endif

[CustomMessages]
en.SpeakersStatus=Downloading speaker identification (see the console window)...
ptbr.SpeakersStatus=Baixando a identificação de participantes (veja a janela do console)...
es.SpeakersStatus=Descargando la identificación de participantes (mira la ventana de la consola)...
en.SpeakersUpdateTask=Update speaker identification if this version needs a newer one (about 3 GB, only when needed)
ptbr.SpeakersUpdateTask=Atualizar a identificação de participantes se esta versão precisar de uma mais nova (cerca de 3 GB, só quando necessário)
es.SpeakersUpdateTask=Actualizar la identificación de participantes si esta versión necesita una más nueva (unos 3 GB, solo cuando haga falta)
en.SpeakersUpdateStatus=Checking speaker identification (see the console window)...
ptbr.SpeakersUpdateStatus=Verificando a identificação de participantes (veja a janela do console)...
es.SpeakersUpdateStatus=Comprobando la identificación de participantes (mira la ventana de la consola)...

[Tasks]
; phase 68: a PC that already has the runtime is offered the update instead (a no-op when current)
Name: "speakers"; Description: "{cm:SpeakersTask}"; Flags: unchecked; Check: not SpeakersInstalled
Name: "speakersupdate"; Description: "{cm:SpeakersUpdateTask}"; Check: SpeakersInstalled

[Run]
; in a console, which stays open on a failure so the reason can be read
Filename: "{cmd}"; Parameters: "/c """"{app}\engine\vozata-engine.exe"" speakers install || pause"""; WorkingDir: "{#SpeakersWorkDir}"; StatusMsg: "{cm:SpeakersStatus}"; Tasks: speakers; Flags: waituntilterminated
Filename: "{cmd}"; Parameters: "/c """"{app}\engine\vozata-engine.exe"" speakers install --if-outdated || pause"""; WorkingDir: "{#SpeakersWorkDir}"; StatusMsg: "{cm:SpeakersUpdateStatus}"; Tasks: speakersupdate; Flags: waituntilterminated skipifsilent

[Code]
function SpeakersInstalled(): Boolean;
begin
  Result := FileExists(ExpandConstant('{#RuntimesDir}\speakers\ready.json'));
end;

function HasNvidiaDriver(): Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\nvidia-smi.exe'));
end;

function OtherProductInstalled(): Boolean;
begin
  Result := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#OtherAppId}_is1');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not OtherProductInstalled() then
  begin
    DelTree(ExpandConstant('{#RuntimesDir}\speakers'), True, True, True);
    DelTree(ExpandConstant('{#RuntimesDir}\cuda'), True, True, True);
  end;
end;
