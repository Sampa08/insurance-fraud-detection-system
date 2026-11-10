import urllib.request
import json
import math

def reverse_geocode(lat, lon):
    try:
        rev_url = f"https://nominatim.openstreetmap.org/reverse?format=json&lat={lat}&lon={lon}"
        req = urllib.request.Request(rev_url, headers={'User-Agent': 'InsuranceFraudDetectionSystem/1.0'})
        with urllib.request.urlopen(req, timeout=5) as rev_resp:
            rev_data = json.loads(rev_resp.read().decode())
            address = rev_data.get('address', {})
            city = address.get('city') or address.get('town') or address.get('village') or address.get('county') or ''
            suburb = address.get('suburb') or address.get('road') or address.get('neighbourhood') or ''
            
            if not suburb and not city:
                return rev_data.get('display_name', '').split(',')[0]
            
            parts = []
            if suburb: parts.append(suburb)
            if city: parts.append(city)
            return ", ".join(parts)
    except Exception as e:
        return None

print(reverse_geocode(-15.4167, 28.2833))
