# PostgreSQL Setup Guide

## Installation

### On Ubuntu/Debian
```bash
sudo apt-get update
sudo apt-get install postgresql postgresql-contrib
```

### On macOS (Homebrew)
```bash
brew install postgresql
brew services start postgresql
```

### On Windows
Download installer from: https://www.postgresql.org/download/windows/

## Create Database and User

### Connect to PostgreSQL
```bash
sudo -u postgres psql
```

### Create Database
```sql
CREATE DATABASE fraud_detection_db;
```

### Create User
```sql
CREATE USER fraud_user WITH PASSWORD 'secure_password_here';
```

### Grant Privileges
```sql
ALTER ROLE fraud_user SET client_encoding TO 'utf8';
ALTER ROLE fraud_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE fraud_user SET default_transaction_deferrable TO on;
ALTER ROLE fraud_user SET timezone TO 'UTC';
GRANT ALL PRIVILEGES ON DATABASE fraud_detection_db TO fraud_user;
```

### Exit PostgreSQL
```sql
\q
```

## Update Django Settings

Edit `fraud_detection_system/settings.py`:

```python
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'fraud_detection_db',
        'USER': 'fraud_user',
        'PASSWORD': 'secure_password_here',
        'HOST': 'localhost',
        'PORT': '5432',
    }
}
```

## Run Migrations

```bash
source venv/bin/activate
python manage.py migrate
```

## Create Superuser

```bash
python manage.py createsuperuser
```

## Start Development Server

```bash
python manage.py runserver
```

## Verify Connection

```bash
python manage.py dbshell
```

## Backup Database

### Backup
```bash
pg_dump -U fraud_user fraud_detection_db > backup.sql
```

### Restore
```bash
psql -U fraud_user fraud_detection_db < backup.sql
```

## Common Issues

### Connection Refused
- Ensure PostgreSQL service is running
- Check if port 5432 is accessible
- Verify user credentials

### psycopg2 Import Error
```bash
pip install psycopg2-binary
```

### Permission Denied
```bash
sudo -u postgres psql
GRANT ALL PRIVILEGES ON DATABASE fraud_detection_db TO fraud_user;
```

## Performance Tuning

### Create Indexes
```python
# In your models.py
class Meta:
    indexes = [
        models.Index(fields=['claim_number']),
        models.Index(fields=['status']),
        models.Index(fields=['created_at']),
    ]
```

### Connection Pooling
Install `django-db-multitenancy` or use PgBouncer for connection pooling in production.
