# Deployment Guide - Insurance Fraud Detection System

## Quick Start (Development)

### Linux/macOS
```bash
./run.sh
```

### Windows
```cmd
run.bat
```

Or manually:
```bash
source venv/bin/activate
python manage.py runserver
```

Access: `http://localhost:8000/claims/`

---

## Production Deployment

### 1. Environment Setup

Create a `.env` file (never commit this!):
```bash
cp .env.example .env
# Edit .env with your production values
```

### 2. Configure Settings for Production

Edit `fraud_detection_system/settings.py`:

```python
import os
from pathlib import Path

DEBUG = os.getenv('DEBUG', 'False') == 'True'
SECRET_KEY = os.getenv('SECRET_KEY')
ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', '').split(',')

# PostgreSQL Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME'),
        'USER': os.getenv('DB_USER'),
        'PASSWORD': os.getenv('DB_PASSWORD'),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '5432'),
    }
}

# Security Settings
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Static and Media Files
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'
```

### 3. Collect Static Files

```bash
python manage.py collectstatic --no-input
```

### 4. Create Superuser

```bash
python manage.py createsuperuser
```

### 5. Run Migrations

```bash
python manage.py migrate
```

---

## Deployment Options

### A. Heroku Deployment

#### 1. Install Heroku CLI
```bash
curl https://cli.heroku.com/install.sh | sh
heroku login
```

#### 2. Create Heroku App
```bash
heroku create your-app-name
```

#### 3. Add PostgreSQL
```bash
heroku addons:create heroku-postgresql:standard-0
```

#### 4. Create Procfile
```bash
cat > Procfile << EOF
web: gunicorn fraud_detection_system.wsgi
release: python manage.py migrate
EOF
```

#### 5. Install Gunicorn
```bash
pip install gunicorn
pip freeze > requirements.txt
```

#### 6. Set Environment Variables
```bash
heroku config:set SECRET_KEY='your-secret-key'
heroku config:set ALLOWED_HOSTS='your-app-name.herokuapp.com'
heroku config:set DEBUG='False'
```

#### 7. Deploy
```bash
git push heroku main
heroku open
```

---

### B. AWS EC2 Deployment

#### 1. Launch EC2 Instance
- Ubuntu 20.04 LTS
- Security group: Allow ports 22, 80, 443

#### 2. Connect and Setup
```bash
ssh -i your-key.pem ubuntu@your-instance-ip

# Update system
sudo apt-get update && sudo apt-get upgrade -y

# Install dependencies
sudo apt-get install -y python3-pip python3-venv postgresql postgresql-contrib nginx

# Clone repository
git clone https://github.com/your-repo/fraud-detection.git
cd fraud-detection
```

#### 3. Setup Django
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

#### 4. Configure PostgreSQL
```bash
sudo -u postgres psql << SQL
CREATE DATABASE fraud_detection_db;
CREATE USER fraud_user WITH PASSWORD 'secure_password';
ALTER ROLE fraud_user SET client_encoding TO 'utf8';
GRANT ALL PRIVILEGES ON DATABASE fraud_detection_db TO fraud_user;
SQL
```

#### 5. Setup Gunicorn
```bash
pip install gunicorn
gunicorn --bind 0.0.0.0:8000 fraud_detection_system.wsgi
```

#### 6. Configure Nginx
```bash
sudo nano /etc/nginx/sites-available/fraud-detection
```

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location /static/ {
        alias /home/ubuntu/fraud-detection/staticfiles/;
    }

    location /media/ {
        alias /home/ubuntu/fraud-detection/media/;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/fraud-detection /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```

#### 7. Setup SSL (Let's Encrypt)
```bash
sudo apt-get install certbot python3-certbot-nginx
sudo certbot --nginx -d your-domain.com
```

#### 8. Create Systemd Service
```bash
sudo nano /etc/systemd/system/fraud-detection.service
```

```ini
[Unit]
Description=Fraud Detection Django App
After=network.target

[Service]
Type=notify
User=ubuntu
WorkingDirectory=/home/ubuntu/fraud-detection
ExecStart=/home/ubuntu/fraud-detection/venv/bin/gunicorn \
          --workers 3 \
          --bind unix:/home/ubuntu/fraud-detection/gunicorn.sock \
          fraud_detection_system.wsgi

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl start fraud-detection
sudo systemctl enable fraud-detection
```

---

### C. Docker Deployment

#### 1. Create Dockerfile
```dockerfile
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y postgresql-client

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "fraud_detection_system.wsgi"]
```

#### 2. Create docker-compose.yml
```yaml
version: '3.8'

services:
  db:
    image: postgres:15
    environment:
      POSTGRES_DB: fraud_detection_db
      POSTGRES_USER: fraud_user
      POSTGRES_PASSWORD: secure_password
    volumes:
      - db_data:/var/lib/postgresql/data

  web:
    build: .
    command: >
      sh -c "python manage.py migrate &&
             python manage.py runserver 0.0.0.0:8000"
    ports:
      - "8000:8000"
    environment:
      - DATABASE_URL=postgresql://fraud_user:secure_password@db:5432/fraud_detection_db
      - DEBUG=False
    depends_on:
      - db
    volumes:
      - .:/app

volumes:
  db_data:
```

#### 3. Run Docker
```bash
docker-compose up --build
```

---

## Monitoring & Maintenance

### 1. Logs
```bash
# Django logs
tail -f /var/log/fraud-detection/app.log

# Nginx logs
tail -f /var/log/nginx/access.log
tail -f /var/log/nginx/error.log
```

### 2. Database Backups
```bash
# Backup
pg_dump -U fraud_user fraud_detection_db > backup_$(date +%Y%m%d_%H%M%S).sql

# Restore
psql -U fraud_user fraud_detection_db < backup.sql
```

### 3. Performance Monitoring
```bash
# Monitor server resources
watch -n 1 free -h
watch -n 1 "ps aux | grep gunicorn"

# Database connections
sudo -u postgres psql -c "SELECT datname, count(*) FROM pg_stat_activity GROUP BY datname;"
```

---

## Security Checklist

- [ ] Set `DEBUG = False`
- [ ] Use strong `SECRET_KEY`
- [ ] Configure `ALLOWED_HOSTS`
- [ ] Enable SSL/HTTPS
- [ ] Set secure database password
- [ ] Configure CSRF protection
- [ ] Enable security headers
- [ ] Setup backup strategy
- [ ] Monitor logs regularly
- [ ] Keep dependencies updated
- [ ] Use environment variables for secrets
- [ ] Configure firewall rules
- [ ] Setup email notifications

---

## Scaling Considerations

1. **Database**: Use read replicas for read-heavy workloads
2. **Caching**: Implement Redis for session and query caching
3. **Static Files**: Use CDN (CloudFront, Cloudflare)
4. **Load Balancing**: Use multiple Gunicorn workers
5. **Monitoring**: Setup alerts with Sentry or New Relic

---

## Troubleshooting

### Connection Refused
```bash
# Check if service is running
systemctl status fraud-detection

# Check ports
netstat -tlnp | grep 8000
```

### Database Connection Error
```bash
# Test connection
psql -U fraud_user -h localhost -d fraud_detection_db
```

### Static Files Not Loading
```bash
python manage.py collectstatic --clear --no-input
```

### Permission Denied
```bash
# Fix file permissions
sudo chown -R ubuntu:ubuntu /home/ubuntu/fraud-detection
sudo chmod -R 755 /home/ubuntu/fraud-detection
```

---

For more help, refer to Django documentation: https://docs.djangoproject.com/
