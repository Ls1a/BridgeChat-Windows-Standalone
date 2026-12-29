Unicode true
RequestExecutionLevel user
ManifestSupportedOS all
SetCompressor /SOLID zlib
CRCCheck force
SetDatablockOptimize on
!include "LogicLib.nsh"
!include "WinVer.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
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
ShowInstDetails nevershow
ShowUninstDetails nevershow
AutoCloseWindow true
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

Function .onInit
  ${IfNot} ${AtLeastWin10}
  ${OrIfNot} ${IsNativeAMD64}
    MessageBox MB_ICONSTOP|MB_OK "请在 Windows 10 或 11 的 x64 电脑上安装。" /SD IDOK
    SetErrorLevel 4
    Abort
  ${EndIf}
  !insertmacro currentUser
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\BridgeChatWin"
FunctionEnd

Section "BridgeChat"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\bundle"
  DetailPrint "正在准备独立运行环境…"
  File /r "bundle\*.*"
  DetailPrint "正在自检和安装，首次运行将为当前用户配置两个助手…"
  ClearErrors
  ExecWait '"$PLUGINSDIR\bundle\runtime\pythonw.exe" -I -B -X utf8 "$PLUGINSDIR\bundle\app\setup.py" install "$INSTDIR"' $0
  ${If} ${Errors}
  ${OrIf} $0 != 0
    ${If} $0 != 2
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
  ClearErrors
  Exec '"${PY}" ${ARGS}'
  ${If} ${Errors}
    MessageBox MB_ICONEXCLAMATION|MB_OK "安装完成，请从桌面打开 BridgeChat Windows。" /SD IDOK
  ${EndIf}
  done:
SectionEnd

Function un.onInit
  !insertmacro currentUser
  StrCmp $INSTDIR "$LOCALAPPDATA\Programs\BridgeChatWin" +2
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
