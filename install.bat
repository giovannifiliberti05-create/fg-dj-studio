
@echo off
title FG DJ STUDIO - INSTALLAZIONE

cd /d "%~dp0"

echo ========================================
echo       FG DJ STUDIO
echo          INSTALLAZIONE
echo ========================================
echo.

python --version
if errorlevel 1 (
    echo ERRORE: Python non trovato.
    echo Installa Python 3.11 e riprova.
    pause
    exit /b 1
)

echo.
echo Aggiornamento pip...
python -m pip install --upgrade pip

echo.
echo Installazione delle librerie...
python -m pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo ERRORE DURANTE L'INSTALLAZIONE.
    pause
    exit /b 1
)

echo.
echo INSTALLAZIONE COMPLETATA!
pause
