@echo off
rem Double-click launcher for the graphical editor.
rem Extra arguments are forwarded, e.g.  noviceopc-gui.bat --lang en --case dense_lines
setlocal
call "%~dp0noviceopc.bat" gui %*
if errorlevel 1 pause
exit /b %ERRORLEVEL%
