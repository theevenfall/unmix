@echo off
REM Start stem_remover and open it in a window of its own (Chrome or Edge, full
REM screen; else the default browser); if it is already running, just open it.
REM The server checks ffmpeg and the port itself. This console runs minimized
REM (it starts itself again that way); closing it stops the server.
if /i not "%~1"=="--minimized" (
    start "unMIX" /min cmd /c ""%~f0" --minimized %*"
    exit /b
)
cd /d "%~dp0"
set STEM_REMOVER_OPEN=1
set ARGS=
:args
shift
if "%~1"=="" goto run
set ARGS=%ARGS% %1
goto args
:run
uv run stem-remover%ARGS%
if errorlevel 1 pause
