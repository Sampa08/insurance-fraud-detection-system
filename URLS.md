# URL Reference Guide

## Application Routes

### Claims Management

| Method | URL | View | Description |
|--------|-----|------|-------------|
| GET | `/claims/` | `claim_list` | List all claims |
| GET | `/claims/?status=pending` | `claim_list` | Filter claims by status |
| GET | `/claims/new/` | `claim_form` | Claim creation form |
| POST | `/claims/new/` | `claim_create` | Submit new claim |
| GET | `/claims/<id>/` | `claim_detail` | View claim details |
| POST | `/claims/<claim_id>/image/<image_id>/delete/` | `claim_delete_image` | Delete claim image |

### Internal Portal

| URL | Description |
|-----|-------------|
| `/internal/` | Internal portal dashboard |
| `/claims/` | Browse submitted claims |
| `/claims/<id>/` | View claim details |

---

## Query Parameters

### Claim List Filter
```
/claims/?status=pending
/claims/?status=under_review
/claims/?status=approved
/claims/?status=rejected
```

---

## Status Values

| Status | Display Name | Badge Color |
|--------|-------------|------------|
| `pending` | Pending | Yellow |
| `under_review` | Under Review | Blue |
| `approved` | Approved | Green |
| `rejected` | Rejected | Red |

---

## File Upload Endpoints

**Create Claim** (with images)
- URL: `/claims/new/`
- Method: `POST`
- Content-Type: `multipart/form-data`

**Supported Image Formats**
- JPG / JPEG
- PNG
- GIF

**File Size Limits**
- Max per image: 5 MB
- Multiple files: Unlimited

---

## Static & Media URLs

```
/static/          - Static files (CSS, JS)
/media/           - User uploads
/media/claim_images/YYYY/MM/DD/  - Organized claim images
```

---

## Template URLs (Generated via Django URL Reversing)

In templates, use:
```django
{% url 'claim_list' %}
{% url 'claim_create' %}
{% url 'claim_detail' pk=claim.pk %}
{% url 'claim_delete_image' claim_id=claim.pk image_id=image.pk %}
```

---

## API Response Examples

### Claim List View
```html
GET /claims/

Response:
- claims: List of Claim objects
- status_choices: Available statuses
- current_status: Currently filtered status
```

### Claim Detail View
```html
GET /claims/1/

Response:
- claim: Claim object with:
  - claim_number
  - claimant_name
  - claimant_email
  - claimant_phone
  - incident_date
  - incident_location
  - narrative
  - status
  - created_at
  - updated_at
  - images: List of ClaimImage objects
```

---

## Form Submission

### Create/Submit Claim

```html
POST /claims/new/

Form Data:
- claim_number (required, unique)
- claimant_name (required)
- claimant_email (required)
- claimant_phone (required)
- incident_date (required)
- incident_location (required)
- narrative (required)
- images (optional, multiple files)
- csrfmiddlewaretoken (required)
```

---

## Redirects

| Action | From | To |
|--------|------|-----|
| Successful claim creation | `/claims/new/` | `/claims/<new_id>/` |
| After image deletion | `/claims/<id>/image/<img_id>/delete/` | `/claims/<id>/` |
| Cancel claim creation | Any form | `/claims/` |

---

## HTTP Status Codes

| Code | Meaning |
|------|---------|
| 200 | Success - Page loaded |
| 201 | Created - Claim submitted |
| 302 | Redirect - After form submission |
| 404 | Not Found - Claim or image doesn't exist |
| 405 | Method Not Allowed |
| 500 | Server Error |

---

## CSRF Protection

All POST requests require CSRF token:
```html
{% csrf_token %}
```

Or in AJAX:
```javascript
const token = document.querySelector('[name=csrfmiddlewaretoken]').value;
```

---

## Pagination (Future Feature)

Currently: No pagination (all results shown)
Future:
```
/claims/?page=1
/claims/?page=2
```

---

## Filtering (Future Enhancements)

Planned filters:
```
/claims/?status=pending
/claims/?date_from=2024-01-01
/claims/?date_to=2024-12-31
/claims/?search=claimant_name
```

---

## Error Responses

### Form Validation Error
```html
POST /claims/new/

Response: 200 OK
- form: Form with errors
- Error messages displayed in template
```

### Not Found Error
```html
GET /claims/999/

Response: 404 Not Found
```

### Permission Error
```html
GET /internal/

Response: 302 Redirect to login
```

---

## Rate Limiting (Future Feature)

Recommended for production:
- 100 requests per minute per IP
- 10 image uploads per hour per user

---

## Documentation Links

- Django URL Dispatcher: https://docs.djangoproject.com/en/6.0/topics/http/urls/
- Django Views: https://docs.djangoproject.com/en/6.0/topics/http/views/
- Django Forms: https://docs.djangoproject.com/en/6.0/topics/forms/
