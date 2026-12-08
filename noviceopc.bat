@echo off
rem Run NoviceOPC straight from this checkout, no installation needed:
rem     noviceopc.bat gui            start the editor
rem     noviceopc.bat demo           run the teaching cases
rem     noviceopc.bat selftest       physics self-checks
rem     noviceopc.bat bench          drag-edge preview benchmark
rem The first interpreter that can import the dependencies is used; set
rem NOVICEOPC_PYTHON to force a specific one.
setlocal
set "ROOT=%~dp0"
set "PYTHONPATH=%ROOT%src;%PYTHONPATH%"
set "PROBE=import numpy, scipy, shapely, contourpy, gdstk, PySide6"

call :probe "%NOVICEOPC_PYTHON%"
call :probe "%CONDA_PREFIX%\envs\noviceopc\python.exe"
call :probe "%USERPROFILE%\miniconda3\envs\noviceopc\python.exe"
call :probe "%USERPROFILE%\anaconda3\envs\noviceopc\python.exe"
call :probe "python"
call :probe "py"

if not defined PY (
    echo No Python with the NoviceOPC dependencies was found. 1>&2
    echo Install them with:  python -m pip install -e "%ROOT%." 1>&2
    echo or point NOVICEOPC_PYTHON at an interpreter that has them. 1>&2
    exit /b 9009
)

"%PY%" -m noviceopc %*
exit /b %ERRORLEVEL%

:probe
if defined PY exit /b 0
"%~1" -c "%PROBE%" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b 0
