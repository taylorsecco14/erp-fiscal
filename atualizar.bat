@echo off
setlocal
cd /d "%~dp0"
title Atualizar o ERP Fiscal
echo Feche a janela do ERP Fiscal antes de continuar.
pause

echo Fazendo copia de seguranca antes de atualizar...
".venv\Scripts\python.exe" manage.py backup_banco || goto erro

where git >nul 2>nul
if errorlevel 1 (
  echo Git nao encontrado neste computador.
  goto erro
)
git pull --ff-only || goto erro
".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet --disable-pip-version-check || goto erro
".venv\Scripts\python.exe" manage.py migrate --no-input || goto erro
".venv\Scripts\python.exe" manage.py collectstatic --no-input -v 0 || goto erro
".venv\Scripts\python.exe" manage.py configurar_secco >nul || goto erro

echo.
echo Atualizado. Pode abrir o sistema pelo atalho.
pause
exit /b 0

:erro
echo.
echo A atualizacao parou. Veja a mensagem acima. O banco tem copia de seguranca na pasta de backups.
pause
exit /b 1
