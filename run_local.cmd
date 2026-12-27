@echo off
setlocal
cd /d "%~dp0"
call start_local_postgres.cmd
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8000 --noreload
