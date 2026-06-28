@echo off
title Forza Skill Farm

:: ---- self-elevate to Administrator (UAC prompt) ----
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

:: ---- now running elevated; jump to this file's folder ----
cd /d "%~dp0"

python forza_skillfarm.py

echo.
echo Program ended.
pause
