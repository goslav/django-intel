@echo off
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
call start_local_postgres.cmd
if errorlevel 1 exit /b 1
if not exist "logs" mkdir "logs"
"%~dp0.venv\Scripts\python.exe" manage.py refresh_active_dealers >> "%~dp0logs\dealer_snapshots.log" 2>&1
exit /b %errorlevel%
