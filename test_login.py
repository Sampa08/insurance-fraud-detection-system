import os
import django
from django.test import Client

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

c = Client()
# the login view is /internal/login/ or /login/
# the employee portal is /internal/login/ as seen in urls.py internal_portal
try:
    response = c.post('/internal/login/', {'username': 'test_user', 'password': 'test_password'})
    print("Response status code:", response.status_code)
    # Check if there is a 500 error and print the traceback from the context if any
except Exception as e:
    import traceback
    traceback.print_exc()

