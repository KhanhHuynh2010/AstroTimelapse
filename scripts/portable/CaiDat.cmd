@echo off
setlocal
title Cai dat AstroLapse @VERSION@
cd /d "%~dp0"
set "SRC=%~dp0files"
set "APP=%LOCALAPPDATA%\Programs\AstroLapse"
set "KEY=HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\AstroLapse"

echo.
echo  ==========================================================
echo    ASTROLAPSE @VERSION@  -  timelapse, deflicker, video 4K
echo    Cai cho tai khoan Windows hien tai, khong can quyen admin
echo  ==========================================================
echo.

if not exist "%SRC%\python\pythonw.exe" goto notunpacked
if not exist "%SRC%\main.py" goto notunpacked

:checkrun
powershell -NoProfile -Command "if (Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like ($env:APP + '\*') }) { exit 1 }"
if errorlevel 1 (
  echo  AstroLapse dang mo. Hay DONG AstroLapse, sau do bam phim bat ky de tiep tuc...
  pause >nul
  goto checkrun
)

echo  [1/4] Chep AstroLapse vao %APP% ...
if not exist "%APP%" mkdir "%APP%"
robocopy "%SRC%" "%APP%" /MIR /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 (
  echo  [LOI] Khong chep duoc AstroLapse.
  pause
  exit /b 1
)
copy /y "%~dp0GoCaiDat.cmd" "%APP%\GoCaiDat.cmd" >nul

echo  [2/4] Bo danh dau "tai tu Internet" tren cac file da chep...
powershell -NoProfile -Command "Get-ChildItem -LiteralPath $env:APP -Recurse -File | Unblock-File" >nul 2>&1

echo  [3/4] Tao shortcut tren Desktop va Start Menu...
powershell -NoProfile -Command "$shell = New-Object -ComObject WScript.Shell; foreach ($folder in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) { $link = $shell.CreateShortcut((Join-Path $folder 'AstroLapse.lnk')); $link.TargetPath = $env:APP + '\python\pythonw.exe'; $link.Arguments = [char]34 + $env:APP + '\main.py' + [char]34; $link.WorkingDirectory = $env:APP; $link.IconLocation = $env:APP + '\astrolapse\resources\app.ico'; $link.Description = 'AstroLapse timelapse editor'; $link.Save() }"
if errorlevel 1 echo  [CANH BAO] Khong tao duoc shortcut. Mo AstroLapse bang "%APP%\AstroLapse.cmd".

echo  [4/4] Dang ky trong Settings ^> Apps de go cai dat...
reg add "%KEY%" /v DisplayName /d "AstroLapse" /f >nul
reg add "%KEY%" /v DisplayVersion /d "@VERSION@" /f >nul
reg add "%KEY%" /v Publisher /d "AstroLapse project" /f >nul
reg add "%KEY%" /v DisplayIcon /d "%APP%\astrolapse\resources\app.ico" /f >nul
reg add "%KEY%" /v InstallLocation /d "%APP%" /f >nul
reg add "%KEY%" /v UninstallString /d "\"%APP%\GoCaiDat.cmd\"" /f >nul
reg add "%KEY%" /v URLInfoAbout /d "https://github.com/KhanhHuynh2010/AstroTimelapse" /f >nul
reg add "%KEY%" /v EstimatedSize /t REG_DWORD /d @SIZE_KB@ /f >nul
reg add "%KEY%" /v NoModify /t REG_DWORD /d 1 /f >nul
reg add "%KEY%" /v NoRepair /t REG_DWORD /d 1 /f >nul

echo.
echo  XONG! AstroLapse da duoc cai. Mo bang shortcut "AstroLapse" tren Desktop
echo  hoac trong Start Menu. Go cai dat: Settings ^> Apps, hoac chay GoCaiDat.cmd.
echo.
choice /c YN /m " Mo AstroLapse ngay bay gio"
if errorlevel 2 exit /b 0
start "" "%APP%\python\pythonw.exe" "%APP%\main.py"
exit /b 0

:notunpacked
echo  [LOI] Khong thay thu muc "files". Hay GIAI NEN file zip ra truoc roi moi chay CaiDat.cmd.
pause
exit /b 1
