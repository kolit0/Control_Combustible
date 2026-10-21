@echo off
title Backend Gasoil API (Puerto 8000)
cd /d "%~dp0backend"
echo ============================================================
echo Iniciando Backend FastAPI en http://localhost:8000
echo Documentacion interactiva Swagger: http://localhost:8000/docs
echo ============================================================
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
pause

