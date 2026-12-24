@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "TARGET_DIR=%LOCALAPPDATA%\Programs\ColliderTalk"
set "ZIP_PATH=%SCRIPT_DIR%ColliderTalk.zip"

if not exist "%ZIP_PATH%" (
    echo ColliderTalk.zip was not found.
    pause
    exit /b 1
)

rem Close the app so Windows releases the locked exe in the target folder.
taskkill /IM ColliderTalk.exe /F >nul 2>&1

set /a tries=0
:remove_old
if not exist "%TARGET_DIR%" goto target_ready
rmdir /s /q "%TARGET_DIR%" 2>nul
if not exist "%TARGET_DIR%" goto target_ready
set /a tries+=1
if %tries% GEQ 10 goto remove_failed
timeout /t 1 /nobreak >nul
taskkill /IM ColliderTalk.exe /F >nul 2>&1
goto remove_old

:remove_failed
echo ColliderTalk could not be closed or removed from %TARGET_DIR%.
echo Close ColliderTalk and run this installer again.
pause
exit /b 1

:target_ready
mkdir "%TARGET_DIR%" >nul 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%ZIP_PATH%' -DestinationPath '%TARGET_DIR%' -Force"
if errorlevel 1 (
    echo Failed to extract ColliderTalk files.
    pause
    exit /b 1
)

set "APP_EXE=%TARGET_DIR%\ColliderTalk.exe"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $sm=[Environment]::GetFolderPath('Programs'); $desk=[Environment]::GetFolderPath('Desktop'); foreach($pair in @(@($sm,'ColliderTalk.lnk'), @($desk,'ColliderTalk.lnk'))) { $lnk=$ws.CreateShortcut((Join-Path $pair[0] $pair[1])); $lnk.TargetPath='%APP_EXE%'; $lnk.WorkingDirectory=(Split-Path '%APP_EXE%'); $lnk.Description='ColliderTalk by Techno Collider/Blazy Enterprises'; $lnk.Save() }"

start "" "%APP_EXE%"
exit /b 0
