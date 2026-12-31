@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PY=python.exe"
where python.exe >nul 2>nul
if errorlevel 1 set "PY=py.exe -3"
echo [1/2] Running offline tests in temporary workspaces...
%PY% -B -X utf8 -m unittest discover -s tests -v
if errorlevel 1 goto failed
echo [2/2] Checking 50 workflows, three times, with scripted responses...
%PY% -B -X utf8 -u evaluate.py --repeat 3
if errorlevel 1 goto failed
echo All offline checks passed. Reports are in eval-results.
if not defined MUSE_TEST_NO_PAUSE pause
exit /b 0
:failed
echo A check failed. See the log above.
if not defined MUSE_TEST_NO_PAUSE pause
exit /b 1
