@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo [install] 正在启动 PowerShell 安装脚本 ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo [install] 完成。
) else (
    echo [install] 失败，退出码 %RC%，请查看上方红色提示。
)
pause
exit /b %RC%
