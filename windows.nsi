Unicode true
RequestExecutionLevel user
ManifestSupportedOS all
SetCompressor zlib
CRCCheck force
SetDatablockOptimize on
!include "LogicLib.nsh"
!include "WinVer.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
!include "nsDialogs.nsh"
Name "BridgeChat Windows 独立版"
Caption "安装 BridgeChat Windows 独立版"
UninstallCaption "卸载 BridgeChat Windows 独立版"
OutFile "BridgeChat-Windows-x64-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\BridgeChatWin"
Icon "bundle\app\static\bridgechat.ico"
UninstallIcon "bundle\app\static\bridgechat.ico"
VIProductVersion "@VERSION@.0"
VIAddVersionKey /LANG=2052 "ProductName" "BridgeChat Windows 独立版"
VIAddVersionKey /LANG=2052 "FileDescription" "BridgeChat Windows 安装程序（当前用户）"
VIAddVersionKey /LANG=2052 "FileVersion" "@VERSION@"
VIAddVersionKey /LANG=2052 "ProductVersion" "@VERSION@"
VIAddVersionKey /LANG=2052 "LegalCopyright" "BridgeChat"
ShowInstDetails show
ShowUninstDetails nevershow
AutoCloseWindow true
BrandingText "BridgeChat  @VERSION@   ·   Windows x64"
Page custom PickParent SaveParent
Page instfiles
UninstPage instfiles
LoadLanguageFile "${NSISDIR}\Contrib\Language files\SimpChinese.nlf"
!define REGKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\BridgeChatWin"
!define PY "$INSTDIR\runtime\pythonw.exe"
!define ARGS '-I -B -X utf8 "$INSTDIR\app\bridge.py" start'
!define LINK "BridgeChat Windows.lnk"

!macro currentUser
  SetShellVarContext current
  SetRegView 64
  System::Call 'kernel32::CreateMutexW(p0,i0,w "Local\BridgeChatWinInstaller-8B519757")p.r8 ?e'
  Pop $9
  ${If} $8 == 0
  ${OrIf} $9 == 183
    MessageBox MB_ICONEXCLAMATION|MB_OK "安装或卸载程序已在运行，请稍后重试。" /SD IDOK
    SetErrorLevel 3
    Abort
  ${EndIf}
!macroend


Var Existing
Var ParentDir
Var BrowseField
Var BrowseButton
Var InfoText
Var PageWindow

Function PickParent
  nsDialogs::Create 1018
  Pop $PageWindow
  ${If} $PageWindow == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 2u 100% 16u "一起安装 BridgeChat、Codex 和 WorkBuddy"
  Pop $0
  CreateFont $1 "Microsoft YaHei UI" 11 700
  SendMessage $0 ${WM_SETFONT} $1 0
  SetCtlColors $0 154066 transparent
  ${NSD_CreateLabel} 0 23u 100% 11u "安装位置"
  Pop $0
  ${NSD_CreateDirRequest} 0 37u 77% 14u "$ParentDir"
  Pop $BrowseField
  ${NSD_CreateBrowseButton} 80% 36u 20% 16u "浏览…"
  Pop $BrowseButton
  ${NSD_OnClick} $BrowseButton BrowseParent
  ${If} $Existing == 1
    EnableWindow $BrowseField 0
    EnableWindow $BrowseButton 0
    StrCpy $InfoText "已安装的程序保留原位置。更换工作台目录需先卸载 BridgeChat。"
  ${Else}
    StrCpy $InfoText "在所选位置分别创建 BridgeChatWin 和 WorkBuddy 文件夹。"
  ${EndIf}
  ${NSD_CreateLabel} 0 59u 100% 22u "$InfoText"
  Pop $0
  ${NSD_CreateLabel} 0 83u 100% 26u "已装的客户端会跳过。Codex 由 Windows 安排安装位置，可能显示为 ChatGPT。"
  Pop $0
!ifdef CLIENTS_DIR
  ${NSD_CreateLabel} 0 113u 100% 25u "完整版已含两款客户端，请预留 6 GB。安装后请联网登录，首次连接按提示确认。"
!else
  ${NSD_CreateLabel} 0 113u 100% 25u "联网版最多下载约 1.3 GB，请预留 6 GB。安装后请登录，首次连接按提示确认。"
!endif
  Pop $0
  nsDialogs::Show
FunctionEnd

Function BrowseParent
  Pop $0
  ${NSD_GetText} $BrowseField $0
  nsDialogs::SelectFolderDialog "选择本机安装位置" "$0"
  Pop $0
  ${If} $0 != error
    ${NSD_SetText} $BrowseField "$0"
  ${EndIf}
FunctionEnd

