@echo off
title Gasoil Telemetry - Detener Docker
cd /d "%~dp0"
echo ============================================================
echo Deteniendo todos los contenedores de Gasoil...
echo ============================================================
docker compose down
echo.
echo Contenedores detenidos correctamente.
pause

