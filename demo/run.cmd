@echo off
rem Demo screen launcher for Windows, same as demo/run.sh. Double-click works. See demo/README.md
rem   demo\run.cmd [--port 18095]    practice zone (synthetic data)
rem   demo\run.cmd --fake            screen flow only, no cluster
rem Keep this file ASCII: cmd reads it with the console code page.
setlocal
set "ROOT=%~dp0.."

where uv >nul 2>&1
if errorlevel 1 (
    echo error: uv not found. Install uv and open a new window.
    goto :fail
)

rem Python would pick the WSL "bash", so hand the Git Bash path to the fault scripts
set "CHAOS_BASH="
for /f "delims=" %%G in ('where git 2^>nul') do (
    if not defined CHAOS_BASH if exist "%%~dpG..\bin\bash.exe" set "CHAOS_BASH=%%~dpG..\bin\bash.exe"
    if not defined CHAOS_BASH if exist "%%~dpG..\..\bin\bash.exe" set "CHAOS_BASH=%%~dpG..\..\bin\bash.exe"
)
if not defined CHAOS_BASH if exist "%ProgramFiles%\Git\bin\bash.exe" set "CHAOS_BASH=%ProgramFiles%\Git\bin\bash.exe"
if not defined CHAOS_BASH (
    echo %* | findstr /c:"--fake" >nul
    if errorlevel 1 (
        echo error: Git Bash not found. Install Git for Windows, or try: demo\run.cmd --fake
        goto :fail
    )
)

set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
uv run --frozen --quiet --project "%ROOT%\ops-agent" python "%ROOT%\demo\server.py" %*
if errorlevel 1 goto :fail
exit /b 0

:fail
rem keep the window open when started by double-click
pause
exit /b 1
