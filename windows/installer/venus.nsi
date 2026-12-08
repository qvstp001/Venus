Unicode True
RequestExecutionLevel user
SetCompressor /SOLID lzma

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Venus"

Name "Venus"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\Venus"
VIProductVersion "${FILE_VERSION}"
VIAddVersionKey "ProductName" "Venus"
VIAddVersionKey "FileDescription" "Venus Windows Installer"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"

Var SmokeTest

!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"
LangString UnsupportedArchitecture ${LANG_SIMPCHINESE} "此安装包需要 64 位 Windows。"
LangString UnsupportedArchitecture ${LANG_ENGLISH} "This installer requires 64-bit Windows."
LangString InvalidDirectory ${LANG_SIMPCHINESE} "请选择空目录或现有的 Venus 安装目录。"
LangString InvalidDirectory ${LANG_ENGLISH} "Select an empty folder or an existing Venus installation."

Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_ICONSTOP "$(UnsupportedArchitecture)"
        Abort
    ${EndIf}
    SetRegView 64
    ${GetParameters} $0
    ClearErrors
    ${GetOptions} $0 "/SMOKETEST" $1
    ${IfNot} ${Errors}
        StrCpy $SmokeTest 1
    ${EndIf}
FunctionEnd

Function ValidateDirectory
    IfFileExists "$INSTDIR\.venus-install" done
    FindFirst $0 $1 "$INSTDIR\*"
    loop:
        StrCmp $1 "" close
        StrCmp $1 "." next
        StrCmp $1 ".." next
        FindClose $0
        MessageBox MB_ICONSTOP "$(InvalidDirectory)" /SD IDOK
        SetErrorLevel 1
        Abort
    next:
        FindNext $0 $1
        Goto loop
    close:
        FindClose $0
    done:
FunctionEnd

Section "Venus"
    Call ValidateDirectory
    SetOutPath "$INSTDIR"
    File /r "${APP_BUNDLE}\*"
    FileOpen $0 "$INSTDIR\.venus-install" w
    FileWrite $0 "${APP_VERSION}"
    FileClose $0
    WriteUninstaller "$INSTDIR\Uninstall.exe"

    ${If} $SmokeTest != 1
        SetShellVarContext current
        CreateShortcut "$SMPROGRAMS\Venus.lnk" "$INSTDIR\venus.exe"
        WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "Venus"
        WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
        WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\venus.exe"
        WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
        WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
        WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
        WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
    ${EndIf}
SectionEnd

Section "Uninstall"
    SetRegView 64
    SetShellVarContext current
    ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
    ${If} $0 == $INSTDIR
        Delete "$SMPROGRAMS\Venus.lnk"
        DeleteRegKey HKCU "${UNINSTALL_KEY}"
    ${EndIf}
    !include "${UNINSTALL_FILES}"
    Delete "$INSTDIR\.venus-install"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
SectionEnd
