@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -B app.py --demo %*
if errorlevel 1 pause
