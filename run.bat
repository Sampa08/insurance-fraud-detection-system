@echo off
REM Quick Start Guide - Insurance Fraud Detection System (Windows)

echo.
echo ==================================================
echo Insurance Fraud Detection System - Quick Start
echo ==================================================
echo.

REM Check if venv exists
if not exist "venv" (
    echo Creating virtual environment...
    python -m venv venv
)

REM Activate virtual environment
echo Activating virtual environment...
call venv\Scripts\activate.bat

REM Install dependencies
echo Installing dependencies...
pip install -r requirements.txt >nul 2>&1

REM Check database
if not exist "db.sqlite3" (
    echo Setting up database...
    python manage.py migrate >nul 2>&1
    python manage.py createsuperuser --noinput --username admin --email admin@example.com 2>nul
)

REM Start server
echo.
echo ==================================================
echo Starting Django development server...
echo ==================================================
echo.
echo Access the application:
echo    Main App:     http://localhost:8000/claims/
echo    Admin Panel:  http://localhost:8000/admin/
echo.
echo Default Admin Credentials:
echo    Username: admin
echo    Password: admin123
echo.
echo Press Ctrl+C to stop the server
echo ==================================================
echo.

REM Run server
python manage.py runserver
