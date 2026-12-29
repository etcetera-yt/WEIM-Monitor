@echo off
title WEIM monitor updater
cd /d "%~dp0"
start "" "WEIM_RSE_Monitor.html"
where python >nul 2>nul && goto run
echo Python was not found. Install Python 3.9 or later, then run this again.
pause
exit /b 1
:run
python update_data.py
pause
