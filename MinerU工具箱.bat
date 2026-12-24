@echo off
title MinerU Toolbox
rem 【2026-12 便携化】用 %~dp0 推到批处理所在目录，不再写死盘符/路径。
rem 这个 bat 就在项目根目录，和 mineru_gui.py / env\ 同级。
cd /d "%~dp0"
set "MINERU_ROOT=%~dp0"
if "%MINERU_ROOT:~-1%"=="\" set "MINERU_ROOT=%MINERU_ROOT:~0,-1%"
set "MINERU_HOME=%~dp0home"
set "MINERU_GUI=%~dp0mineru_gui.py"

rem 运行时两种布局：venv 在 env\Scripts\pythonw.exe；离线便携版在 env\pythonw.exe
set "MINERU_PYW=%~dp0env\Scripts\pythonw.exe"
if not exist "%MINERU_PYW%" set "MINERU_PYW=%~dp0env\pythonw.exe"
if not exist "%MINERU_PYW%" goto :noenv
if not exist "%MINERU_GUI%" goto :nogui

start "" "%MINERU_PYW%" "%MINERU_GUI%"
exit /b 0

:noenv
echo [ERROR] Python not found: %MINERU_PYW%
echo.
echo The MinerU environment may have been moved or deleted.
echo Please run install.bat (online install) or re-extract the offline package.
pause
exit /b 1

:nogui
echo [ERROR] GUI script not found: %MINERU_GUI%
echo.
pause
exit /b 1
