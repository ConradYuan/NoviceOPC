@echo off
rem Thin wrapper: run.py probes for an interpreter that has the dependencies, on any platform.
rem     noviceopc.bat gui            start the editor
rem     noviceopc.bat demo           run the teaching cases
rem     noviceopc.bat nodes          list the process-node presets
rem     noviceopc.bat selftest       physics self-checks
rem     noviceopc.bat bench          drag-edge preview benchmark
setlocal
set "RUN=%~dp0run.py"
where python >nul 2>nul
if errorlevel 1 (
    py -3 "%RUN%" %*
    exit /b %ERRORLEVEL%
)
python "%RUN%" %*
exit /b %ERRORLEVEL%
