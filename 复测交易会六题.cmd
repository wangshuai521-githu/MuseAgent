@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PY=python.exe"
where python.exe >nul 2>nul
if errorlevel 1 set "PY=py.exe -3"
echo Running six exhibition tasks with local Qwen and temporary sample files.
echo No external requests. Only valid sample drafts will be approved in temporary folders.
%PY% -B -X utf8 -u reproduce.py
set "RESULT=%errorlevel%"
if not defined MUSE_TEST_NO_PAUSE pause
exit /b %RESULT%
