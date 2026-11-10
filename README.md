# Insurance Fraud Detection System - Django Web Application

A modern web application for managing insurance claims with image uploads and incident narratives.

## Features

✨ **Core Functionality:**
- 📋 Create and submit insurance claims
- 📸 Upload multiple accident images per claim
- 📝 Store claimant narrative details
- 🔍 View detailed claim information
- 📊 Filter claims by status
- 🗂️ Organized data storage in PostgreSQL

✨ **Modern UI:**
- Responsive Bootstrap 5 design
- Smooth animations and transitions
- Professional card-based layout
- Image gallery with preview
- Status badges and indicators

✨ **Internal Portal:**
- Manage claims and images
- Search and filter capabilities
- Review claim workflow
- Status tracking

## Requirements

- Python 3.8+
- Django 4.2+
- PostgreSQL 12+ (or SQLite for development)
- Pillow (for image handling)

## Installation

### 1. Clone/Navigate to the Project

```bash
cd "INSURANCE FRAUD DETECTION SYSTEM v2"
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure PostgreSQL (Optional)

To use PostgreSQL instead of SQLite, update `fraud_detection_system/settings.py`:

```python
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'fraud_detection_db',
        'USER': 'postgres',
        'PASSWORD': 'your_password',
        'HOST': 'localhost',
        'PORT': '5432',
    }
}
```

### 4. Run Migrations

```bash
python manage.py migrate
```

### 5. Create Superuser

```bash
python manage.py createsuperuser
```

Create a staff user instead:
```bash
python manage.py createsuperuser
```

### 6. Start Development Server

```bash
python manage.py runserver
```

Visit: `http://localhost:8000/claims/`

## Usage

### Submit a Claim

1. Click **"New Claim"** button
2. Fill in claim details:
   - Claim number (unique identifier)
   - Claimant information (name, email, phone)
   - Incident details (date, location)
   - Detailed narrative
3. Upload accident images (drag & drop supported)
4. Click **"Submit Claim"**

### View Claims

- **All Claims**: `/claims/` - Browse all submitted claims
- **Claim Detail**: `/claims/<id>/` - View full claim details with images
- **Internal Portal**: `/internal/` - Manage claims and users

### Filter Claims

Use the status filter on the claims list to view:
- Pending claims
- Under Review claims
- Approved claims
- Rejected claims

## Project Structure

```
fraud_detection_system/
├── manage.py
├── requirements.txt
├── venv/                          # Virtual environment
├── fraud_detection_system/
│   ├── settings.py                # Django configuration
│   ├── urls.py                    # Main URL routing
│   └── wsgi.py
├── claims/
│   ├── models.py                  # Claim & ClaimImage models
│   ├── views.py                   # View logic
│   ├── forms.py                   # Form definitions
│   ├── admin.py                   # Legacy admin module (disabled)
│   ├── urls.py                    # App-level routing
│   └── migrations/
├── templates/
│   ├── base.html                  # Base template (Bootstrap 5)
│   └── claims/
│       ├── claim_form.html        # Create/edit claim
│       ├── claim_list.html        # List all claims
│       └── claim_detail.html      # View claim details
├── media/                         # User uploaded files
│   └── claim_images/
├── staticfiles/                   # Collected static files
└── db.sqlite3                     # SQLite database (development)
```

## Database Models

### Claim
- `claim_number` - Unique identifier
- `claimant_name` - Full name
- `claimant_email` - Email address
- `claimant_phone` - Phone number
- `incident_date` - Date of incident
- `incident_location` - Location details
- `narrative` - Detailed account
- `status` - Claim status (pending, under_review, approved, rejected)
- `created_at` - Submission timestamp
- `updated_at` - Last update timestamp

### ClaimImage
- `claim` - Foreign key to Claim
- `image` - Image file
- `description` - Optional image description
- `uploaded_at` - Upload timestamp

## Configuration

### Media Files
Images are stored in: `media/claim_images/YYYY/MM/DD/`

### Static Files
Collect static files for production:
```bash
python manage.py collectstatic
```

### Production Deployment

1. Set `DEBUG = False` in settings.py
2. Update `ALLOWED_HOSTS`
3. Use PostgreSQL database
4. Use WhiteNoise or CDN for static files
5. Use environment variables for secrets

Example environment variables:
```bash
export SECRET_KEY='your-secret-key'
export DEBUG='False'
export ALLOWED_HOSTS='yourdomain.com'
export DB_NAME='fraud_detection_db'
export DB_USER='postgres'
export DB_PASSWORD='your_password'
export DB_HOST='localhost'
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/claims/` | List all claims |
| POST | `/claims/` | Create new claim (via form) |
| GET | `/claims/new/` | Claim creation form |
| GET | `/claims/<id>/` | View claim details |
| POST | `/claims/<id>/image/<img_id>/delete/` | Delete image |
| GET | `/internal/` | Internal portal dashboard |

## Testing

Create test data:

```bash
python manage.py shell
```

```python
from claims.models import Claim, ClaimImage
from datetime import date

# Create a test claim
claim = Claim.objects.create(
    claim_number='CLM-2024-001',
    claimant_name='John Doe',
    claimant_email='john@example.com',
    claimant_phone='+1 (555) 000-0000',
    incident_date=date(2024, 6, 15),
    incident_location='123 Main St, New York, NY',
    narrative='Car accident occurred at intersection...',
    status='pending'
)

print(f'Claim created: {claim.claim_number}')
```

## Browser Support

- Chrome/Edge 90+
- Firefox 88+
- Safari 14+
- Mobile browsers (responsive design)

## Security Features

- CSRF protection on all forms
- SQL injection prevention (ORM)
- Secure password hashing
- Input validation
- File type validation for images
- File size limits (5MB per image)

## Troubleshooting

### Port Already in Use
```bash
python manage.py runserver 8001
```

### Database Connection Error
- Ensure PostgreSQL is running
- Check database credentials in settings.py
- For SQLite, ensure write permissions on directory

### Image Upload Issues
- Check media folder permissions
- Verify file size < 5MB
- Ensure image format is supported (JPG, PNG, GIF)

### Missing Static Files
```bash
python manage.py collectstatic --noinput
```

## Performance Optimization

- Database indexing on frequently queried fields
- Image lazy loading in galleries
- Pagination for large claim lists (future enhancement)
- Caching for static files
- Database query optimization with select_related

## Future Enhancements

- ✅ User authentication and roles
- ✅ Email notifications
- ✅ Pagination for claims
- ✅ Advanced search filters
- ✅ Claim status workflow
- ✅ Document upload (PDF, Word)
- ✅ Report generation
- ✅ API for mobile apps
- ✅ Real-time notifications

## Support

For issues or questions, contact the development team.

## License

© 2024 Insurance Fraud Detection System. All rights reserved.
