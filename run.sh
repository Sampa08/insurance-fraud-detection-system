#!/bin/bash
# Quick Start Guide - Insurance Fraud Detection System

echo "🚀 Insurance Fraud Detection System - Quick Start"
echo "=================================================="
echo ""

# Use system Python with venv's site-packages (exFAT drive — no executable bits)
VENV_SITE="$(pwd)/venv/lib/python3.12/site-packages"
export PYTHONPATH="$VENV_SITE"
PY="python3"

# Check database
if [ ! -f "db.sqlite3" ]; then
    echo "🗄️  Setting up database..."
    $PY manage.py migrate > /dev/null 2>&1
    $PY manage.py createsuperuser --noinput --username admin --email admin@example.com 2>/dev/null || true
fi

# Free port 8000 if already in use
PORT=8000
if lsof -Pi :$PORT -sTCP:LISTEN -t > /dev/null 2>&1; then
    echo "⚠️  Port $PORT is in use. Stopping existing process..."
    lsof -ti :$PORT | xargs kill -9 > /dev/null 2>&1
    sleep 1
    echo "✅ Port $PORT is now free."
fi

# Start server
echo ""
echo "✅ Starting Django development server..."
echo ""
echo "=================================================="
echo "🌐 Access the application:"
echo "   Main App:            http://localhost:8000/"
echo "   Employee Portal:     http://localhost:8000/internal/"
echo "   Admin Panel:         http://localhost:8000/admin/"
echo "=================================================="
echo ""
echo "📝 Default Admin Credentials:"
echo "   Username: admin"
echo "   Password: admin123"
echo ""
echo "Press Ctrl+C to stop the server"
echo "=================================================="
echo ""

# Run server
$PY manage.py runserver
