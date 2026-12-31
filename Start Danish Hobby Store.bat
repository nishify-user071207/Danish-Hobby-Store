@echo off
title Danish Hobby Store
cd /d "%~dp0"
echo Starting Danish Hobby Store...
echo Your browser will open in a moment.
echo To stop the store, simply close this black window.
echo.
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:5000"
python app.py
pause
