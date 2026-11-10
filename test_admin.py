import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

from django.test import Client
from django.contrib.auth.models import User

user, created = User.objects.get_or_create(username='admin', defaults={'is_staff': True, 'is_superuser': True})
if created:
    user.set_password('admin')
    user.save()

c = Client()
c.force_login(user)

response = c.get('/admin/')
print("Admin portal response code:", response.status_code)
