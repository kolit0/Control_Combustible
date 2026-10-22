@echo off
title Backend Gasoil API (Puerto 8000)
cd /d "%~dp0backend"
echo ============================================================
echo Verificando puerto 8000...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000 ^| findstr LISTENING') do (
    echo Liberando puerto 8000 ocupado por PID %%a...
    taskkill /F /PID %%a >nul 2>&1
)
echo Iniciando Backend FastAPI en http://localhost:8000
echo Documentacion interactiva Swagger: http://localhost:8000/docs
echo ============================================================
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
pause
