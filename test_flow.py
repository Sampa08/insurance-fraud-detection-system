import os, sys, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
sys.path.insert(0, os.path.dirname(__file__))
django.setup()

from django.test import Client
from django.core.files.uploadedfile import SimpleUploadedFile
from io import BytesIO
from PIL import Image

def make_jpg(name='t.jpg'):
    buf = BytesIO()
    Image.new('RGB', (10,10), (255,0,0)).save(buf, 'JPEG')
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type='image/jpeg')

c = Client()

# Step 1 — simulate the diagram page POSTing parts to session
import json
resp = c.post(
    '/claims/save-damaged-parts/',
    data=json.dumps({'parts': ['Front Bumper', 'Windscreen', 'Roof']}),
    content_type='application/json'
)
print(f"Save parts: {resp.status_code} {resp.json()}")

# Step 2 — submit the claim form
data = {
    'first_name': 'Test', 'last_name': 'User',
    'claimant_email': 'test@test.com', 'claimant_phone': '770123456',
    'nrc_number': '123456/78/1',
    'incident_date': '2026-07-01',
    'incident_location': 'Lusaka, Lusaka Province',
    'province': 'Lusaka Province',
    'narrative': 'Test claim for damaged parts flow.',
    'damaged_parts': '[]',  # empty — session should override
    'drivers_license_front': make_jpg('dl_f.jpg'),
    'drivers_license_back': make_jpg('dl_b.jpg'),
    'images': make_jpg('acc.jpg'),
}
resp2 = c.post('/claims/new/', data)
print(f"Submit claim: {resp2.status_code} -> {resp2.get('Location','no redirect')}")

# Step 3 — check the latest claim
from claims.models import Claim
latest = Claim.objects.order_by('-created_at').first()
if latest:
    print(f"Latest claim: {latest.claim_number} | damaged_parts={latest.damaged_parts}")
    print("PASS" if latest.damaged_parts == ['Front Bumper', 'Windscreen', 'Roof'] else "FAIL — parts not saved")
else:
    print("No claims found")
