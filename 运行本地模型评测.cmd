@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PY=python.exe"
where python.exe >nul 2>nul
if errorlevel 1 set "PY=py.exe -3"
echo Checking 50 workflows, three times, with local Qwen where needed.
echo Temporary workspaces only. No external model calls. This takes several minutes.
%PY% -B -X utf8 -u evaluate.py --local --repeat 3
if errorlevel 1 goto failed
echo All checks passed. Reports are in eval-results.
if not defined MUSE_TEST_NO_PAUSE pause
exit /b 0
:failed
echo A check failed. See the log above. The local model requires the full package.
if not defined MUSE_TEST_NO_PAUSE pause
exit /b 1
