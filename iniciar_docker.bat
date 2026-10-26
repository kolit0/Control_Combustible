@echo off
title Gasoil Telemetry - Vencatalyst (Iniciar Sistema Completo con Docker)
cd /d "%~dp0"

echo ============================================================
echo 1. Verificando y liberando puertos en Windows (3000, 8000, 6379, 6380)...
echo ============================================================
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :3000 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :6379 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :6380 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)

echo ============================================================
echo 2. Deteniendo contenedores externos que puedan colisionar...
echo ============================================================
docker stop vencatalyst-redis vencatalyst-postgres vencatalyst-servicio-api >nul 2>&1

echo ============================================================
echo 3. Construyendo y Levantando Contenedores Gasoil Vencatalyst...
echo ============================================================
docker compose up -d --build

echo.
echo ============================================================
echo Estado actual de los contenedores:
docker compose ps
echo ============================================================
echo.
echo Todo funcionando correctamente! Accede desde tu navegador:
echo   - Plataforma Vencatalyst: http://localhost:3000
echo   - Backend Swagger API:    http://localhost:8000/docs
echo   - MinIO Console (S3):     http://localhost:9001
echo ============================================================
echo.
echo Presiona cualquier tecla para finalizar este script (los contenedores continuaran corriendo en Docker)...
pause >nul
