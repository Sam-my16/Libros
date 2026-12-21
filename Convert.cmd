@echo off
setlocal
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo Python environment missing. See README.md for installation instructions.
    pause
    exit /b 1
)
choice /C MPE /M "Output: [M] Markdown, [P] PDF, [E] EPUB" /N
if errorlevel 255 exit /b 1
if errorlevel 3 (set "FORMAT=--epub") else if errorlevel 2 (set "FORMAT=--pdf") else if errorlevel 1 (set "FORMAT=--md") else exit /b 1
"%PYTHON%" "%~dp0books.py" %FORMAT% %*
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
