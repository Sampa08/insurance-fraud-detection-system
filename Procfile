web: python manage.py migrate --noinput && python manage.py collectstatic --noinput && gunicorn --workers 2 --threads 2 --bind 0.0.0.0:${PORT:-8000} --timeout 120 fraud_detection_system.wsgi
