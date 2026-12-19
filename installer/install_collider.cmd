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

if exist "%TARGET_DIR%" (
    rmdir /s /q "%TARGET_DIR%"
)

mkdir "%TARGET_DIR%" >nul 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%ZIP_PATH%' -DestinationPath '%TARGET_DIR%' -Force"
if errorlevel 1 (
    echo Failed to extract ColliderTalk files.
    pause
    exit /b 1
)

set "APP_EXE=%TARGET_DIR%\ColliderTalk\ColliderTalk.exe"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $sm=[Environment]::GetFolderPath('Programs'); $desk=[Environment]::GetFolderPath('Desktop'); foreach($pair in @(@($sm,'ColliderTalk.lnk'), @($desk,'ColliderTalk.lnk'))) { $lnk=$ws.CreateShortcut((Join-Path $pair[0] $pair[1])); $lnk.TargetPath='%APP_EXE%'; $lnk.WorkingDirectory=(Split-Path '%APP_EXE%'); $lnk.Description='ColliderTalk by Techno Collider/Blazy Enterprises'; $lnk.Save() }"

start "" "%APP_EXE%"
exit /b 0
