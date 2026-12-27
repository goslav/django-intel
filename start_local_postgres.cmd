@echo off
setlocal
set "pgroot=%LOCALAPPDATA%\VehicleIntel"
if not exist "%pgroot%\postgresql.enabled" exit /b 0
if /i "%VEHICLE_DB%"=="sqlite" exit /b 0
"%pgroot%\pgsql\bin\pg_ctl.exe" status -D "%pgroot%\data" >nul 2>&1
if not errorlevel 1 exit /b 0
"%pgroot%\pgsql\bin\pg_ctl.exe" start -D "%pgroot%\data" -l "%pgroot%\postgres.log" -w
exit /b %errorlevel%
