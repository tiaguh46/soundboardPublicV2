Unicode True
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"

Name "Soundboard"
OutFile "SoundboardSetup.exe"
InstallDir "$LOCALAPPDATA\Soundboard"
RequestExecutionLevel user
InstallDirRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Soundboard" "InstallLocation"
SetCompressor /SOLID lzma

!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Soundboard"
Var Python

!define MUI_ICON "logo.ico"
!define MUI_UNICON "logo.ico"

!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_HEADER_TEXT "Included software"
!define MUI_PAGE_HEADER_SUBTEXT "What this setup may install on your PC"
!insertmacro MUI_PAGE_LICENSE "notice.txt"
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE CheckFolder
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Start Soundboard"
!define MUI_FINISHPAGE_RUN_FUNCTION StartApp
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIf} ${IsNativeARM64}
    MessageBox MB_ICONSTOP "Soundboard needs 64-bit Windows on an Intel or AMD processor." /SD IDOK
    Abort
  ${EndIf}
  SetRegView 64
FunctionEnd

; Always install into a folder called "Soundboard", and make sure we can write there
Function CheckFolder
  ${GetFileName} "$INSTDIR" $0
  ${If} $0 != "Soundboard"
    ${GetRoot} "$INSTDIR" $1
    ${If} $INSTDIR == "$1\"
      StrCpy $INSTDIR "$1\Soundboard"
    ${Else}
      StrCpy $INSTDIR "$INSTDIR\Soundboard"
    ${EndIf}
  ${EndIf}
  ClearErrors
  CreateDirectory "$INSTDIR"
  FileOpen $2 "$INSTDIR\write-test.tmp" w
  ${If} ${Errors}
    MessageBox MB_ICONEXCLAMATION "Soundboard cannot save files in:$\n$INSTDIR$\n$\nChoose another folder. Protected folders such as Program Files will not work."
    Abort
  ${EndIf}
  FileClose $2
  Delete "$INSTDIR\write-test.tmp"
FunctionEnd

; Use a registered Python only if it is 64-bit and has tkinter and venv
!macro TryPython ROOT VERSION
  ${If} $Python == ""
    ReadRegStr $0 ${ROOT} "Software\Python\PythonCore\${VERSION}\InstallPath" "ExecutablePath"
    ${If} $0 != ""
    ${AndIf} ${FileExists} "$0"
      nsExec::Exec `"$0" -c "import sys,sysconfig,tkinter,venv; sys.exit(sysconfig.get_platform()!='win-amd64')"`
      Pop $1
      ${If} $1 == 0
        StrCpy $Python $0
      ${EndIf}
    ${EndIf}
  ${EndIf}
!macroend

Function FindPython
  StrCpy $Python ""
  !insertmacro TryPython HKCU "3.14"
  !insertmacro TryPython HKLM "3.14"
  !insertmacro TryPython HKCU "3.13"
  !insertmacro TryPython HKLM "3.13"
  !insertmacro TryPython HKCU "3.12"
  !insertmacro TryPython HKLM "3.12"
  !insertmacro TryPython HKCU "3.11"
  !insertmacro TryPython HKLM "3.11"
FunctionEnd

