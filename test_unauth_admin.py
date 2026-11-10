import os
import django
from django.test import Client

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

c = Client()
response = c.get('/admin/')
print("Redirect URL:", response.url if response.status_code == 302 else "No redirect, status code: " + str(response.status_code))
