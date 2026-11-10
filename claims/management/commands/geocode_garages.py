from django.core.management.base import BaseCommand
from django.core.cache import cache
from claims.models import Garage
import requests
import time
import urllib.parse


class Command(BaseCommand):
    help = 'Geocode garages using Nominatim and populate latitude/longitude for garages lacking coordinates.'

    def handle(self, *args, **options):
        user_agent = 'InsuranceFraudDetectionSystem/1.0 (contact@example.com)'
        headers = {'User-Agent': user_agent}
        base_url = 'https://nominatim.openstreetmap.org/search'

        garages = Garage.objects.filter(latitude__isnull=True) | Garage.objects.filter(longitude__isnull=True)
        garages = garages.distinct()
        total = garages.count()
        self.stdout.write(f'Found {total} garages needing geocoding')

        for idx, g in enumerate(garages, start=1):
            query = ', '.join(filter(None, [g.area, g.city]))
            if not query:
                self.stdout.write(f'Skipping garage {g.id} - no address data')
                continue

            cache_key = f'geocode:{urllib.parse.quote(query)}'
            cached = cache.get(cache_key)
            if cached:
                lat, lon = cached
                g.latitude = lat
                g.longitude = lon
                g.save(update_fields=['latitude', 'longitude'])
                self.stdout.write(f'[{idx}/{total}] Used cache for {g.name} -> {lat},{lon}')
                continue

            params = {'q': query, 'format': 'json', 'limit': 1}
            try:
                resp = requests.get(base_url, params=params, headers=headers, timeout=10)
                if resp.status_code == 200:
                    data = resp.json()
                    if data:
                        lat = float(data[0]['lat'])
                        lon = float(data[0]['lon'])
                        g.latitude = lat
                        g.longitude = lon
                        g.save(update_fields=['latitude', 'longitude'])
                        cache.set(cache_key, (lat, lon), 60 * 60 * 24)  # cache for 1 day
                        self.stdout.write(f'[{idx}/{total}] Geocoded {g.name} -> {lat},{lon}')
                    else:
                        self.stdout.write(f'[{idx}/{total}] No result for {g.name} ({query})')
                else:
                    self.stdout.write(f'[{idx}/{total}] HTTP {resp.status_code} for {g.name}')
            except Exception as e:
                self.stdout.write(f'[{idx}/{total}] Error geocoding {g.name}: {e}')

            # Be polite to Nominatim
            time.sleep(1.1)