Section "Soundboard"
  InitPluginsDir

  ; 1. Python
  DetailPrint "Checking for Python..."
  Call FindPython
  ${If} $Python == ""
    MessageBox MB_YESNO|MB_ICONQUESTION "Python (64-bit, 3.11 to 3.14) was not found. Soundboard needs it.$\n$\nInstall the included Python 3.12 now?" /SD IDNO IDYES +2
    Abort "Setup cancelled: Python is required."
    SetOutPath "$PLUGINSDIR"
    File "payload\python-installer.exe"
    DetailPrint "Installing Python..."
    ExecWait '"$PLUGINSDIR\python-installer.exe" /passive InstallAllUsers=0 Include_pip=1 Include_tcltk=1 Include_launcher=0 PrependPath=0' $1
    Call FindPython
    ${If} $Python == ""
      MessageBox MB_ICONSTOP "Python could not be set up (code $1). If Python 3.12 is already installed, open Windows Settings > Apps, choose Python 3.12 > Modify, add 'tcl/tk and IDLE', then run this setup again." /SD IDOK
      Abort "Python installation failed."
    ${EndIf}
  ${EndIf}
  DetailPrint "Using Python: $Python"

  ; 2. The app and its libraries (no internet needed)
  SetOutPath "$INSTDIR"
  File "soundboard.py"
  File "logo.gif"
  File "logo.ico"
  SetOutPath "$PLUGINSDIR\wheels"
  File "wheels\*.whl"
  DetailPrint "Installing libraries..."
  nsExec::ExecToLog '"$Python" -m venv --clear "$INSTDIR\venv"'
  Pop $1
  ${If} $1 == 0
    nsExec::ExecToLog '"$INSTDIR\venv\Scripts\python.exe" -m pip install --no-index --find-links "$PLUGINSDIR\wheels" numpy sounddevice soundfile pynput'
    Pop $1
  ${EndIf}
  ${If} $1 != 0
    MessageBox MB_ICONSTOP "Could not install the libraries. Close Soundboard if it is running, then run this setup again." /SD IDOK
    Abort "Library installation failed."
  ${EndIf}

  ; 3. VB-CABLE
  DetailPrint "Checking for VB-CABLE..."
  SetOutPath "$PLUGINSDIR"
  File "check_cable.py"
  nsExec::Exec '"$INSTDIR\venv\Scripts\python.exe" "$PLUGINSDIR\check_cable.py"'
  Pop $1
  ${If} $1 != 0
    MessageBox MB_YESNO|MB_ICONQUESTION "VB-CABLE was not found. It is needed so games and streams can hear your sounds.$\n$\nVB-CABLE is donationware by VB-Audio (vb-cable.com).$\n$\nInstall it now? In the window that opens, click 'Install Driver'." /SD IDNO IDNO nocable
    SetOutPath "$PLUGINSDIR\vbcable"
    File /r "payload\vbcable\*.*"
    ClearErrors
    ExecShellWait "runas" "$PLUGINSDIR\vbcable\VBCABLE_Setup_x64.exe"
    ${If} ${Errors}
      Goto nocable
    ${EndIf}
    SetRebootFlag true
    Goto cabledone
    nocable:
    MessageBox MB_ICONEXCLAMATION "VB-CABLE was not installed. Soundboard will run, but others will not hear your sounds. Run this setup again to install it." /SD IDOK
    cabledone:
  ${Else}
    DetailPrint "VB-CABLE is already installed."
  ${EndIf}

  ; 4. Shortcuts and uninstaller
  SetOutPath "$INSTDIR"
  CreateShortcut "$SMPROGRAMS\Soundboard.lnk" "$INSTDIR\venv\Scripts\pythonw.exe" '"$INSTDIR\soundboard.py"' "$INSTDIR\logo.ico"
  CreateShortcut "$DESKTOP\Soundboard.lnk" "$INSTDIR\venv\Scripts\pythonw.exe" '"$INSTDIR\soundboard.py"' "$INSTDIR\logo.ico"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "Soundboard"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\logo.ico"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
SectionEnd

Function StartApp
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\venv\Scripts\pythonw.exe" "$INSTDIR\soundboard.py"'
FunctionEnd

Section "Uninstall"
  SetRegView 64
  RMDir /r "$INSTDIR\venv"
  RMDir /r "$INSTDIR\__pycache__"
  Delete "$INSTDIR\soundboard.py"
  Delete "$INSTDIR\logo.gif"
  Delete "$INSTDIR\logo.ico"
  MessageBox MB_YESNO "Also delete your samples and settings?" /SD IDNO IDNO keep
  RMDir /r "$INSTDIR\samples"
  Delete "$INSTDIR\config.json"
  keep:
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Soundboard.lnk"
  Delete "$DESKTOP\Soundboard.lnk"
  DeleteRegKey HKCU "${UNKEY}"
SectionEnd
