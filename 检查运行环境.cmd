@echo off
setlocal
chcp 65001 >nul
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio.ps1" check
if errorlevel 1 (
 if not defined STUDIO_NO_BROWSER pause
 exit /b 1
)
if not defined STUDIO_NO_BROWSER pause
