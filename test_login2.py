import os
import django
from django.test import Client

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

from django.contrib.auth.models import User

user, created = User.objects.get_or_create(username='employee', defaults={'is_staff': True})
if created:
    user.set_password('password')
    user.save()

c = Client()
c.force_login(user)

try:
    response = c.get('/internal/home/')
    print("Response status code:", response.status_code)
    print(response.content[:500])
except Exception as e:
    import traceback
    traceback.print_exc()
