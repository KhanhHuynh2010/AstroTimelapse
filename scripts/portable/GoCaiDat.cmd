@echo off
setlocal
title Go cai dat AstroLapse
set "APP=%LOCALAPPDATA%\Programs\AstroLapse"
set "KEY=HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\AstroLapse"

rem A script cannot delete the folder it runs from: continue from a copy in TEMP.
if /i "%~dp0"=="%APP%\" (
  cd /d "%TEMP%"
  copy /y "%~f0" "%TEMP%\AstroLapse-GoCaiDat.cmd" >nul
  "%TEMP%\AstroLapse-GoCaiDat.cmd"
)
cd /d "%TEMP%"

echo.
echo  Go AstroLapse khoi tai khoan Windows nay.
echo  Anh goc, project (.json) va video da xuat KHONG bi xoa.
echo.
choice /c YN /m " Tiep tuc go"
if errorlevel 2 exit /b 0

:checkrun
powershell -NoProfile -Command "if (Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like ($env:APP + '\*') }) { exit 1 }"
if errorlevel 1 (
  echo  AstroLapse dang mo. Hay DONG AstroLapse, sau do bam phim bat ky...
  pause >nul
  goto checkrun
)

powershell -NoProfile -Command "foreach ($folder in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) { Remove-Item -LiteralPath (Join-Path $folder 'AstroLapse.lnk') -ErrorAction SilentlyContinue }"
reg delete "%KEY%" /f >nul 2>&1
if exist "%APP%" rmdir /s /q "%APP%"

echo.
if exist "%APP%" (
  echo  [LOI] Khong xoa het duoc "%APP%". Dong AstroLapse roi chay lai GoCaiDat.cmd.
) else (
  echo  Da go xong.
)
echo  Cai dat rieng cua AstroLapse (kich thuoc cua so, thu muc gan nhat) van giu trong
echo  registry HKCU\Software\AstroLapse; xoa khoa do neu muon xoa sach.
echo.
pause
rem Delete the TEMP copy of this script on exit, if that is what is running.
if /i not "%~f0"=="%TEMP%\AstroLapse-GoCaiDat.cmd" exit /b 0
(goto) 2>nul & del "%~f0"
