@echo off
REM Starts the backend and frontend in two separate windows. Keep both windows open.
cd /d "%~dp0"
start "Backend - port 8000" cmd /k "cd backend && uvicorn app.main:app --port 8000"
start "Frontend - port 5173" cmd /k "cd frontend && npm run dev"
timeout /t 6 /nobreak >nul
start http://localhost:5173
