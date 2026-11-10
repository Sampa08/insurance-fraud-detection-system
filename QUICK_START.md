# 🚀 Quick Start Guide

## Installation & Run (3 Steps)

### Step 1: Navigate to Project
```bash
cd "INSURANCE FRAUD DETECTION SYSTEM v2"
```

### Step 2: Run the Startup Script

**Linux/macOS:**
```bash
chmod +x run.sh
./run.sh
```

**Windows:**
```cmd
run.bat
```

**Manual (All Platforms):**
```bash
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py runserver
```

### Step 3: Access the Application

- **Main App:** http://localhost:8000/claims/
- **Internal Portal:** http://localhost:8000/internal/
- **Staff Access:** create a superuser with `python manage.py createsuperuser`

---

## What's Included

### ✅ Features Built

1. **Claim Management**
   - Create new insurance claims
   - View all submitted claims
   - Filter by claim status
   - View detailed claim information

2. **Image Upload**
   - Upload multiple accident images per claim
   - Drag & drop support
   - Image preview gallery
   - Download images
   - File validation (5MB limit)

3. **Claimant Information**
   - Store claimant details (name, email, phone)
   - Track incident date and location
   - Store detailed narrative

4. **Modern UI**
   - Bootstrap 5 responsive design
   - Beautiful animations
   - Professional layout
   - Mobile-friendly

5. **Internal Portal**
   - Manage claims and images
   - Search and filter
   - Status tracking
   - Review claim workflow

### 🗂️ Project Structure

```
├── manage.py                      # Django entry point
├── requirements.txt               # Python dependencies
├── run.sh / run.bat              # Quick start scripts
├── README.md                      # Full documentation
├── DEPLOYMENT_GUIDE.md           # Production deployment
├── POSTGRESQL_SETUP.md           # Database setup
│
├── fraud_detection_system/
│   ├── settings.py               # Django configuration
│   ├── urls.py                   # URL routing
│   ├── wsgi.py                   # WSGI application
│   └── asgi.py                   # ASGI application
│
├── claims/                        # Main app
│   ├── models.py                 # Database models
│   ├── views.py                  # View logic
│   ├── forms.py                  # Form definitions
│   ├── urls.py                   # App routing
│   ├── admin.py                  # Legacy admin module (disabled)
│   └── migrations/               # Database migrations
│
├── templates/
│   ├── base.html                 # Base template
│   └── claims/
│       ├── claim_form.html       # Create claim
│       ├── claim_list.html       # List claims
│       └── claim_detail.html     # View details
│
├── media/                        # User uploads
│   └── claim_images/
│       └── YYYY/MM/DD/           # Organized by date
│
└── venv/                         # Virtual environment
```

### 🗄️ Database

**SQLite (Development)** - db.sqlite3
- Pre-configured, no setup needed
- Perfect for development & testing
- Included sample data

**PostgreSQL (Production)** - See POSTGRESQL_SETUP.md
- Better for production
- Enhanced performance
- Advanced features

### 📚 Key Models

**Claim**
- claim_number (unique)
- claimant_name, email, phone
- incident_date, location
- narrative (detailed account)
- status (pending, under_review, approved, rejected)
- timestamps

**ClaimImage**
- claim (foreign key)
- image (file upload)
- description
- uploaded_at

---

## 🎯 Usage Guide

### Create a Claim
1. Click "New Claim" button
2. Fill in claim details
3. Upload accident images
4. Submit

### View Claims
1. Go to "All Claims"
2. Filter by status (optional)
3. Click "View" to see details
4. Download images if needed

### Internal Portal
- Login: http://localhost:8000/internal/
- Manage claims and images
- Search by claim number or claimant name
- Update claim status

---

## 🔧 Configuration

### Change Database
Edit `fraud_detection_system/settings.py`:

```python
# For PostgreSQL
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'your_db_name',
        'USER': 'your_user',
        'PASSWORD': 'your_password',
        'HOST': 'localhost',
        'PORT': '5432',
    }
}
```

### Change Port
```bash
python manage.py runserver 8080
# Visit http://localhost:8080/claims/
```

### Create a Staff User
```bash
python manage.py createsuperuser
```

---

## 🚀 Deployment

For production deployment, see `DEPLOYMENT_GUIDE.md`:
- Heroku deployment
- AWS EC2 setup
- Docker containerization
- Nginx configuration
- SSL/HTTPS setup

---

## 🆘 Troubleshooting

### Port Already in Use
```bash
python manage.py runserver 8001
```

### Database Error
```bash
# Reset database
rm db.sqlite3
python manage.py migrate
```

### Missing Dependencies
```bash
pip install -r requirements.txt
```

### Static Files Issue
```bash
python manage.py collectstatic
```

---

## 📞 Support

For detailed documentation:
- **README.md** - Full feature overview
- **DEPLOYMENT_GUIDE.md** - Production setup
- **POSTGRESQL_SETUP.md** - Database configuration

---

## ✨ Next Steps

1. ✅ Explore the internal portal
2. ✅ Create test claims with images
3. ✅ Try filtering and searching
4. ✅ Customize styling in templates
5. ✅ Setup PostgreSQL for production
6. ✅ Deploy to your server

Happy insurance claims management! 🎉
