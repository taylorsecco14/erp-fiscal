@echo off
cd /d "%~dp0"
title ERP Fiscal - deixe esta janela aberta
if not exist ".venv\Scripts\python.exe" (
  echo O sistema ainda nao foi instalado. Rode o instalar.bat primeiro.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" manage.py iniciar
if errorlevel 1 pause
