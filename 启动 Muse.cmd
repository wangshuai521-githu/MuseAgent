@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
where python.exe >nul 2>nul
if errorlevel 1 goto usepy
python.exe -B -X utf8 "start.py"
goto done
:usepy
py.exe -3 -B -X utf8 "start.py"
:done
if errorlevel 1 pause
endlocal
