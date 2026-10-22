@echo off
title Frontend Gasoil PWA (Puerto 3000)
cd /d "%~dp0frontend"
echo ============================================================
echo Verificando puerto 3000...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :3000 ^| findstr LISTENING') do (
    echo Liberando puerto 3000 ocupado por PID %%a...
    taskkill /F /PID %%a >nul 2>&1
)
echo Iniciando Frontend Next.js PWA en http://localhost:3000
echo ============================================================
npm run dev
pause
