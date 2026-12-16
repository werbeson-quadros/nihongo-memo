@echo off
chcp 65001 >nul
title Nihongo MEMO
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto semPython

if exist "web\fonts\completo-v2.txt" goto rodar
echo Baixando as 20 fontes japonesas - so acontece na primeira vez...
%PY% baixar_fontes.py
echo.

:rodar
if exist "web\dados\kanji.json" goto servidor
echo Baixando o dicionario de kanji - so acontece na primeira vez...
%PY% baixar_kanji.py
echo.

:servidor
%PY% servidor.py
pause
exit /b

:semPython
echo Python nao foi encontrado.
echo Instale em https://www.python.org/downloads/
echo e marque a opcao "Add python.exe to PATH" durante a instalacao.
pause