Function SaveParent
  ${If} $Existing != 1
    ${NSD_GetText} $BrowseField $ParentDir
    StrCpy $0 "$ParentDir" 2 1
    StrLen $1 "$ParentDir"
    ${If} $0 != ":\"
    ${OrIf} $1 > 160
      MessageBox MB_ICONEXCLAMATION|MB_OK "请选择本地磁盘上的安装位置，路径不超过 160 个字符。"
      Abort
    ${EndIf}
    StrCpy $0 $ParentDir 1 -1
    ${If} $0 == "\"
      StrCpy $ParentDir "$ParentDir" -1
    ${EndIf}
    StrCpy $INSTDIR "$ParentDir\BridgeChatWin"
  ${EndIf}
FunctionEnd

!macro desktopClient ACTOR NAME FILENAME
  DetailPrint "检查 ${NAME}…"
  ClearErrors
  ExecWait '"${PY}" -I -B -X utf8 "$INSTDIR\app\provision.py" check ${ACTOR}' $0
  ${If} ${Errors}
    StrCpy $0 1
  ${EndIf}
  ${If} $0 == 10
!ifdef CLIENTS_DIR
    DetailPrint "正在准备 ${NAME} 安装文件…"
    SetOutPath "$PLUGINSDIR\clients"
    File "${CLIENTS_DIR}\${FILENAME}"
!endif
    retry_${ACTOR}:
    ClearErrors
!ifdef CLIENTS_DIR
    DetailPrint "正在核对并安装 ${NAME}，请稍候…"
    ExecWait '"${PY}" -I -B -X utf8 "$INSTDIR\app\provision.py" install ${ACTOR} "$PLUGINSDIR\clients"' $0
!else
    DetailPrint "正在从官方地址下载、核对并安装 ${NAME}，请保持联网…"
    ExecWait '"${PY}" -I -B -X utf8 "$INSTDIR\app\provision.py" install ${ACTOR}' $0
!endif
    ${If} ${Errors}
      StrCpy $0 1
    ${EndIf}
    ${If} $0 != 0
      MessageBox MB_ICONEXCLAMATION|MB_RETRYCANCEL "${NAME} 未完成安装。请检查可用空间、网络和单位软件安装规定。点「重试」重新检查，或点「取消」先跳过此项，稍后可重新运行安装程序。" /SD IDCANCEL IDRETRY retry_${ACTOR}
    ${EndIf}
    SetOutPath "$INSTDIR"
  ${ElseIf} $0 == 0
    DetailPrint "已安装 ${NAME}，保留已有版本。"
  ${Else}
    MessageBox MB_ICONEXCLAMATION|MB_OK "未能检查 ${NAME}，已跳过，请在安装后核对。" /SD IDOK
  ${EndIf}
!macroend

Function .onInit
  ${IfNot} ${AtLeastWin10}
  ${OrIfNot} ${IsNativeAMD64}
    MessageBox MB_ICONSTOP|MB_OK "请在 Windows 10 或 11 的 x64 电脑上安装。" /SD IDOK
    SetErrorLevel 4
    Abort
  ${EndIf}
  !insertmacro currentUser
  StrCpy $Existing 0
  StrCpy $ParentDir "$LOCALAPPDATA\Programs"
  StrCpy $INSTDIR "$ParentDir\BridgeChatWin"
  ReadRegStr $0 HKCU "${REGKEY}" "InstallLocation"
  ${If} $0 != ""
  ${AndIf} ${FileExists} "$0\BridgeChatWin.manifest.json"
    StrCpy $Existing 1
    StrCpy $INSTDIR "$0"
    ${GetParent} "$0" $ParentDir
  ${EndIf}
FunctionEnd

