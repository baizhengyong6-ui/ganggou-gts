; 钢构图算 Windows 安装包。Unicode 安装界面为简体中文。
Unicode true
SetCompressor /SOLID lzma
SetCompressorDictSize 32
!include "MUI2.nsh"

Name "钢构图算 GTS 0.1.0"
OutFile "..\release\钢构图算-GTS-0.1.0-win64-setup.exe"
InstallDir "$PROGRAMFILES64\GangGou"
RequestExecutionLevel admin

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "SimpChinese"

Section "安装"
  SetOutPath "$INSTDIR"
  File /r "..\release\win-stage\app\*.*"
  CreateDirectory "$SMPROGRAMS\钢构图算"
  CreateShortCut "$SMPROGRAMS\钢构图算\钢构图算.lnk" "$INSTDIR\启动钢构图算.bat" "" "" 0
  CreateShortCut "$DESKTOP\钢构图算.lnk" "$INSTDIR\启动钢构图算.bat" "" "" 0
  WriteUninstaller "$INSTDIR\卸载钢构图算.exe"
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\钢构图算.lnk"
  Delete "$SMPROGRAMS\钢构图算\钢构图算.lnk"
  RMDir "$SMPROGRAMS\钢构图算"
  RMDir /r "$INSTDIR"
SectionEnd
