@echo off
chcp 65001 >nul
cd /d "%~dp0"
title MinerU 工具箱 · 安装
set "PY=%~dp0env\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0env\python.exe"
if not exist "%PY%" (
  echo [错误] 找不到内置 Python：env\python.exe
  echo 请确认已把整个压缩包完整解压，再双击本文件。
  pause
  exit /b 1
)
"%PY%" "%~dp0tools\install_offline.py" %*
echo.
pause
exit /b %ERRORLEVEL%
