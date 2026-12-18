@echo off
chcp 65001 >nul
title Instalar Irodori-TTS
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_irodori.ps1"
echo.
pause
