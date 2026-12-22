
@echo off
title FG DJ STUDIO

cd /d "%~dp0"

echo ========================================
echo       FG DJ STUDIO
echo ========================================
echo.

python main.py

if errorlevel 1 (
    echo.
    echo Si e' verificato un errore durante l'avvio.
    pause
)
