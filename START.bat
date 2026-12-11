@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Clipping v2 khulche ... (ei kalo window 2 second por nije bondho hobe)
set PYTHONPATH=%~dp0engine
where pythonw >nul 2>nul && (start "" pythonw engine\app.py) || (start "" python engine\app.py)
timeout /t 2 >nul