Section "BridgeChat"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\bundle"
  DetailPrint "正在准备独立运行环境…"
  File /r "bundle\*.*"
  DetailPrint "正在自检和安装，首次运行将为当前用户配置两个助手…"
  StrCpy $4 "install"
  ${If} ${Silent}
  ${AndIf} $Existing == 1
    ${GetParameters} $2
    ClearErrors
    ${GetOptions} $2 "/BRIDGEUPDATE" $3
    ${IfNot} ${Errors}
      StrCpy $4 "update"
    ${EndIf}
  ${EndIf}
  ClearErrors
  ExecWait '"$PLUGINSDIR\bundle\runtime\pythonw.exe" -I -B -X utf8 "$PLUGINSDIR\bundle\app\setup.py" $4 "$INSTDIR"' $0
  ${If} ${Errors}
  ${OrIf} $0 != 0
    ${If} $0 == 3
    ${AndIf} $4 == "update"
      SetOutPath "$INSTDIR"
      Exec '"${PY}" ${ARGS}'
    ${ElseIf} $0 != 2
      MessageBox MB_ICONSTOP|MB_OK "无法启动安装环境。请检查系统版本、磁盘空间和单位软件安装策略。" /SD IDOK
    ${EndIf}
    SetErrorLevel 5
    Abort
  ${EndIf}
  SetOutPath "$INSTDIR"
  ClearErrors
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${REGKEY}" "DisplayName" "BridgeChat Windows 独立版"
  WriteRegStr HKCU "${REGKEY}" "DisplayVersion" "@VERSION@"
  WriteRegStr HKCU "${REGKEY}" "DisplayIcon" "$INSTDIR\app\static\bridgechat.ico"
  WriteRegStr HKCU "${REGKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${REGKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${REGKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${REGKEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${REGKEY}" "EstimatedSize" 26500
  CreateDirectory "$SMPROGRAMS\BridgeChat Windows"
  CreateShortcut "$SMPROGRAMS\BridgeChat Windows\${LINK}" "${PY}" '${ARGS}' "$INSTDIR\app\static\bridgechat.ico"
  CreateShortcut "$SMPROGRAMS\BridgeChat Windows\使用说明.lnk" "$INSTDIR\app\使用说明.txt"
  CreateShortcut "$SMPROGRAMS\BridgeChat Windows\快速开始.lnk" "$INSTDIR\app\快速开始.html"
  CreateShortcut "$DESKTOP\${LINK}" "${PY}" '${ARGS}' "$INSTDIR\app\static\bridgechat.ico"
  ${If} ${Errors}
    MessageBox MB_ICONEXCLAMATION|MB_OK "程序已复制，快捷方式或卸载登记未完成。请确认当前用户有写入权限后重装。" /SD IDOK
  ${EndIf}
  IfSilent 0 launch
  ${GetParameters} $2
  ClearErrors
  ${GetOptions} $2 "/BRIDGEUPDATE" $3
  IfErrors done
  launch:
  IfSilent startApp
!ifdef CLIENTS_DIR
  SetCompress off
!endif
  !insertmacro desktopClient workbuddy "WorkBuddy" "WorkBuddySetup.exe"
  !insertmacro desktopClient codex "Codex" "CodexDesktop.msix"
!ifdef CLIENTS_DIR
  SetCompress auto
!endif
  DetailPrint "检查双人讨论所需的 Codex 工具…"
  ClearErrors
  ExecWait '"${PY}" -I -B -X utf8 "$INSTDIR\app\provision.py" tool codex' $0
  ${If} ${Errors}
  ${OrIf} $0 != 0
    MessageBox MB_ICONEXCLAMATION|MB_OK "未找到可用的 Codex 工具。联网后请在双人设置中点「一键配置双人讨论」补装。" /SD IDOK
  ${EndIf}
  startApp:
  ClearErrors
  Exec '"${PY}" ${ARGS}'
  ${If} ${Errors}
    MessageBox MB_ICONEXCLAMATION|MB_OK "安装完成，请从桌面打开 BridgeChat Windows。" /SD IDOK
  ${EndIf}
  done:
SectionEnd

Function un.onInit
  !insertmacro currentUser
  ReadRegStr $0 HKCU "${REGKEY}" "InstallLocation"
  StrCmp $INSTDIR $0 +2
  Abort
  IfFileExists "$INSTDIR\BridgeChatWin.manifest.json" +2
  Abort
  MessageBox MB_ICONQUESTION|MB_YESNO|MB_DEFBUTTON2 "将关闭本版工作台并撤销本版连接。保留本机消息和配置备份，不卸载 WorkBuddy 或 Codex。继续吗？" /SD IDYES IDYES +2
  Abort
FunctionEnd

Section "Uninstall"
  SetOutPath "$TEMP"
  ClearErrors
  ExecWait '"${PY}" -I -B -X utf8 "$INSTDIR\app\setup.py" remove "$INSTDIR"' $0
  ${If} ${Errors}
  ${OrIf} $0 != 0
    ${If} $0 != 2
      MessageBox MB_ICONSTOP|MB_OK "无法撤销连接。请使用原安装包修复后再卸载。" /SD IDOK
    ${EndIf}
    SetErrorLevel 6
    Abort
  ${EndIf}
  Sleep 600
  Delete "$SMPROGRAMS\BridgeChat Windows\${LINK}"
  Delete "$SMPROGRAMS\BridgeChat Windows\使用说明.lnk"
  Delete "$SMPROGRAMS\BridgeChat Windows\快速开始.lnk"
  RMDir "$SMPROGRAMS\BridgeChat Windows"
  Delete "$DESKTOP\${LINK}"
  !include "remove-files.nsh"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${REGKEY}"
  IfFileExists "$INSTDIR\runtime\python.exe" 0 +2
  MessageBox MB_ICONINFORMATION|MB_OK "已撤销连接。仍有程序文件被占用，请关闭客户端后重新安装并卸载以清理。" /SD IDOK
SectionEnd
