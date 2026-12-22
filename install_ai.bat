@echo off
title FG DJ STUDIO - MODELLO AI
setlocal
cd /d "%~dp0"
if exist "installato.txt" (
  if not exist "%LOCALAPPDATA%\FG DJ STUDIO" mkdir "%LOCALAPPDATA%\FG DJ STUDIO"
  cd /d "%LOCALAPPDATA%\FG DJ STUDIO"
)

set "VERSIONE=v0.40.25"
set "OLLAMA_HOST=127.0.0.1:11435"
set "OLLAMA_MODELS=%CD%\ollama\models"

echo ==================================================
echo   Installa il modello AI per conversare in chat,
echo   dentro la cartella "ollama" di questa app.
echo   Programma: Ollama (gratuito, circa 2 GB)
echo   Modello:   qwen3.5:4b (circa 3-4 GB)
echo   Chiudi l'app prima di continuare.
echo ==================================================
echo.
pause

if exist "ollama\ollama.exe" goto modello

if not exist ollama mkdir ollama
echo Scarico Ollama...
curl.exe -fL -o "ollama\ollama.zip" "https://github.com/ollama/ollama/releases/download/%VERSIONE%/ollama-windows-amd64.zip"
if errorlevel 1 goto errore
echo Estraggo i file...
"%SystemRoot%\System32\tar.exe" -xf "ollama\ollama.zip" -C ollama
if errorlevel 1 goto errore
del "ollama\ollama.zip"
if not exist "ollama\ollama.exe" goto errore

:modello
echo.
echo Scarico il modello...
start "Ollama" /min "ollama\ollama.exe" serve
ping -n 6 127.0.0.1 >nul
"ollama\ollama.exe" pull qwen3.5:4b
set "ESITO=%errorlevel%"
powershell -NoProfile -Command "Get-Process ollama -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq (Join-Path $PWD 'ollama\ollama.exe') } | Stop-Process -Force"
if not "%ESITO%"=="0" goto errore

echo.
echo FATTO! Avvia start.bat: in chat vedrai "Modello AI attivo".
pause
exit /b 0

:errore
echo.
echo Installazione non riuscita: controlla la connessione e riprova.
pause
exit /b 1
