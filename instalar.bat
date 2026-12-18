@echo off
setlocal
cd /d "%~dp0"
title Instalacao do ERP Fiscal
echo.
echo === Instalando o ERP Fiscal ===
echo.

set "PYEXE="
for %%V in (3.13 3.12 3) do (
  if not defined PYEXE (
    py -%%V --version >nul 2>nul && set "PYEXE=py -%%V"
  )
)
if not defined PYEXE (
  echo Python nao encontrado.
  echo Instale o Python 3.13 em https://www.python.org/downloads/
  echo e marque a opcao "Add python.exe to PATH". Depois rode este arquivo de novo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Criando o ambiente do sistema com %PYEXE% ...
  %PYEXE% -m venv .venv || goto erro
)
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)"
if errorlevel 1 (
  echo O sistema precisa do Python 3.12 ou mais novo.
  echo Instale o 3.13 em https://www.python.org/downloads/, apague a pasta .venv e rode de novo.
  pause
  exit /b 1
)

echo Instalando componentes (pode levar alguns minutos)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet --disable-pip-version-check
".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet --disable-pip-version-check || goto erro

".venv\Scripts\python.exe" manage.py instalar_local || goto erro

echo Criando o atalho "ERP Fiscal" na Area de Trabalho...
powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'ERP Fiscal.lnk')); $s.TargetPath='%~dp0iniciar.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%SystemRoot%\System32\shell32.dll,21'; $s.Save()"

echo.
echo Pronto! Use o atalho "ERP Fiscal" na Area de Trabalho para abrir o sistema.
pause
exit /b 0

:erro
echo.
echo Algo deu errado na instalacao. Veja a mensagem acima.
pause
exit /b 1
