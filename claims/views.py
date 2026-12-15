from django.shortcuts import render, redirect, get_object_or_404
from django.views.generic import ListView, DetailView, CreateView
from django.urls import reverse_lazy, reverse
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import HttpResponseForbidden, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from django.utils.http import url_has_allowed_host_and_scheme
from .models import Claim, ClaimImage, Garage, Notification, PartPrice, SystemConfiguration, QuotationRequest, GarageInvoice
from .forms import ClaimForm, EmployeeUserCreationForm, GarageForm, PartPriceForm, MULTI_UPLOAD_FIELDS
from .ocr_utils import validate_license_expiry

import urllib.request
import urllib.parse
import json
import math
import time
import tempfile
import os as _os
from decimal import Decimal, InvalidOperation
from functools import lru_cache


def _image_field_to_local_path(image_field):
    """
    Return a local filesystem path for an image field.
    For S3/R2 storage, downloads the file to a temp file and returns its path.
    Returns (path, is_temp) — caller must delete the temp file if is_temp=True.
    """
    try:
        path = image_field.path
        return path, False
    except (NotImplementedError, AttributeError, ValueError):
        # S3/R2 — download to temp file
        suffix = _os.path.splitext(image_field.name)[1] or '.jpg'
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        try:
            image_field.open('rb')
            tmp.write(image_field.read())
            image_field.close()
        finally:
            tmp.close()
        return tmp.name, True


_OCR_CACHE_KEY_SKELETON = {
    # Always keep these keys present (even as None/empty) so Django template
    # lookups like ocr_cache.driver_license_image never raise VariableDoesNotExist
    # in DEBUG mode when only a subset of licence images were OCR'd.
    'drivers_license_front': None,
    'drivers_license_back': None,
    'driver_license_image': None,
    'third_party_drivers_license_front': None,
    'third_party_drivers_license_back': None,
}


def _normalize_ocr_cache(ocr_cache):
    """Return ocr_cache as a plain dict with all 5 licence-field keys.

    Missing keys are filled with None so Django template dot-lookups never
    raise VariableDoesNotExist (which becomes a 500 error in DEBUG mode)
    when the cached OCR data only contains entries for images that actually
    existed on the claim.
    """
    if not isinstance(ocr_cache, dict):
        return dict(_OCR_CACHE_KEY_SKELETON)
    merged = dict(_OCR_CACHE_KEY_SKELETON)
    for k, v in ocr_cache.items():
        if k in _OCR_CACHE_KEY_SKELETON or v is not None:
            merged[k] = v
    return merged


# ---------------------------------------------------------------------------
# OCR source badges — reviewer-visible metadata on every Driver's Licence
# and Third Party Driver's Licence OCR card.
#
# Each ocr_source string produced by colab_ocr_client.py (cloud) and
# ocr_utils.py (local pipeline) maps to a badge with a specific label,
# Bootstrap icon, and background+border CSS so a reviewer can tell at a
# glance which backend produced the result.
# ---------------------------------------------------------------------------
OCR_SOURCE_BADGES = {
    # ── Cloud backends ────────────────────────────────────────────────
    'colab_tunnel': {
        'label': 'Kaggle / Colab Tunnel',
        'icon':  'bi-hdd-network',
        'bg':    '#eef2ff',
        'bdr':   '#c7d2fe',
        'txt':   '#4338ca',
        'category': 'cloud',
    },
    'aws_textract': {
        'label': 'AWS Textract',
        'icon':  'bi-amazon',
        'bg':    '#fff7ed',
        'bdr':   '#fed7aa',
        'txt':   '#c2410c',
        'category': 'cloud',
    },
    'azure_vision': {
        'label': 'Azure AI Vision',
        'icon':  'bi-cloud',
        'bg':    '#eff6ff',
        'bdr':   '#bfdbfe',
        'txt':   '#1d4ed8',
        'category': 'cloud',
    },
    'huggingface': {
        'label': 'Hugging Face Inference',
        'icon':  'bi-robot',
        'bg':    '#faf5ff',
        'bdr':   '#e9d5ff',
        'txt':   '#7e22ce',
        'category': 'cloud',
    },
    'gemini': {
        'label': 'Google Gemini API',
        'icon':  'bi-stars',
        'bg':    '#fefce8',
        'bdr':   '#fef08a',
        'txt':   '#a16207',
        'category': 'cloud',
    },
    'ocrspace': {
        'label': 'OCR.space Engine 2',
        'icon':  'bi-upc-scan',
        'bg':    '#f0fdf4',
        'bdr':   '#bbf7d0',
        'txt':   '#15803d',
        'category': 'cloud',
    },
    # ── Local backends (highly specific now) ──────────────────────────
    'local_tesseract': {
        'label': 'Tesseract OCR (local)',
        'icon':  'bi-printer',
        'bg':    '#f3f4f6',
        'bdr':   '#d1d5db',
        'txt':   '#1f2937',
        'category': 'local',
    },
    'local_easyocr': {
        'label': 'EasyOCR (local GPU/CPU)',
        'icon':  'bi-cpu',
        'bg':    '#ecfdf5',
        'bdr':   '#a7f3d0',
        'txt':   '#047857',
        'category': 'local',
    },
    'local': {
        'label': 'Local OCR',
        'icon':  'bi-pc-display',
        'bg':    '#f3f4f6',
        'bdr':   '#d1d5db',
        'txt':   '#4b5563',
        'category': 'local',
    },
}

_OCR_SOURCE_BADGE_DEFAULT = {
    'label': 'OCR',
    'icon':  'bi-eye',
    'bg':    '#f3f4f6',
    'bdr':   '#d1d5db',
    'txt':   '#6b7280',
    'category': 'unknown',
}


def ocr_badge_for(source):
    """Return a badge-dict for any ocr_source string; unknown keys get default."""
    return OCR_SOURCE_BADGES.get(source, dict(_OCR_SOURCE_BADGE_DEFAULT))


def home(request):
    return render(request, 'claims/home.html')


def login_view(request):
    if request.user.is_authenticated:
        return redirect('home')

    if request.method == 'POST':
        email = (request.POST.get('email') or request.POST.get('username') or '').strip()
        password = request.POST.get('password')
        user = authenticate(request, email=email, password=password)
        if user is not None:
            login(request, user)
            return redirect('home')
        else:
            messages.error(request, 'Invalid email or password')
            return render(request, 'claims/login.html')

    return render(request, 'claims/login.html')


def _safe_redirect_url(request, url):
    if not url:
        return None
    allowed_hosts = {request.get_host()}
    if url_has_allowed_host_and_scheme(url, allowed_hosts=allowed_hosts, require_https=request.is_secure()):
        return url
    return None


_SUPERUSER_ONLY_PREFIXES = (
    '/internal/admin/users/',
    '/internal/admin/garages/',
    '/internal/admin/part-pricing/',
    '/internal/admin/submission-config/',
    '/admin/auth/',
)

_DELETE_URL_CONTAINS = (
    '/delete/',
    '/bulk-delete/',
)


def _redirect_permitted_for_user(redirect_url, user):
    if not redirect_url or not user:
        return False

    parsed_path = urllib.parse.urlparse(redirect_url).path or redirect_url

    try:
        normalized = urllib.parse.unquote(parsed_path).strip()
    except Exception:
        normalized = parsed_path.strip()

    for prefix in _SUPERUSER_ONLY_PREFIXES:
        if normalized.startswith(prefix):
            if not user.is_superuser:
                return False

    for needle in _DELETE_URL_CONTAINS:
        if needle in normalized:
            if not user.is_superuser:
                return False

    if normalized.startswith('/admin/') and normalized != '/admin/login/':
        if not (user.is_superuser or user.is_staff):
            return False

    if normalized.startswith('/internal/admin/'):
        if not (user.is_superuser or user.is_staff):
            return False

    if normalized.startswith('/internal/'):
        if not user.is_authenticated:
            return False

    return True


def _default_internal_redirect(user):
    if getattr(user, 'is_superuser', False):
        return redirect('internal_admin_home')
    return redirect('internal_home')


@never_cache
def internal_login_view(request):
    if request.user.is_authenticated:
        next_raw = request.GET.get('next') or request.POST.get('next')
        safe_next = _safe_redirect_url(request, next_raw)
        if safe_next and _redirect_permitted_for_user(safe_next, request.user):
            return redirect(safe_next)
        return _default_internal_redirect(request.user)

    next_url = request.GET.get('next') or request.POST.get('next') or ''
    timeout = request.GET.get('timeout') == '1'

    if request.method == 'POST':
        email = (request.POST.get('email') or request.POST.get('username') or '').strip()
        password = request.POST.get('password')
        user = authenticate(request, email=email, password=password)
        if user is not None:
            login(request, user)
            # Check if the user must set their own password before continuing.
            try:
                from .models import UserProfile
                if UserProfile.for_user(user).must_change_password:
                    return redirect('set_own_password')
            except Exception:
                pass
            safe_next = _safe_redirect_url(request, request.POST.get('next'))
            if safe_next and _redirect_permitted_for_user(safe_next, user):
                return redirect(safe_next)
            return _default_internal_redirect(user)
        else:
            messages.error(request, 'Invalid email or password.')
            return render(request, 'claims/internal_login.html', {'next': next_url, 'timeout': timeout})

    return render(request, 'claims/internal_login.html', {'next': next_url, 'timeout': timeout})


@login_required(login_url='internal_login')
@never_cache
def internal_home(request):
    if request.user.is_superuser:
        return redirect('internal_admin_home')
    total_claims = Claim.objects.count()
    pending_count = Claim.objects.exclude(status__in=['approved', 'rejected']).filter(is_opened=True).count()
    approved_count = Claim.objects.filter(status='approved').count()
    rejected_count = Claim.objects.filter(status='rejected').count()

    context = {
        'total_claims': total_claims,
        'pending_count': pending_count,
        'approved_count': approved_count,
        'rejected_count': rejected_count,
    }
    return render(request, 'claims/internal_home.html', context)


@login_required(login_url='internal_login')
@never_cache
def internal_settings(request):
    config = SystemConfiguration.get_instance()

    context = {
        'employee': request.user,
        'config': config,
    }
    return render(request, 'claims/internal_settings.html', context)


def logout_view(request):
    logout(request)
    next_url = request.POST.get('next') or request.GET.get('next')
    safe_next = _safe_redirect_url(request, next_url)
    if safe_next:
        return redirect(safe_next)
    return redirect('internal_login')


@login_required(login_url='internal_login')
@never_cache
def internal_admin_home(request):
    if not (request.user.is_superuser or request.user.is_staff):
        return HttpResponseForbidden('You do not have permission to access this page.')
    total_claims = Claim.objects.count()
    total_users = User.objects.count()
    total_garages = Garage.objects.count()

    context = {
        'total_claims': total_claims,
        'total_users': total_users,
        'total_garages': total_garages,
    }
    return render(request, 'claims/internal_admin_home.html', context)


@login_required(login_url='internal_login')
@never_cache
def internal_admin_users(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden('You do not have permission to access this page.')

    form = EmployeeUserCreationForm(request.POST or None)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create_user':
            if form.is_valid():
                new_user = form.save()
                messages.success(request, f'User {new_user.username} created successfully.')
                return redirect('internal_admin_users')
            else:
                messages.error(request, 'Please correct the highlighted fields to create a user.')
        elif action == 'toggle_staff' and request.user.is_superuser:
            user_id = request.POST.get('user_id')
            user = get_object_or_404(User, pk=user_id)
            if user == request.user:
                messages.error(request, 'You cannot change your own staff status.')
            else:
                user.is_staff = not user.is_staff
                user.save()
                messages.success(request, f"{user.username} is now {'staff' if user.is_staff else 'regular user'}.")
            return redirect('internal_admin_users')
        elif action == 'toggle_superuser' and request.user.is_superuser:
            user_id = request.POST.get('user_id')
            user = get_object_or_404(User, pk=user_id)
            if user == request.user:
                messages.error(request, 'You cannot change your own superuser status.')
            else:
                user.is_superuser = not user.is_superuser
                if user.is_superuser:
                    user.is_staff = True
                user.save()
                messages.success(request, f"{user.username} is now {'superuser' if user.is_superuser else 'regular user'}.")
            return redirect('internal_admin_users')
        elif action == 'delete_user' and request.user.is_superuser:
            user_id = request.POST.get('user_id')
            user = get_object_or_404(User, pk=user_id)
            if user == request.user:
                messages.error(request, 'You cannot delete your own account.')
            else:
                username = user.username
                user.delete()
                messages.success(request, f'User "{username}" has been deleted.')
            return redirect('/internal/admin/users/?view=existing')
        elif action == 'reset_password' and request.user.is_superuser:
            user_id = request.POST.get('user_id')
            new_password = request.POST.get('new_password', '').strip()
            user = get_object_or_404(User, pk=user_id)
            if not new_password:
                messages.error(request, 'New password cannot be empty.')
            else:
                from django.contrib.auth.password_validation import validate_password
                from django.core.exceptions import ValidationError as VE
                try:
                    validate_password(new_password, user)
                except VE as e:
                    for err in e.messages:
                        messages.error(request, err)
                    return redirect('/internal/admin/users/?view=existing')
                user.set_password(new_password)
                user.save()
                # Force user to set their own password on next login
                from .models import UserProfile
                profile = UserProfile.for_user(user)
                profile.must_change_password = True
                profile.save()
                messages.success(request, f'Password for "{user.username}" has been reset. They will be asked to set a new password on next login.')
            return redirect('/internal/admin/users/?view=existing')

    users = User.objects.order_by('username')
    active_view = request.GET.get('view', 'create')  # 'create' or 'existing'
    return render(request, 'claims/internal_admin_users.html', {
        'form': form,
        'users': users,
        'active_view': active_view,
    })


@login_required(login_url='internal_login')
@never_cache
def delete_claim(request, pk):
    """Superuser-only: permanently delete a claim and all its related files."""
    if not request.user.is_superuser:
        return HttpResponseForbidden('Only superusers can delete claims.')
    if request.method != 'POST':
        return HttpResponseForbidden('POST required.')
    claim = get_object_or_404(Claim, pk=pk)
    claim_number = claim.claim_number
    claim.delete()
    messages.success(request, f'Claim {claim_number} has been permanently deleted.')
    return redirect('internal_claim_list')


@login_required(login_url='internal_login')
@never_cache
def bulk_delete_claims(request):
    """Superuser-only: permanently delete multiple claims and all their related files."""
    if not request.user.is_superuser:
        return HttpResponseForbidden('Only superusers can delete claims.')
    if request.method != 'POST':
        return HttpResponseForbidden('POST required.')
    
    claim_ids = request.POST.getlist('claim_ids')
    if not claim_ids:
        messages.error(request, 'No claims selected.')
        return redirect('internal_claim_list')
    
    # Get all claims to get their numbers for the success message
    claims = Claim.objects.filter(pk__in=claim_ids)
    deleted_count = 0
    claim_numbers = []
    for claim in claims:
        claim_numbers.append(claim.claim_number)
        claim.delete()
        deleted_count += 1
    
    if deleted_count == 1:
        messages.success(request, f'Claim {claim_numbers[0]} has been permanently deleted.')
    else:
        messages.success(request, f'{deleted_count} claims have been permanently deleted: {", ".join(claim_numbers)}.')
    
    return redirect('internal_claim_list')


@login_required(login_url='internal_login')
@never_cache
def internal_admin_garages(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden('You do not have permission to access this page.')

    form = GarageForm(request.POST or None)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'delete':
            garage_id = request.POST.get('garage_id')
            garage = get_object_or_404(Garage, pk=garage_id)
            garage.delete()
            messages.success(request, f'Garage "{garage.name}" deleted successfully.')
            return redirect('internal_admin_garages')

        if form.is_valid():
            garage = form.save(commit=False)

            # Geocode the address field to get lat/lon automatically
            address = form.cleaned_data.get('address', '').strip()
            if address:
                try:
                    geocode_q = address if 'zambia' in address.lower() else f"{address}, Zambia"
                    url = (
                        f"https://nominatim.openstreetmap.org/search"
                        f"?q={urllib.parse.quote_plus(geocode_q)}&format=json&limit=1"
                    )
                    req = urllib.request.Request(
                        url, headers={'User-Agent': 'InsuranceFraudDetectionSystem/1.0'}
                    )
                    with urllib.request.urlopen(req, timeout=8) as resp:
                        data = json.loads(resp.read().decode())
                    if data:
                        garage.latitude  = float(data[0]['lat'])
                        garage.longitude = float(data[0]['lon'])
                except Exception:
                    pass  # Coordinates stay null — not a blocker

            garage.save()
            if garage.latitude:
                messages.success(request, f'Garage added and located at {garage.latitude:.4f}, {garage.longitude:.4f}.')
            else:
                messages.success(request, 'Garage added. Coordinates could not be resolved — you can update the address later.')
            return redirect('internal_admin_garages')
        else:
            messages.error(request, 'Please correct the highlighted fields to add the garage.')

    garages = Garage.objects.order_by('-created_at')
    return render(request, 'claims/internal_admin_garages.html', {'form': form, 'garages': garages})


@login_required(login_url='/internal/login/')
def internal_create_user(request):
    return redirect('internal_admin_users')


@login_required(login_url='internal_login')
@never_cache
def set_own_password(request):
    """
    Shown immediately after login when must_change_password is True.
    The user must set a password that satisfies the employee password policy
    (5+ chars, letter + digit + special character) before they can access
    anything else in the portal.
    """
    from .models import UserProfile
    from .forms import SetOwnPasswordForm

    # If the user's flag is already cleared, nothing to do.
    try:
        if not UserProfile.for_user(request.user).must_change_password:
            return _default_internal_redirect(request.user)
    except Exception:
        return _default_internal_redirect(request.user)

    if request.method == 'POST':
        form = SetOwnPasswordForm(request.user, request.POST)
        if form.is_valid():
            form.save()
            # Re-authenticate so the session stays valid with the new password.
            from django.contrib.auth import update_session_auth_hash
            update_session_auth_hash(request, request.user)
            messages.success(request, 'Password set successfully. Welcome to FraudGuard.')
            return _default_internal_redirect(request.user)
    else:
        form = SetOwnPasswordForm(request.user)

    return render(request, 'claims/set_own_password.html', {'form': form})


@login_required(login_url='internal_login')
@never_cache
def internal_admin_submission_config(request):
    """Superuser-only: view and update the late-submission deadline."""
    if not request.user.is_superuser:
        return HttpResponseForbidden('Only superusers can change system configuration.')

    config = SystemConfiguration.get_instance()

    if request.method == 'POST':
        days_str = request.POST.get('submission_deadline_days', '').strip()
        excess_str = request.POST.get('excess_rate', '').strip()
        try:
            days = int(days_str)
            if days < 1:
                raise ValueError('Must be at least 1 day.')
            config.submission_deadline_days = days
            config.updated_by = request.user
        except (ValueError, TypeError):
            messages.error(request, 'Please enter a valid positive number of days.')
            return redirect('internal_admin_submission_config')
        try:
            from decimal import Decimal
            rate = Decimal(excess_str)
            if rate < 0 or rate > 100:
                raise ValueError('Rate must be between 0 and 100.')
            config.excess_rate = rate
        except (ValueError, TypeError, Exception):
            messages.error(request, 'Please enter a valid excess rate between 0 and 100.')
            return redirect('internal_admin_submission_config')
        config.save()
        messages.success(request,
            f'Configuration updated: deadline = {days} day{"s" if days != 1 else ""}, '
            f'excess rate = {rate}%.')
        return redirect('internal_admin_submission_config')

    return render(request, 'claims/internal_admin_submission_config.html', {
        'config': config,
        'presets': [7, 14, 21, 30, 45, 60, 90],
    })


def save_damaged_parts_session(request):
    """Store damaged parts in the Django session so claim_create can read them."""
    if request.method == 'POST':
        import json as _json
        try:
            data = _json.loads(request.body)
            parts = data.get('parts', [])
            if isinstance(parts, list):
                request.session['damaged_parts'] = parts
                request.session.modified = True
                return JsonResponse({'ok': True, 'saved': len(parts)})
        except Exception:
            pass
    return JsonResponse({'ok': False}, status=400)


def damage_diagram(request):
    """Standalone full-screen vehicle damage diagram page.
    When claim_id is provided (employee portal), shows the claim's
    selected parts in read-only mode. Without claim_id, shows the
    interactive selection mode for the claim submission form.
    """
    import json as _json
    claim_id = request.GET.get('claim_id')
    claim = None
    damaged_parts_json = '[]'
    read_only = False

    if claim_id:
        try:
            claim = Claim.objects.get(pk=claim_id)
            damaged_parts_json = _json.dumps(claim.damaged_parts or [])
            read_only = True
        except Claim.DoesNotExist:
            pass

    return render(request, 'claims/damage_diagram.html', {
        'damaged_parts_json': damaged_parts_json,
        'read_only': read_only,
        'claim': claim,
    })


def claim_success(request, claim_number):
    claim = get_object_or_404(Claim, claim_number=claim_number)
    return render(request, 'claims/claim_success.html', {'claim': claim})


@never_cache
@ensure_csrf_cookie
def claim_create(request):
    if request.method == 'POST':
        form = ClaimForm(request.POST, request.FILES)
        if form.is_valid():
            claim = form.save(commit=False)

            # Parse damaged_parts — session (reliable) takes priority over hidden field
            import json as _json
            session_parts = request.session.pop('damaged_parts', None)
            if session_parts is not None:
                claim.damaged_parts = session_parts
            else:
                raw_parts = request.POST.get('damaged_parts', '[]')
                try:
                    parts = _json.loads(raw_parts)
                    claim.damaged_parts = parts if isinstance(parts, list) else []
                except Exception:
                    claim.damaged_parts = []

            # Warning signs — checkbox group saved as a JSON list (mirrors
            # damaged_parts). MultipleChoiceField already validated the values.
            claim.warning_signs = form.cleaned_data.get('warning_signs', [])

            # Multi-image document uploads (NRC, police report, white book,
            # other-property damage, medical reports). The first file for each
            # field is stored on the Claim's own ImageField; any extra files are
            # saved as ClaimImage rows once the claim has a primary key.
            extra_documents = []  # (UploadedFile, image_type)
            for field_name, image_type in MULTI_UPLOAD_FIELDS.items():
                files = request.FILES.getlist(field_name)
                if not files:
                    continue
                setattr(claim, field_name, files[0])
                for extra in files[1:]:
                    extra_documents.append((extra, image_type))

            # Auto-generate claim_number if blank (user didn't provide one)
            if not claim.claim_number:
                import uuid
                claim.claim_number = 'CLM-' + uuid.uuid4().hex[:8].upper()
                # Keep retrying until unique (extremely unlikely to collide)
                while Claim.objects.filter(claim_number=claim.claim_number).exists():
                    claim.claim_number = 'CLM-' + uuid.uuid4().hex[:8].upper()

            claim.save()

            for extra, image_type in extra_documents:
                ClaimImage.objects.create(claim=claim, image=extra, image_type=image_type)



            images = request.FILES.getlist('images')
            if len(images) > 5:
                form.add_error(None, 'You can upload a maximum of 5 accident images.')
                messages.error(request, 'Please correct the errors below and resubmit your claim.')
                return render(request, 'claims/claim_form.html', {'form': form})
            for image in images:
                ClaimImage.objects.create(claim=claim, image=image, image_type='accident')

            # Handle extra garage quotation images (multiple uploads, max 5)
            extra_quotation_images = request.FILES.getlist('garage_quotation_extra')
            if len(extra_quotation_images) > 5:
                form.add_error(None, 'You can upload a maximum of 5 garage quotations.')
                messages.error(request, 'Please correct the errors below and resubmit your claim.')
                return render(request, 'claims/claim_form.html', {'form': form})

            for img in extra_quotation_images:
                ClaimImage.objects.create(claim=claim, image=img, image_type='quotation')

            Notification.objects.create(
                notification_type='new_claim',
                title='New Claim Submitted',
                message=f'Claim {claim.claim_number} has been submitted by {claim.first_name} {claim.last_name}.',
                claim=claim,
            )

            messages.success(
                request,
                f'Claim {claim.claim_number} submitted successfully and is now available for employee review.'
            )
            return redirect('claim_success', claim_number=claim.claim_number)
        messages.error(request, 'Please correct the errors below and resubmit your claim.')
    else:
        form = ClaimForm()

    return render(request, 'claims/claim_form.html', {'form': form})


@login_required(login_url='internal_login')
@never_cache
@login_required(login_url='internal_login')
@never_cache
def claim_list(request):
    from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger

    claims = Claim.objects.all().order_by('-created_at')
    status_filter = request.GET.get('status')
    search_query = request.GET.get('q', '').strip()

    if status_filter:
        claims = claims.filter(status=status_filter)

    if search_query:
        from django.db.models import Q
        claims = claims.filter(
            Q(claim_number__icontains=search_query) |
            Q(first_name__icontains=search_query) |
            Q(last_name__icontains=search_query) |
            Q(claimant_email__icontains=search_query) |
            Q(claimant_phone__icontains=search_query) |
            Q(car_registration_number__icontains=search_query) |
            Q(incident_location__icontains=search_query)
        )
    
    # Pagination - 20 claims per page
    paginator = Paginator(claims, 20)
    page = request.GET.get('page')
    try:
        claims_page = paginator.page(page)
    except PageNotAnInteger:
        claims_page = paginator.page(1)
    except EmptyPage:
        claims_page = paginator.page(paginator.num_pages)
    
    context = {
        'claims': claims_page,
        'status_choices': Claim.STATUS_CHOICES,
        'current_status': status_filter,
        'search_query': search_query,
    }
    return render(request, 'claims/claim_list.html', context)


@login_required(login_url='internal_login')
@never_cache
def internal_claim_list(request):
    from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger

    claims = Claim.objects.select_related('opened_by').order_by('-created_at')
    status_filter = request.GET.get('status')
    search_query = request.GET.get('q', '').strip()

    if status_filter:
        claims = claims.filter(status=status_filter)

    if search_query:
        from django.db.models import Q
        claims = claims.filter(
            Q(claim_number__icontains=search_query) |
            Q(first_name__icontains=search_query) |
            Q(last_name__icontains=search_query) |
            Q(claimant_email__icontains=search_query) |
            Q(claimant_phone__icontains=search_query) |
            Q(car_registration_number__icontains=search_query) |
            Q(incident_location__icontains=search_query)
        )

    # Calculate counts from full queryset before pagination
    pending_count = claims.exclude(status__in=['approved', 'rejected']).filter(is_opened=True).count()
    approved_count = claims.filter(status='approved').count()
    rejected_count = claims.filter(status='rejected').count()

    # Pagination - 20 claims per page
    paginator = Paginator(claims, 20)
    page = request.GET.get('page')
    try:
        claims_page = paginator.page(page)
    except PageNotAnInteger:
        claims_page = paginator.page(1)
    except EmptyPage:
        claims_page = paginator.page(paginator.num_pages)

    context = {
        'claims': claims_page,
        'total_claims': paginator.count,
        'status_choices': Claim.STATUS_CHOICES,
        'current_status': status_filter,
        'search_query': search_query,
        'pending_count': pending_count,
        'approved_count': approved_count,
        'rejected_count': rejected_count,
        'paginator': paginator,
        'page_obj': claims_page,
    }
    return render(request, 'claims/internal_claim_list.html', context)


@login_required(login_url='internal_login')
@never_cache
def claim_loading(request, pk):
    """
    Shown when a reviewer clicks a claim from the list.
    Runs OCR + recommendation synchronously (fast with Tesseract + ONNX),
    then redirects straight to claim_detail with everything already cached.
    The reviewer never sees the claim page until analysis is complete.
    """
    claim = get_object_or_404(Claim, pk=pk)

    # --- Run OCR on all licence images ---
    ocr_results = []
    licence_fields = [
        ('drivers_license_front',             "Driver's License Front",             False),
        ('drivers_license_back',              "Driver's License Back",              False),
        ('driver_license_image',              "Driver's License (alternate)",       False),
        ('third_party_drivers_license_front', "Third Party Driver's License Front", True),
        ('third_party_drivers_license_back',  "Third Party Driver's License Back",  True),
    ]
    ocr_cache_update = {}
    for field, label, is_tp in licence_fields:
        image_field = getattr(claim, field, None)
        if not image_field:
            continue
        tmp_path = None
        try:
            # For R2/S3 storage, FieldFile.read() fails — download to a
            # local temp file first so validate_license_expiry can read it.
            local_path, is_tmp = _image_field_to_local_path(image_field)
            if is_tmp:
                tmp_path = local_path
            result = validate_license_expiry(local_path)
            if result:
                expiry = result.get('expiry_date')
                expiry_str = expiry.strftime('%Y-%m-%d') if expiry else None
                ocr_results.append({
                    'label': label,
                    'is_third_party': is_tp,
                    'status': result.get('status', 'inconclusive'),
                    'message': result.get('message', ''),
                    'expiry_date': expiry_str,
                    'ocr_source': result.get('ocr_source', 'local'),
                })
                ocr_cache_update[field] = {
                    'label': label,
                    'status': result.get('status', 'inconclusive'),
                    'expiry_date': expiry_str,
                    'ocr_source': result.get('ocr_source', 'local'),
                    'message': result.get('message', ''),
                }
        except Exception:
            pass
        finally:
            if tmp_path:
                try:
                    import os as _os
                    if _os.path.exists(tmp_path):
                        _os.unlink(tmp_path)
                except Exception:
                    pass

    # Persist OCR cache — merge into existing so previously-detected results
    # are never overwritten by None when OCR.space is temporarily unavailable.
    if ocr_cache_update:
        existing_cache = dict(claim.ocr_cache or {})
        for field, result in ocr_cache_update.items():
            if result:
                existing_cache[field] = result
        ocr_cache_to_save = _normalize_ocr_cache(existing_cache)
    else:
        ocr_cache_to_save = _normalize_ocr_cache(claim.ocr_cache or {})
    try:
        Claim.objects.filter(pk=pk).update(ocr_cache=ocr_cache_to_save)
    except Exception:
        pass

    # --- Build recommendation from OCR results + date/damage rules ---
    try:
        from django.utils import timezone
        reasons = []

        # Date rule — late submission
        if claim.incident_date and claim.created_at:
            try:
                deadline = SystemConfiguration.get_submission_deadline()
                incident_d = claim.incident_date
                if hasattr(incident_d, 'date'):
                    incident_d = incident_d.date()
                submission_d = claim.created_at
                if hasattr(submission_d, 'date'):
                    submission_d = submission_d.date()
                delta = (submission_d - incident_d).days
                if delta > deadline:
                    reasons.append({
                        'code': 'late_submission',
                        'label': f'Late Submission (>{deadline} days)',
                        'detail': (
                            f"Incident on {incident_d.strftime('%Y-%m-%d')}, submitted "
                            f"{submission_d.strftime('%Y-%m-%d')} ({delta} days later)."
                        ),
                        'days_elapsed': delta,
                    })
            except Exception:
                pass

        # Licence expiry rules — use OCR results we already have
        claimant_expired = next(
            (r for r in ocr_results if not r['is_third_party'] and r['status'] == 'failed' and r.get('expiry_date')),
            None
        )
        if claimant_expired:
            reasons.append({
                'code': 'claimant_licence_expired',
                'label': "Claimant's Driver's Licence Expired",
                'detail': f"{claimant_expired['label']} — expired on {claimant_expired['expiry_date']}.",
                'expiry_date': claimant_expired['expiry_date'],
            })

        tp_expired = next(
            (r for r in ocr_results if r['is_third_party'] and r['status'] == 'failed' and r.get('expiry_date')),
            None
        )
        if tp_expired:
            reasons.append({
                'code': 'tp_licence_expired',
                'label': "Third Party Driver's Licence Expired",
                'detail': f"{tp_expired['label']} — expired on {tp_expired['expiry_date']}.",
                'expiry_date': tp_expired['expiry_date'],
            })

        # Driving experience rule — licence must be held for 2+ years
        import datetime as _dt2
        _two_years_ago = _dt2.date.today() - _dt2.timedelta(days=730)

        claimant_issue = next(
            (r.get('issue_date') for r in ocr_results
             if not r['is_third_party'] and r.get('issue_date')), None
        )
        if claimant_issue:
            if isinstance(claimant_issue, str):
                try:
                    claimant_issue = _dt2.date.fromisoformat(claimant_issue)
                except ValueError:
                    claimant_issue = None
        if claimant_issue and claimant_issue > _two_years_ago:
            years_held = (_dt2.date.today() - claimant_issue).days / 365.25
            reasons.append({
                'code': 'insufficient_driving_experience',
                'label': "Insufficient Driving Experience",
                'detail': (
                    f"Claimant's licence was issued on {claimant_issue} "
                    f"({years_held:.1f} years ago). "
                    f"A minimum of 2 years driving experience is required."
                ),
            })

        # Damage detection rule — accident images only
        images = claim.images.filter(image_type='accident')
        if not images:
            reasons.append({'code': 'no_images_uploaded', 'label': 'No Claim Images Uploaded',
                            'detail': 'No vehicle/damage images uploaded.'})
        else:
            total = sum(len(img.detected_damages) for img in images if img.detected_damages)
            if total == 0:
                reasons.append({'code': 'no_damage_detected', 'label': 'No Vehicle Damage Detected',
                                'detail': 'No vehicle damage detected in uploaded images.'})

        con_count = len(reasons)
        icon_map = {
            'late_submission': 'bi-calendar-x',
            'claimant_licence_expired': 'bi-person-x-fill',
            'tp_licence_expired': 'bi-people-fill',
            'insufficient_driving_experience': 'bi-car-front',
            'no_images_uploaded': 'bi-images',
            'no_damage_detected': 'bi-clipboard-x',
        }
        factors = [{'type': 'con', 'icon': icon_map.get(r['code'], 'bi-exclamation-triangle-fill'),
                    'text': r.get('detail', ''), 'label': r.get('label', '')} for r in reasons]

        if con_count > 0:
            action, headline = 'reject', 'System suggests: REJECT this claim'
            confidence = round(min(98, (0.55 + 0.15 * con_count) * 100))
        else:
            action, headline = 'approve', 'System suggests: APPROVE this claim'
            confidence = 95
            import datetime as _dt
            # Timely submission
            if claim.incident_date and claim.created_at:
                try:
                    deadline = SystemConfiguration.get_submission_deadline()
                    incident_d = claim.incident_date
                    if hasattr(incident_d, 'date'):
                        incident_d = incident_d.date()
                    submission_d = claim.created_at
                    if hasattr(submission_d, 'date'):
                        submission_d = submission_d.date()
                    delta = (submission_d - incident_d).days
                    if delta <= deadline:
                        day_word = 'day' if delta == 1 else 'days'
                        factors.append({
                            'type': 'pro', 'icon': 'bi-calendar-check',
                            'label': 'Timely Submission',
                            'text': (f"Claim submitted on {submission_d.strftime('%Y-%m-%d')}, "
                                     f"{delta} {day_word} after the incident — within the {deadline}-day limit."),
                        })
                except Exception:
                    pass
            # Claimant licence valid
            claimant_valid = next(
                (r for r in ocr_results if not r['is_third_party'] and r['status'] == 'passed'), None)
            if claimant_valid:
                expiry_text = f" (valid until {claimant_valid['expiry_date']})" if claimant_valid.get('expiry_date') else ''
                factors.append({'type': 'pro', 'icon': 'bi-person-check-fill',
                                 'label': "Claimant's Licence Valid",
                                 'text': f"{claimant_valid['label']} — not expired{expiry_text}."})
            # Sufficient driving experience
            if claimant_issue and claimant_issue <= _two_years_ago:
                years_held = (_dt2.date.today() - claimant_issue).days / 365.25
                factors.append({'type': 'pro', 'icon': 'bi-car-front',
                                 'label': 'Sufficient Driving Experience',
                                 'text': f"Licence issued {claimant_issue} — {years_held:.1f} years driving experience (minimum 2 years met)."})
            # Third party licence valid
            tp_valid = next(
                (r for r in ocr_results if r['is_third_party'] and r['status'] == 'passed'), None)
            if tp_valid:
                expiry_text = f" (valid until {tp_valid['expiry_date']})" if tp_valid.get('expiry_date') else ''
                factors.append({'type': 'pro', 'icon': 'bi-people-fill',
                                 'label': "Third Party Licence Valid",
                                 'text': f"{tp_valid['label']} — not expired{expiry_text}."})
            # Damage detected
            images = claim.images.all()
            if images:
                parts_detected = []
                for img in images:
                    if img.detected_damages:
                        for d in img.detected_damages:
                            if isinstance(d, dict) and d.get('part'):
                                parts_detected.append(d['part'])
                parts_detected = list(dict.fromkeys(parts_detected))
                if parts_detected:
                    factors.append({
                        'type': 'pro', 'icon': 'bi-camera-fill',
                        'label': 'Vehicle Damage Detected',
                        'text': (f"Vehicle damage was detected on the uploaded images. "
                                 f"Damaged parts: {', '.join(parts_detected)}."),
                    })

        recommendation = {
            'action': action,
            'confidence': confidence,
            'headline': headline,
            'factors': factors,
            'evaluated_at': timezone.now().strftime('%b %d, %Y %H:%M'),
        }
        Claim.objects.filter(pk=pk).update(latest_recommendation=recommendation)
    except Exception:
        pass

    # Store OCR results on the session so claim_detail can read them
    request.session[f'ocr_results_{pk}'] = ocr_results

    return redirect('claim_detail', pk=pk)


def _get_suggested_garages(claim):
    """Return all garages sorted by rating, boosted if specialties match the claim's car make."""
    car_make = (claim.car_make or '').lower()
    garages_qs = Garage.objects.all()
    if car_make:
        from django.db.models import Case, When, IntegerField
        garages_qs = garages_qs.annotate(
            make_match=Case(
                When(specialties__icontains=car_make, then=0),
                When(specialties__icontains='all', then=1),
                default=2,
                output_field=IntegerField()
            )
        ).order_by('make_match', '-rating', 'name')
    else:
        garages_qs = garages_qs.order_by('-rating', 'name')
    return garages_qs


@login_required(login_url='internal_login')
@never_cache
@ensure_csrf_cookie
def claim_detail(request, pk):
    claim = get_object_or_404(Claim, pk=pk)

    if not claim.is_opened and claim.opened_by is None:
        claim.is_opened = True
        claim.opened_by = request.user
        claim.save(update_fields=['is_opened', 'opened_by'])

    # --- OCR (licence-expiry detection) -----------------------------------
    # The licence-expiry section must show a freshly-detected result every
    # time a claim is opened — never a stale result cached from the first
    # time the claim was viewed. This re-detection applies ONLY to the OCR
    # / expiry section; recommendation, damage detection, etc. keep their
    # own caching and are not affected.
    #
    # Flow:
    #   - Opened from the claim list → claim_loading already ran OCR and
    #     stashed the results on the session. Reuse those (no double OCR).
    #   - Opened directly (URL paste, refresh, bookmark, or any time later)
    #     → the session has nothing, so OCR runs now and the section always
    #     reflects the current licence status.
    ocr_results = request.session.pop(f'ocr_results_{pk}', [])
    run_ocr = bool(ocr_results)

    if not ocr_results:
        from .ocr_utils import validate_license_expiry
        licence_fields = [
            ('drivers_license_front',             "Driver's License Front",             False),
            ('drivers_license_back',              "Driver's License Back",              False),
            ('driver_license_image',              "Driver's License (alternate)",       False),
            ('third_party_drivers_license_front', "Third Party Driver's License Front", True),
            ('third_party_drivers_license_back',  "Third Party Driver's License Back",  True),
        ]
        ocr_cache_update = {}
        fresh_results = []
        for field, label, is_tp in licence_fields:
            image_field = getattr(claim, field, None)
            if not image_field:
                continue
            tmp_path = None
            try:
                local_path, is_tmp = _image_field_to_local_path(image_field)
                if is_tmp:
                    tmp_path = local_path
                result = validate_license_expiry(local_path)
                if result:
                    expiry = result.get('expiry_date')
                    expiry_str = expiry.strftime('%Y-%m-%d') if expiry else None
                    fresh_results.append({
                        'label':          label,
                        'is_third_party': is_tp,
                        'status':          result.get('status', 'inconclusive'),
                        'message':         result.get('message', ''),
                        'expiry_date':     expiry_str,
                        'ocr_source':      result.get('ocr_source', 'local'),
                    })
                    ocr_cache_update[field] = {
                        'label':       label,
                        'status':      result.get('status', 'inconclusive'),
                        'expiry_date': expiry_str,
                        'ocr_source':  result.get('ocr_source', 'local'),
                        'message':     result.get('message', ''),
                    }
            except Exception:
                pass
            finally:
                if tmp_path:
                    try:
                        import os as _os
                        if _os.path.exists(tmp_path):
                            _os.unlink(tmp_path)
                    except Exception:
                        pass
        # a previously-detected result is never overwritten by None when
        # OCR.space fails on a subsequent open (e.g. quota temporarily hit).
        if ocr_cache_update:
            existing_cache = dict(claim.ocr_cache or {})
            # Only update a field if we got a real result; keep the old value
            # if the new scan returned nothing (OCR backend unavailable).
            for field, result in ocr_cache_update.items():
                if result:  # only overwrite with a real result
                    existing_cache[field] = result
            ocr_cache_to_save = _normalize_ocr_cache(existing_cache)
            try:
                Claim.objects.filter(pk=pk).update(ocr_cache=ocr_cache_to_save)
                claim.ocr_cache = ocr_cache_to_save
            except Exception:
                pass

        # Drive the template's "fresh OCR" branch (id="ocr-driver" /
        # id="ocr-tp") instead of the cached branch, so the section shows the
        # just-detected result rather than the previous cached one.
        if fresh_results:
            ocr_results = fresh_results
            run_ocr = True

    # Part pricing suggestions matched against damaged parts.
    # Improved matching that also considers side words, deduplicates, and prioritizes exact matches
    from .models import PartPrice
    import re

    part_pricing_suggestions = []
    damaged = claim.damaged_parts or []

    SIDE_WORDS = {'front', 'rear', 'left', 'right', 'upper', 'lower', 'side'}
    CATEGORY_KEYWORDS = {
        'doors': {'door'},
        'glass': {'glass', 'window', 'windscreen', 'windshield'},
        'mirrors': {'mirror'},
        'lights': {'light', 'lamp', 'headlight', 'taillight', 'tail', 'indicator'},
        'wheels': {'wheel', 'tyre', 'tire', 'rim'},
        'body_panels': {'bumper', 'bonnet', 'hood', 'wing', 'fender', 'roof', 'boot', 'trunk', 'panel', 'quarter'},
    }

    def part_tokens(value, include_side=False):
        words = re.findall(r'[a-z0-9]+', (value or '').lower())
        if include_side:
            return [word for word in words if len(word) > 1]
        return [word for word in words if len(word) > 1 and word not in SIDE_WORDS]

    def infer_part_category(tokens):
        token_set = set(tokens)
        for category, keywords in CATEGORY_KEYWORDS.items():
            if token_set & keywords:
                return category
        return ''

    if damaged:
        price_rows = list(PartPrice.objects.order_by('category', 'part_name'))
        seen_price_ids = set()
        claim_make = (claim.car_make or '').strip().lower()
        claim_model = (claim.car_model or '').strip().lower()

        for selected_part in damaged:
            selected_tokens = part_tokens(selected_part)
            selected_tokens_with_side = part_tokens(selected_part, include_side=True)
            if not selected_tokens:
                continue
            selected_category = infer_part_category(selected_tokens)
            selected_phrase = ' '.join(selected_tokens)
            selected_phrase_with_side = ' '.join(selected_tokens_with_side)
            scored_matches = []

            for price in price_rows:
                price_tokens = part_tokens(price.part_name)
                price_tokens_with_side = part_tokens(price.part_name, include_side=True)
                price_phrase = ' '.join(price_tokens)
                price_phrase_with_side = ' '.join(price_tokens_with_side)
                
                # Core tokens overlap
                overlap = set(selected_tokens) & set(price_tokens)
                score = len(overlap) * 4

                # Exact match with side words
                if selected_phrase_with_side == price_phrase_with_side:
                    score += 20  # Big boost for exact match
                elif selected_phrase_with_side in price_phrase_with_side or price_phrase_with_side in selected_phrase_with_side:
                    score += 10
                
                # Phrase match without side words
                if selected_phrase and price_phrase and (selected_phrase in price_phrase or price_phrase in selected_phrase):
                    score += 8
                
                # Category match
                if selected_category and price.category == selected_category:
                    score += 3
                
                # Make/model match
                if claim_make and price.car_make and price.car_make.lower() == claim_make:
                    score += 2
                if claim_model and price.car_model and price.car_model.lower() == claim_model:
                    score += 2

                if score >= 4:
                    scored_matches.append((score, price))

            # Sort and take top matches, ensuring no duplicates
            for score, price in sorted(scored_matches, key=lambda item: (-item[0], item[1].part_name))[:5]:
                if price.id in seen_price_ids:
                    continue
                price.matched_damage_part = selected_part
                part_pricing_suggestions.append(price)
                seen_price_ids.add(price.id)

    # --- Recommendation: read from cache or re-evaluate ---
    recommendation = None
    try:
        force_refresh = request.GET.get('refresh_recommendation') == '1'
        cached = claim.latest_recommendation
        needs_refresh = (
            force_refresh or
            not cached or
            not cached.get('factors')
        )
        if needs_refresh and not force_refresh:
            try:
                recommendation = claim.evaluate_recommendation(save=True)
            except Exception:
                recommendation = cached or None
        elif force_refresh:
            recommendation = claim.evaluate_recommendation(save=True)
        else:
            recommendation = cached
    except Exception:
        recommendation = claim.latest_recommendation or None

    from .narrative_utils import analyze_incident_narrative
    narrative_analysis = analyze_incident_narrative(claim)

    # --- On-demand legacy-image backfill ------------------------------------------------------
    # Every time ANY claim is opened by a reviewer, if any images on it still don't
    # have the new `cropped_image` / `cropped_annotated_image` side-by-side outputs
    # (i.e. images uploaded before this feature existed), generate them in the
    # background so the first time anyone opens an old claim the UI automatically
    # gets populated.  Uses the same thread-as-daemon pattern as signals.py.
    def _backfill_missing_crops_for_claim(claim_pk):
        try:
            from django.core.files.base import ContentFile
            from claims.damage_detection import (
                detect_damages,
                generate_cropped_and_annotated,
            )
            from claims.models import ClaimImage as CI

            # Only touch images attached to this claim that still lack crops.
            from django.db.models import Q
            pending = list(
                CI.objects.filter(claim__pk=claim_pk)
                .filter(
                    Q(cropped_image__isnull=True) | Q(cropped_image='')
                    | Q(cropped_annotated_image__isnull=True) | Q(cropped_annotated_image='')
                )
                .values_list('pk', flat=True)
            )
            for img_pk in pending:
                try:
                    img = CI.objects.get(pk=img_pk)
                except CI.DoesNotExist:
                    continue
                if not img.image:
                    continue
                detections = img.detected_damages or []
                vehicle_bbox = None
                try:
                    if not detections:
                        img_path, is_tmp = _image_field_to_local_path(img.image)
                        try:
                            detections, vehicle_bbox = detect_damages(img_path)
                        finally:
                            if is_tmp:
                                _os.unlink(img_path)
                except Exception:
                    pass
                try:
                    img_path2, is_tmp2 = _image_field_to_local_path(img.image)
                    try:
                        crop_result = generate_cropped_and_annotated(img_path2, detections, vehicle_bbox=vehicle_bbox)
                    finally:
                        if is_tmp2:
                            _os.unlink(img_path2)
                except Exception:
                    continue
                orig_name = _os.path.basename(img.image.name)
                stem, _ = _os.path.splitext(orig_name)
                updates = {}
                try:
                    cropped_bytes = (crop_result or {}).get('cropped')
                    if cropped_bytes and not img.cropped_image:
                        img.cropped_image.save(
                            f'{stem}_cropped.jpg',
                            ContentFile(cropped_bytes),
                            save=False,
                        )
                        updates['cropped_image'] = img.cropped_image
                    cropped_ann_bytes = (crop_result or {}).get('cropped_annotated')
                    if cropped_ann_bytes and not img.cropped_annotated_image:
                        img.cropped_annotated_image.save(
                            f'{stem}_cropped_annotated.jpg',
                            ContentFile(cropped_ann_bytes),
                            save=False,
                        )
                        updates['cropped_annotated_image'] = img.cropped_annotated_image
                except Exception:
                    continue
                if detections and not img.detected_damages:
                    updates['detected_damages'] = detections
                if updates:
                    CI.objects.filter(pk=img.pk).update(**updates)
        except Exception:
            # Never break the claim_detail page because of a background backfill failure.
            pass

    import threading as _thr
    _bg = _thr.Thread(
        target=_backfill_missing_crops_for_claim,
        args=(claim.pk,),
        daemon=True,
    )
    _bg.start()

    context = {
        'claim': claim,
        'ocr_results': ocr_results,
        'run_ocr': run_ocr,
        'analysis_url': reverse('claim_analysis_api', args=[claim.pk]),
        'part_pricing_suggestions': part_pricing_suggestions,
        'recommendation': recommendation,
        'narrative_analysis': narrative_analysis,
        'excess_rate': SystemConfiguration.get_excess_rate(),
        'suggested_garages': _get_suggested_garages(claim),
        'ocr_cache': _normalize_ocr_cache(claim.ocr_cache),
        # Extra uploaded document images (2nd+ files for any multi-image field).
        'extra_documents': claim.images.exclude(image_type__in=['accident', 'quotation']),
    }
    return render(request, 'claims/claim_detail.html', context)


@login_required(login_url='internal_login')
@never_cache
def update_damaged_parts(request, pk):
    """Allow staff to set/update damaged parts on any claim — new or existing."""
    claim = get_object_or_404(Claim, pk=pk)
    if request.method == 'POST':
        import json as _json
        raw = request.POST.get('damaged_parts', '[]')
        try:
            parts = _json.loads(raw)
            if not isinstance(parts, list):
                parts = []
        except Exception:
            parts = []
        claim.damaged_parts = parts
        claim.save(update_fields=['damaged_parts'])
        messages.success(request, 'Damaged parts updated successfully.')
    return redirect('claim_detail', pk=pk)


@login_required(login_url='internal_login')
@never_cache
def update_claim_status(request, pk):
    claim = get_object_or_404(Claim, pk=pk)

    if request.method == 'POST':
        new_status = request.POST.get('status')
        if new_status in ['approved', 'rejected']:
            claim.status = new_status
            claim.save()

            # Create admin notification for status change
            ntype = 'claim_approved' if new_status == 'approved' else 'claim_rejected'
            Notification.objects.create(
                notification_type=ntype,
                title=f'Claim {new_status.capitalize()}',
                message=f'Claim {claim.claim_number} ({claim.first_name} {claim.last_name}) has been {new_status} by {request.user.get_full_name() or request.user.username}.',
                claim=claim,
            )

            messages.success(request, f'Claim has been {new_status}.')
        else:
            messages.error(request, 'Invalid status update.')

    return redirect('internal_claim_list')



@login_required(login_url='internal_login')
@never_cache
def dismiss_recommendation(request, pk):
    """
    Lets the reviewing employee press the "Ignore / Dismiss" button on the
    system recommendation panel so it stops cluttering the screen.
    Stores WHO dismissed it and WHEN for a full audit trail.
    """
    claim = get_object_or_404(Claim, pk=pk)
    if request.method == 'POST':
        from django.utils import timezone
        Claim.objects.filter(pk=claim.pk).update(
            recommendation_dismissed_at=timezone.now(),
            recommendation_dismissed_by=request.user,
        )
        messages.success(
            request,
            'System recommendation dismissed. You can continue reviewing this claim manually.',
        )
    return redirect('claim_detail', pk=claim.pk)


@login_required(login_url='internal_login')
@never_cache
def claim_delete_image(request, claim_id, image_id):
    claim = get_object_or_404(Claim, pk=claim_id)
    image = get_object_or_404(ClaimImage, pk=image_id, claim=claim)
    
    if request.method == 'POST':
        image.delete()
        messages.success(request, 'Image deleted successfully.')
        return redirect('claim_detail', pk=claim.pk)
    
    return render(
        request,
        'claims/confirm_delete.html',
        {'image': image, 'claim': claim}
    )


@login_required(login_url='/admin/login/')
@require_GET
@never_cache
def admin_recent_claims_api(request):
    """Return recent claims as JSON for the admin dashboard real-time feed.
    Only accessible to staff/admin users."""
    if not request.user.is_staff:
        return JsonResponse({'error': 'forbidden'}, status=403)

    claims = Claim.objects.select_related('opened_by').order_by('-created_at')[:15]
    payload = []
    for c in claims:
        payload.append({
            'id': c.pk,
            'claim_number': c.claim_number,
            'claimant': f'{c.first_name} {c.last_name}',
            'status': c.status,
            'status_display': c.get_status_display(),
            'is_opened': c.is_opened,
            'opened_by': c.opened_by_display or None,
            'created_at': c.created_at.isoformat(),
            'created_at_display': c.created_at.strftime('%d %b %Y, %H:%M'),
            'updated_at': c.updated_at.isoformat(),
        })

    # Also return live stats for the stat cards
    stats = {
        'total': Claim.objects.count(),
        'pending': Claim.objects.exclude(status__in=['approved', 'rejected']).count(),
        'approved': Claim.objects.filter(status='approved').count(),
        'rejected': Claim.objects.filter(status='rejected').count(),
    }

    return JsonResponse({'claims': payload, 'stats': stats})


@login_required(login_url='internal_login')
@never_cache
def internal_part_pricing(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden('You do not have permission to access this page.')

    def existing_parts_redirect():
        return redirect(f"{reverse('internal_part_pricing')}?view=existing#existing-parts")

    def parse_optional_decimal(field_name):
        raw_value = request.POST.get(field_name, '').strip()
        if not raw_value:
            return None
        try:
            value = Decimal(raw_value)
        except InvalidOperation:
            raise ValueError(f'{field_name} must be a valid number.')
        if value < 0:
            raise ValueError(f'{field_name} cannot be negative.')
        return value

    form = PartPriceForm(request.POST or None)
    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'delete_part':
            if not request.user.is_superuser:
                messages.error(request, 'Only superusers can delete parts.')
                return existing_parts_redirect()
            part = get_object_or_404(PartPrice, pk=request.POST.get('part_id'))
            part_name = part.part_name
            part.delete()
            messages.success(request, f'Part "{part_name}" deleted successfully.')
            return existing_parts_redirect()

        if action == 'update_part':
            part = get_object_or_404(PartPrice, pk=request.POST.get('part_id'))
            category = request.POST.get('category')
            valid_categories = {choice[0] for choice in PartPrice.CATEGORY_CHOICES}
            if category not in valid_categories:
                messages.error(request, 'Please choose a valid category.')
                return existing_parts_redirect()

            try:
                min_price = parse_optional_decimal('min_price')
                max_price = parse_optional_decimal('max_price')
                replacement_cost = parse_optional_decimal('full_replacement_cost')
            except ValueError:
                messages.error(request, 'Please enter valid non-negative price values.')
                return existing_parts_redirect()

            if min_price is not None and max_price is not None and max_price < min_price:
                messages.error(request, 'Max repair cost cannot be less than the min repair cost.')
                return existing_parts_redirect()

            part.category = category
            part.min_price = min_price
            part.max_price = max_price
            part.full_replacement_cost = replacement_cost
            part.estimated_repair_time = request.POST.get('estimated_repair_time', '').strip()
            part.save(update_fields=[
                'category', 'min_price', 'max_price',
                'full_replacement_cost', 'estimated_repair_time', 'updated_at'
            ])
            messages.success(request, f'Updated {part.part_name}.')
            return existing_parts_redirect()

        if form.is_valid():
            form.save()
            messages.success(request, 'Part price added successfully.')
            return redirect('internal_part_pricing')
        else:
            messages.error(request, 'Please correct the highlighted fields.')

    parts = PartPrice.objects.order_by('category', 'part_name')
    return render(request, 'claims/internal_part_pricing.html', {
        'form': form,
        'parts': parts,
        'part_categories': PartPrice.CATEGORY_CHOICES,
    })


@login_required(login_url='internal_login')
@login_required(login_url='internal_login')
@require_GET
@never_cache
def claim_analysis_api(request, pk):
    """
    Background analysis endpoint called by JavaScript after the claim detail
    page has loaded. Runs OCR + full recommendation in one shot and returns
    everything as JSON. Fast enough now with Tesseract + ONNX (~3-5s total).
    """
    claim = get_object_or_404(Claim, pk=pk)

    # --- OCR on all licence images ---
    ocr_data = []
    licence_fields = [
        ('drivers_license_front',             "Driver's License Front",             False),
        ('drivers_license_back',              "Driver's License Back",              False),
        ('driver_license_image',              "Driver's License (alternate)",       False),
        ('third_party_drivers_license_front', "Third Party Driver's License Front", True),
        ('third_party_drivers_license_back',  "Third Party Driver's License Back",  True),
    ]
    for field, label, is_tp in licence_fields:
        image_field = getattr(claim, field, None)
        if not image_field:
            continue
        tmp_path = None
        try:
            # R2/S3 FieldFiles don't support .path — download to a local
            # temp file first so validate_license_expiry can read it.
            local_path, is_tmp = _image_field_to_local_path(image_field)
            if is_tmp:
                tmp_path = local_path
            result = validate_license_expiry(local_path)
            if result:
                expiry = result.get('expiry_date')
                ocr_data.append({
                    'label': label,
                    'is_third_party': is_tp,
                    'status': result.get('status', 'inconclusive'),
                    'message': result.get('message', ''),
                    'expiry_date': expiry.strftime('%Y-%m-%d') if expiry else None,
                    'ocr_source': result.get('ocr_source', 'ocrspace'),
                })
        except Exception:
            pass
        finally:
            if tmp_path:
                try:
                    import os as _os
                    if _os.path.exists(tmp_path):
                        _os.unlink(tmp_path)
                except Exception:
                    pass

    # --- Full recommendation (includes OCR + date rules + damage check) ---
    try:
        recommendation = claim.evaluate_recommendation(save=True)
        if recommendation and not isinstance(recommendation.get('evaluated_at'), str):
            from django.utils import timezone
            recommendation['evaluated_at'] = timezone.now().strftime('%b %d, %Y %H:%M')
    except Exception:
        recommendation = claim.latest_recommendation or None

    return JsonResponse({
        'ocr': ocr_data,
        'recommendation': recommendation,
    })


@login_required(login_url='internal_login')
def mark_notification_read(request, pk):
    """Mark a single notification as read and redirect to its claim."""
    notif = get_object_or_404(Notification, pk=pk)
    notif.is_read = True
    notif.save(update_fields=['is_read'])
    if notif.claim_id:
        return redirect('claim_loading', pk=notif.claim_id)
    return redirect('internal_claim_list')


@login_required(login_url='internal_login')
def mark_all_notifications_read(request):
    """Mark all unread notifications as read."""
    if request.method == 'POST':
        Notification.objects.filter(is_read=False).update(is_read=True)
    return redirect(request.POST.get('next', 'internal_claim_list'))


@login_required(login_url='internal_login')
@require_GET
@never_cache
def notifications_api(request):
    """
    Lightweight endpoint polled by JS every 30 seconds to check for new
    unread notifications without a full page reload.
    """
    unread_count = Notification.objects.filter(is_read=False).count()
    notifications = []
    for n in Notification.objects.all()[:15]:
        notifications.append({
            'pk':        n.pk,
            'title':     n.title,
            'message':   n.message[:80],
            'type':      n.notification_type,
            'is_read':   n.is_read,
            'claim_id':  n.claim_id,
            'time_ago':  _time_ago(n.created_at),
        })
    return JsonResponse({'unread': unread_count, 'notifications': notifications})


def _time_ago(dt):
    """Return a human-friendly 'X minutes ago' string."""
    from django.utils import timezone
    diff = timezone.now() - dt
    seconds = int(diff.total_seconds())
    if seconds < 60:
        return 'just now'
    if seconds < 3600:
        m = seconds // 60
        return f'{m} minute{"s" if m != 1 else ""} ago'
    if seconds < 86400:
        h = seconds // 3600
        return f'{h} hour{"s" if h != 1 else ""} ago'
    d = seconds // 86400
    return f'{d} day{"s" if d != 1 else ""} ago'


# ── Quotation Request views ───────────────────────────────────────────────────

@login_required(login_url='internal_login')
@require_POST
def send_quotation_request(request, claim_pk):
    """
    Reviewer clicks 'Send Quotation Request' on a garage.
    Creates a QuotationRequest record and emails the garage a structured form
    with a unique response link.  Works for both registered (DB) garages and
    real-time (OSM) garages that are not in the system.
    """
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.html import strip_tags

    claim = get_object_or_404(Claim, pk=claim_pk)

    garage_id    = request.POST.get('garage_id')       # DB garage pk (may be absent)
    garage_name  = request.POST.get('garage_name', '').strip()
    garage_email = request.POST.get('garage_email', '').strip()

    if not garage_email:
        messages.error(request, 'Cannot send request: no email address for this garage.')
        return redirect('claim_detail', pk=claim_pk)

    # Look up registered garage if id was supplied
    garage_obj = None
    if garage_id:
        try:
            garage_obj = Garage.objects.get(pk=garage_id)
            garage_name = garage_name or garage_obj.name
            garage_email = garage_email or garage_obj.email
        except Garage.DoesNotExist:
            pass

    # Create the quotation request record
    qr = QuotationRequest.objects.create(
        claim=claim,
        garage=garage_obj,
        garage_name=garage_name,
        garage_email=garage_email,
        sent_by=request.user,
        damaged_parts_snapshot=claim.damaged_parts or [],
    )

    # Build the public response URL
    response_url = request.build_absolute_uri(
        f'/quotation/respond/{qr.token}/'
    )

    # Build email content
    subject = f'Repair Quotation Request — Claim {claim.claim_number}'

    # Collect the best available images for this claim
    # Priority: cropped_annotated > annotated > cropped > original (max 6 total)
    vehicle_images = []   # clean crops
    damage_images  = []   # annotated/damage images

    def abs_url(field):
        """Return an absolute URL for an image field — works for both R2 and local storage."""
        url = field.url
        if url.startswith('http://') or url.startswith('https://'):
            return url   # already absolute (R2 / S3)
        return request.build_absolute_uri(url)

    for img in claim.images.filter(image_type='accident')[:10]:
        if img.cropped_annotated_image:
            damage_images.append(abs_url(img.cropped_annotated_image))
        elif img.annotated_image:
            damage_images.append(abs_url(img.annotated_image))
        if img.cropped_image:
            vehicle_images.append(abs_url(img.cropped_image))
        elif img.image:
            vehicle_images.append(abs_url(img.image))

    context = {
        'claim': claim,
        'qr': qr,
        'garage_name': garage_name,
        'response_url': response_url,
        'damaged_parts': claim.damaged_parts or [],
        'reviewer': request.user.get_full_name() or request.user.username,
        'vehicle_images': vehicle_images[:3],   # max 3 clean images
        'damage_images': damage_images[:3],     # max 3 annotated images
    }
    html_message = render_to_string('claims/quotation_request_email.html', context)
    plain_message = strip_tags(html_message)

    try:
        send_mail(
            subject=subject,
            message=plain_message,
            html_message=html_message,
            from_email=None,   # uses DEFAULT_FROM_EMAIL from settings
            recipient_list=[garage_email],
            fail_silently=False,
        )
        messages.success(
            request,
            f'Quotation request sent to {garage_name} ({garage_email}). '
            f'They can respond directly through the secure link in the email.'
        )
    except Exception as exc:
        # Keep the record but flag the failure so reviewer knows
        qr.garage_notes = f'[EMAIL SEND FAILED: {exc}]'
        qr.save(update_fields=['garage_notes'])
        messages.warning(
            request,
            f'Quotation request recorded but email delivery failed: {exc}. '
            f'Contact the garage directly at {garage_email}.'
        )

    return redirect('claim_detail', pk=claim_pk)


def quotation_respond(request, token):
    """
    Public page — no login required.
    The garage opens this link from their email and fills in their quotation.
    The token is a UUID so it cannot be guessed.

    Workflow:
      * 'sent'                   → garage submits a priced quotation, or requests a physical inspection
      * 'inspection_requested'   → awaiting the assessor's accept/reject decision (read-only)
      * 'inspection_approved'    → garage submits the quotation after the inspection
      * 'inspection_rejected'    → inspection declined (read-only)
      * 'responded' / 'approved' → read-only confirmation
    """
    from django.utils import timezone as tz

    qr = get_object_or_404(QuotationRequest, token=token)

    # States that do not allow (re)submission — show the read-only page
    if qr.status in ('responded', 'approved', 'inspection_requested', 'inspection_rejected'):
        return render(request, 'claims/quotation_responded.html', {'qr': qr})

    errors = []

    if request.method == 'POST':
        def _decimal(key):
            raw = request.POST.get(key, '').strip()
            try:
                from decimal import Decimal
                return Decimal(raw) if raw else None
            except Exception:
                return None

        def _int(key):
            raw = request.POST.get(key, '').strip()
            try:
                return int(raw) if raw else None
            except Exception:
                return None

        garage_signatory = request.POST.get('garage_signatory', '').strip()
        preparer_name    = request.POST.get('preparer_name', '').strip()
        wants_inspection = request.POST.get('physical_inspection') == 'on'

        # Both the garage and the quotation preparer must be stated before submitting.
        if not garage_signatory:
            errors.append('Please state the garage name under "Submitted By (Garage)".')
        if not preparer_name:
            errors.append('Please provide the full name of the person who prepared this quotation.')

        if not errors and wants_inspection:
            # Record a physical-inspection request — no pricing yet. Once the
            # assessor accepts it the garage inspects the vehicle and then
            # completes the quotation using this same link.
            qr.garage_signatory        = garage_signatory
            qr.preparer_name           = preparer_name
            qr.status                  = 'inspection_requested'
            qr.inspection_requested_at = tz.now()
            qr.save(update_fields=[
                'garage_signatory', 'preparer_name', 'status', 'inspection_requested_at',
            ])

            Notification.objects.create(
                notification_type='new_claim',   # reuse type — shows in reviewer feed
                title='Physical Inspection Requested',
                message=(
                    f'{qr.display_garage_name} has requested a physical inspection for claim '
                    f'{qr.claim.claim_number} before quoting. '
                    f'Accept or reject it on the claim page.'
                ),
                claim=qr.claim,
            )

            return render(request, 'claims/quotation_responded.html', {'qr': qr})

        if not errors:
            labour_cost    = _decimal('labour_cost')
            parts_cost     = _decimal('parts_cost')
            total_quoted   = _decimal('total_quoted')
            estimated_days = _int('estimated_days')
            garage_notes   = request.POST.get('garage_notes', '').strip()

            # Auto-calculate total if not supplied
            if total_quoted is None and labour_cost is not None and parts_cost is not None:
                total_quoted = labour_cost + parts_cost

            # Prepend preparer name to notes so it's stored and visible in the system
            if preparer_name:
                prefix = f'Prepared by: {preparer_name}\n'
                garage_notes = prefix + garage_notes if garage_notes else prefix.strip()

            qr.garage_signatory = garage_signatory
            qr.preparer_name    = preparer_name
            qr.labour_cost      = labour_cost
            qr.parts_cost       = parts_cost
            qr.total_quoted     = total_quoted
            qr.estimated_days   = estimated_days
            qr.garage_notes     = garage_notes
            qr.status           = 'responded'
            qr.responded_at     = tz.now()
            qr.save()

            # Notify the reviewer
            Notification.objects.create(
                notification_type='new_claim',   # reuse type — shows in reviewer feed
                title='Garage Quotation Received',
                message=(
                    f'{qr.display_garage_name} has responded to the quotation request '
                    f'for claim {qr.claim.claim_number}. '
                    f'Total quoted: {qr.total_display}.'
                ),
                claim=qr.claim,
            )

            return render(request, 'claims/quotation_responded.html', {'qr': qr})

    # Collect images to show the garage while they fill the form
    vehicle_images = []
    damage_images  = []

    def abs_url(field):
        url = field.url
        if url.startswith('http://') or url.startswith('https://'):
            return url
        return request.build_absolute_uri(url)

    for img in qr.claim.images.filter(image_type='accident')[:6]:
        if img.cropped_annotated_image:
            damage_images.append(abs_url(img.cropped_annotated_image))
        elif img.annotated_image:
            damage_images.append(abs_url(img.annotated_image))
        if img.cropped_image:
            vehicle_images.append(abs_url(img.cropped_image))
        elif img.image:
            vehicle_images.append(abs_url(img.image))

    suggested_works = [
        'Panel Beating & Dent Removal',
        'Filling & Sanding',
        'Spray Painting',
        'Polishing',
        'Light Replacement (e.g. Headlights/Taillights)',
        'Wheel Alignment',
        'Suspension Repair',
        'Radiator/Cooling System Repair',
        'Panel Replacement',
        'Chassis/Frame Straightening',
        'Airbag Replacement',
        'Seatbelt Pretensioner Replacement',
        'Interior/Wiring Repair',
        'Full Interior Strip',
    ]

    return render(request, 'claims/quotation_respond.html', {
        'qr': qr,
        'vehicle_images': vehicle_images[:3],
        'damage_images': damage_images[:3],
        'suggested_works_list': suggested_works,
        'errors': errors,
        'post_inspection': qr.status == 'inspection_approved',
        'submitted_garage_signatory': request.POST.get('garage_signatory', '') if request.method == 'POST' else '',
        'submitted_preparer_name': request.POST.get('preparer_name', '') if request.method == 'POST' else '',
    })


@login_required(login_url='internal_login')
@require_POST
def log_manual_quotation(request, claim_pk):
    """
    For garages without a registered email address, the reviewer can still
    record the quotation they received by phone/visit directly inside the system.
    This keeps the full audit trail in-system and prevents off-system fraud.
    """
    from django.utils import timezone as tz
    from decimal import Decimal

    claim = get_object_or_404(Claim, pk=claim_pk)

    garage_name    = request.POST.get('garage_name', '').strip()
    garage_phone   = request.POST.get('garage_phone', '').strip()
    labour_cost    = request.POST.get('labour_cost', '').strip()
    parts_cost     = request.POST.get('parts_cost', '').strip()
    total_quoted   = request.POST.get('total_quoted', '').strip()
    estimated_days = request.POST.get('estimated_days', '').strip()
    garage_notes   = request.POST.get('garage_notes', '').strip()
    contact_method = request.POST.get('contact_method', 'phone').strip()

    if not garage_name:
        messages.error(request, 'Garage name is required.')
        return redirect('claim_detail', pk=claim_pk)

    def _dec(v):
        try:
            return Decimal(v) if v else None
        except Exception:
            return None

    def _int(v):
        try:
            return int(v) if v else None
        except Exception:
            return None

    labour  = _dec(labour_cost)
    parts   = _dec(parts_cost)
    total   = _dec(total_quoted)
    days    = _int(estimated_days)

    if total is None and labour is not None and parts is not None:
        total = labour + parts

    # Use a placeholder email to mark it as manually logged
    placeholder_email = f'manual-log@{garage_phone or "noemail"}.local'

    qr = QuotationRequest.objects.create(
        claim=claim,
        garage=None,
        garage_name=garage_name,
        garage_email=placeholder_email,
        sent_by=request.user,
        damaged_parts_snapshot=claim.damaged_parts or [],
        status='responded',
        responded_at=tz.now(),
        labour_cost=labour,
        parts_cost=parts,
        total_quoted=total,
        estimated_days=days,
        garage_notes=(
            f'[Manually logged via {contact_method}]'
            + (f' Phone: {garage_phone}' if garage_phone else '')
            + (f' — {garage_notes}' if garage_notes else '')
        ),
    )

    # Notify reviewers
    Notification.objects.create(
        notification_type='new_claim',
        title='Manual Quotation Logged',
        message=(
            f'{request.user.get_full_name() or request.user.username} manually logged '
            f'a quotation from {garage_name} for claim {claim.claim_number}. '
            f'Total: {qr.total_display}.'
        ),
        claim=claim,
    )

    messages.success(
        request,
        f'Quotation from {garage_name} recorded successfully. '
        f'It is now on file for claim {claim.claim_number}.'
    )
    return redirect('claim_detail', pk=claim_pk)


@login_required(login_url='internal_login')
@require_POST
def generate_quotation_link(request, claim_pk):
    """
    Creates a QuotationRequest record and returns the response URL as JSON.
    Used by the WhatsApp button — JS calls this, gets the link, then opens
    wa.me with the link pre-filled in the message body.
    """
    claim = get_object_or_404(Claim, pk=claim_pk)

    garage_name  = request.POST.get('garage_name', '').strip()
    garage_phone = request.POST.get('garage_phone', '').strip()
    garage_id    = request.POST.get('garage_id', '').strip()

    if not garage_name:
        return JsonResponse({'error': 'garage_name is required'}, status=400)

    garage_obj = None
    if garage_id:
        try:
            garage_obj = Garage.objects.get(pk=garage_id)
        except Garage.DoesNotExist:
            pass

    # Create or reuse an unsent quotation request for this garage+claim
    qr = QuotationRequest.objects.create(
        claim=claim,
        garage=garage_obj,
        garage_name=garage_name,
        garage_email=f'whatsapp-{garage_phone or "nophone"}@pending.local',
        sent_by=request.user,
        damaged_parts_snapshot=claim.damaged_parts or [],
    )

    response_url = request.build_absolute_uri(
        f'/quotation/respond/{qr.token}/'
    )

    # Collect best available images to share in the WhatsApp message
    def _abs(field):
        u = field.url
        return u if u.startswith('http') else request.build_absolute_uri(u)

    image_lines = []
    for img in claim.images.filter(image_type='accident')[:3]:
        if img.cropped_annotated_image:
            image_lines.append(_abs(img.cropped_annotated_image))
        elif img.annotated_image:
            image_lines.append(_abs(img.annotated_image))
        elif img.cropped_image:
            image_lines.append(_abs(img.cropped_image))
        elif img.image:
            image_lines.append(_abs(img.image))

    # Build the WhatsApp message
    vehicle = f'{claim.car_make or ""} {claim.car_model or ""}'.strip() or 'Vehicle'
    parts   = ', '.join(claim.damaged_parts or []) or 'see details in link'

    image_section = ''
    if image_lines:
        image_section = (
            '\n\n📸 Vehicle damage images (tap to view):\n'
            + '\n'.join(f'• {url}' for url in image_lines)
        )

    message = (
        f'Dear {garage_name},\n\n'
        f'We are requesting a repair quotation for claim {claim.claim_number}.\n'
        f'Vehicle: {vehicle}'
        + (f' ({claim.car_registration_number.upper()})' if claim.car_registration_number else '')
        + f'\nDamaged parts: {parts}'
        + image_section
        + f'\n\n📋 Please submit your quotation using this secure link:\n{response_url}'
        + f'\n\nThank you.'
    )

    # Clean phone to digits only for wa.me
    import re as _re
    clean_phone = _re.sub(r'[^\d+]', '', garage_phone)

    return JsonResponse({
        'response_url': response_url,
        'whatsapp_url': f'https://wa.me/{clean_phone}?text={urllib.parse.quote(message)}' if clean_phone else None,
        'message': message,
        'token': str(qr.token),
    })


@login_required(login_url='internal_login')
@require_GET
def quotation_requests_api(request, claim_pk):
    """
    Returns the current state of all quotation requests for a claim as JSON.
    Polled every 15 seconds by the claim detail page to show responses in real time.
    """
    claim = get_object_or_404(Claim, pk=claim_pk)
    data  = []
    for qr in claim.quotation_requests.select_related('sent_by').all():
        data.append({
            'id':               qr.pk,
            'garage_name':      qr.display_garage_name,
            'garage_email':     qr.garage_email,
            'status':           qr.status,
            'sent_at':          qr.sent_at.strftime('%b %d, %Y %H:%M'),
            'sent_by':          qr.sent_by.get_full_name() or qr.sent_by.username if qr.sent_by else '—',
            'responded_at':     qr.responded_at.strftime('%b %d, %Y %H:%M') if qr.responded_at else None,
            'labour_cost':      str(qr.labour_cost)      if qr.labour_cost      is not None else None,
            'parts_cost':       str(qr.parts_cost)       if qr.parts_cost       is not None else None,
            'total_quoted':     str(qr.total_quoted)     if qr.total_quoted     is not None else None,
            'estimated_days':   qr.estimated_days,
            'garage_notes':     qr.garage_notes or '',
            'total_display':    qr.total_display,
            'approved_at':      qr.approved_at.strftime('%b %d, %Y %H:%M') if qr.approved_at else None,
            'approved_by':      qr.approved_by.get_full_name() or qr.approved_by.username if qr.approved_by else None,
        })
    return JsonResponse({'quotations': data, 'count': len(data)})


@login_required(login_url='internal_login')
@require_POST
def approve_quotation(request, qr_pk):
    """
    Reviewer approves a responded quotation.
    Marks it as approved, sends an approval email to the garage,
    and redirects back to the claim detail page.
    """
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.html import strip_tags
    from django.utils import timezone as tz

    qr = get_object_or_404(QuotationRequest, pk=qr_pk)

    if qr.status != 'responded':
        messages.error(request, 'Only responded quotations can be approved.')
        return redirect('claim_detail', pk=qr.claim.pk)

    # Mark as approved
    qr.status      = 'approved'
    qr.approved_at = tz.now()
    qr.approved_by = request.user
    qr.save(update_fields=['status', 'approved_at', 'approved_by'])

    # Notify in system
    Notification.objects.create(
        notification_type='claim_approved',
        title='Quotation Approved',
        message=(
            f'{request.user.get_full_name() or request.user.username} approved the quotation '
            f'from {qr.display_garage_name} for claim {qr.claim.claim_number}. '
            f'Total: {qr.total_display}. Garage notified by email.'
        ),
        claim=qr.claim,
    )

    # Create (or reuse) the invoice record so the approval email can include a
    # direct link for the garage to file their invoice.
    invoice = getattr(qr, 'invoice', None)
    if invoice is None:
        invoice = GarageInvoice.objects.create(
            quotation=qr,
            claim=qr.claim,
            requested_by=request.user,
            garage_name=qr.display_garage_name,
            garage_email=qr.garage_email,
        )
    invoice_url = request.build_absolute_uri(f'/invoice/submit/{invoice.token}/')

    # Send approval email to the garage
    # Determine recipient — use garage email, skip placeholder emails
    garage_email = qr.garage_email
    is_placeholder = '@pending.local' in garage_email or '@noemail' in garage_email

    if not is_placeholder and garage_email:
        approved_at_str = qr.approved_at.strftime('%B %d, %Y at %H:%M')
        context = {
            'qr': qr,
            'claim': qr.claim,
            'garage_name': qr.display_garage_name,
            'approved_by': request.user.get_full_name() or request.user.username,
            'approved_at': approved_at_str,
            'invoice_url': invoice_url,
        }
        html_message  = render_to_string('claims/quotation_approval_email.html', context)
        plain_message = strip_tags(html_message)

        try:
            send_mail(
                subject=f'Quotation Approved — Claim {qr.claim.claim_number}',
                message=plain_message,
                html_message=html_message,
                from_email=None,
                recipient_list=[garage_email],
                fail_silently=False,
            )
            messages.success(
                request,
                f'Quotation from {qr.display_garage_name} approved. '
                f'Approval notification with invoice link sent to {garage_email}.'
            )
        except Exception as exc:
            messages.warning(
                request,
                f'Quotation approved but email delivery failed: {exc}. '
                f'Contact the garage directly at {garage_email}.'
            )
    else:
        # WhatsApp-only garage — no email to send
        messages.success(
            request,
            f'Quotation from {qr.display_garage_name} approved. '
            f'No email on file — notify the garage via WhatsApp. '
            f'Invoice link: {invoice_url}'
        )

    return redirect('claim_detail', pk=qr.claim.pk)


@login_required(login_url='internal_login')
@require_POST
def accept_inspection(request, qr_pk):
    """
    Reviewer accepts a garage's physical-inspection request.
    Sets a 2-week inspection deadline and emails the garage to collect the
    vehicle, inspect it, and then complete the quotation via the same link.
    """
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.html import strip_tags
    from django.utils import timezone as tz
    from datetime import timedelta

    qr = get_object_or_404(QuotationRequest, pk=qr_pk)

    if qr.status != 'inspection_requested':
        messages.error(request, 'This quotation is not awaiting an inspection decision.')
        return redirect('claim_detail', pk=qr.claim.pk)

    now = tz.now()
    qr.status                = 'inspection_approved'
    qr.inspection_decided_at = now
    qr.inspection_decided_by = request.user
    qr.inspection_deadline   = now + timedelta(days=14)
    qr.save(update_fields=[
        'status', 'inspection_decided_at', 'inspection_decided_by', 'inspection_deadline',
    ])

    Notification.objects.create(
        notification_type='new_claim',
        title='Physical Inspection Approved',
        message=(
            f'{request.user.get_full_name() or request.user.username} approved the physical '
            f'inspection requested by {qr.display_garage_name} for claim {qr.claim.claim_number}. '
            f'The garage has 14 days to inspect the vehicle and submit the quotation.'
        ),
        claim=qr.claim,
    )

    garage_email = qr.garage_email
    is_placeholder = '@pending.local' in garage_email or '@noemail' in garage_email

    if not is_placeholder and garage_email:
        context = {
            'qr': qr,
            'claim': qr.claim,
            'garage_name': qr.display_garage_name,
            'response_url': request.build_absolute_uri(f'/quotation/respond/{qr.token}/'),
            'approved_by': request.user.get_full_name() or request.user.username,
            'deadline': qr.inspection_deadline.strftime('%B %d, %Y'),
        }
        html_message  = render_to_string('claims/quotation_inspection_email.html', context)
        plain_message = strip_tags(html_message)

        try:
            send_mail(
                subject=f'Physical Inspection Approved — Claim {qr.claim.claim_number}',
                message=plain_message,
                html_message=html_message,
                from_email=None,
                recipient_list=[garage_email],
                fail_silently=False,
            )
            messages.success(
                request,
                f'Inspection approved. {qr.display_garage_name} has been emailed to collect, '
                f'inspect and quote the vehicle.'
            )
        except Exception as exc:
            messages.warning(
                request,
                f'Inspection approved but email delivery failed: {exc}. '
                f'Contact the garage directly at {garage_email}.'
            )
    else:
        messages.success(
            request,
            f'Inspection approved for {qr.display_garage_name}. '
            f'No email on file — notify the garage via WhatsApp.'
        )

    return redirect('claim_detail', pk=qr.claim.pk)


@login_required(login_url='internal_login')
@require_POST
def reject_inspection(request, qr_pk):
    """
    Reviewer declines a garage's physical-inspection request. The garage keeps
    the same link and may still submit a quotation based on the images on file.
    """
    from django.utils import timezone as tz

    qr = get_object_or_404(QuotationRequest, pk=qr_pk)

    if qr.status != 'inspection_requested':
        messages.error(request, 'This quotation is not awaiting an inspection decision.')
        return redirect('claim_detail', pk=qr.claim.pk)

    qr.status                = 'inspection_rejected'
    qr.inspection_decided_at = tz.now()
    qr.inspection_decided_by = request.user
    qr.save(update_fields=['status', 'inspection_decided_at', 'inspection_decided_by'])

    Notification.objects.create(
        notification_type='new_claim',
        title='Physical Inspection Declined',
        message=(
            f'{request.user.get_full_name() or request.user.username} declined the physical '
            f'inspection requested by {qr.display_garage_name} for claim {qr.claim.claim_number}.'
        ),
        claim=qr.claim,
    )

    messages.success(request, f'Physical inspection request from {qr.display_garage_name} declined.')
    return redirect('claim_detail', pk=qr.claim.pk)


@login_required(login_url='internal_login')
@require_POST
def resend_approval_email(request, qr_pk):
    """
    Retries sending the approval email to the garage without re-approving.
    Used when the initial send failed due to network issues.
    """
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.html import strip_tags

    qr = get_object_or_404(QuotationRequest, pk=qr_pk)

    if qr.status != 'approved':
        messages.error(request, 'This quotation has not been approved yet.')
        return redirect('claim_detail', pk=qr.claim.pk)

    garage_email = qr.garage_email
    is_placeholder = '@pending.local' in garage_email or '@noemail' in garage_email

    if is_placeholder or not garage_email:
        messages.warning(request, 'No valid email address on file for this garage.')
        return redirect('claim_detail', pk=qr.claim.pk)

    approved_at_str = qr.approved_at.strftime('%B %d, %Y at %H:%M') if qr.approved_at else '—'

    # Ensure an invoice record exists so the email can carry the filing link.
    invoice = getattr(qr, 'invoice', None)
    if invoice is None:
        invoice = GarageInvoice.objects.create(
            quotation=qr,
            claim=qr.claim,
            requested_by=request.user,
            garage_name=qr.display_garage_name,
            garage_email=qr.garage_email,
        )
    invoice_url = request.build_absolute_uri(f'/invoice/submit/{invoice.token}/')

    context = {
        'qr': qr,
        'claim': qr.claim,
        'garage_name': qr.display_garage_name,
        'approved_by': qr.approved_by.get_full_name() or qr.approved_by.username if qr.approved_by else '—',
        'approved_at': approved_at_str,
        'invoice_url': invoice_url,
    }
    html_message  = render_to_string('claims/quotation_approval_email.html', context)
    plain_message = strip_tags(html_message)

    try:
        send_mail(
            subject=f'Quotation Approved — Claim {qr.claim.claim_number}',
            message=plain_message,
            html_message=html_message,
            from_email=None,
            recipient_list=[garage_email],
            fail_silently=False,
        )
        messages.success(request, f'Approval email resent successfully to {garage_email}.')
    except Exception as exc:
        messages.error(request, f'Email still failing: {exc}. Check your network connection.')

    return redirect('claim_detail', pk=qr.claim.pk)


# ── Invoice views ─────────────────────────────────────────────────────────────

@login_required(login_url='internal_login')
@require_POST
def request_invoice(request, qr_pk):
    """
    Reviewer requests an invoice from an approved quotation.
    Creates a GarageInvoice record and emails/WhatsApps the garage a link.
    """
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.html import strip_tags

    qr = get_object_or_404(QuotationRequest, pk=qr_pk)

    # Allow invoice requests for any quotation status (sent, responded, approved)
    # If invoice already exists, reuse it (resend the link)
    if hasattr(qr, 'invoice'):
        invoice = qr.invoice
    else:
        invoice = GarageInvoice.objects.create(
            quotation=qr,
            claim=qr.claim,
            requested_by=request.user,
            garage_name=qr.display_garage_name,
            garage_email=qr.garage_email,
        )

    invoice_url = request.build_absolute_uri(f'/invoice/submit/{invoice.token}/')

    # Send via email if available
    is_placeholder = '@pending.local' in qr.garage_email or '@noemail' in qr.garage_email
    if not is_placeholder and qr.garage_email:
        context = {
            'invoice': invoice,
            'qr': qr,
            'claim': qr.claim,
            'garage_name': qr.display_garage_name,
            'invoice_url': invoice_url,
            'reviewer': request.user.get_full_name() or request.user.username,
        }
        html_msg = render_to_string('claims/invoice_request_email.html', context)
        try:
            send_mail(
                subject=f'Invoice Request — Claim {qr.claim.claim_number}',
                message=strip_tags(html_msg),
                html_message=html_msg,
                from_email=None,
                recipient_list=[qr.garage_email],
                fail_silently=False,
            )
            messages.success(request,
                f'Invoice request sent to {qr.display_garage_name} ({qr.garage_email}).')
        except Exception as exc:
            messages.warning(request,
                f'Invoice created but email failed: {exc}. '
                f'Share this link manually: {invoice_url}')
    else:
        # WhatsApp only — build wa.me link
        vehicle = f'{qr.claim.car_make or ""} {qr.claim.car_model or ""}'.strip() or 'Vehicle'
        msg = (
            f'Dear {qr.display_garage_name},\n\n'
            f'Your repair quotation for claim {qr.claim.claim_number} ({vehicle}) '
            f'has been approved. Please submit your invoice using this secure link:\n'
            f'{invoice_url}\n\nThank you.'
        )
        import re as _re
        clean_phone = _re.sub(r'[^\d+]', '', qr.garage_email.split('@')[0].replace('whatsapp-', ''))
        wa_url = f'https://wa.me/{clean_phone}?text={urllib.parse.quote(msg)}' if clean_phone else None
        if wa_url:
            messages.success(request,
                f'Invoice created. <a href="{wa_url}" target="_blank" class="alert-link">'
                f'Click here to send via WhatsApp</a>.')
        else:
            messages.success(request,
                f'Invoice created. Share this link with the garage: {invoice_url}')

    return redirect('claim_detail', pk=qr.claim.pk)


def invoice_submit(request, token):
    """
    Public page — no login required.
    Garage opens this link and submits their invoice.
    """
    from django.utils import timezone as tz

    invoice = get_object_or_404(GarageInvoice, token=token)

    if invoice.status in ('submitted', 'paid'):
        return render(request, 'claims/invoice_submitted.html', {'invoice': invoice})

    qr = invoice.quotation

    if request.method == 'POST':
        def _dec(k):
            try:
                from decimal import Decimal
                v = request.POST.get(k, '').strip()
                return Decimal(v) if v else None
            except Exception:
                return None

        labour      = _dec('labour_cost')
        parts       = _dec('parts_cost')
        total       = _dec('total_amount')
        if total is None and labour is not None and parts is not None:
            total = labour + parts

        invoice_number   = request.POST.get('invoice_number', '').strip()
        preparer_name    = request.POST.get('preparer_name', '').strip()
        line_items_notes = request.POST.get('line_items_notes', '').strip()

        # ── Validation: invoice total must not exceed approved quotation total ──
        exceeds_quote = False
        quoted_total  = qr.total_quoted
        if total is not None and quoted_total is not None and total > quoted_total:
            exceeds_quote = True
            # Flag in notes — reviewer will see the warning on the claim detail page
            flag_msg = (
                f'⚠️ INVOICE EXCEEDS APPROVED QUOTATION: '
                f'Invoice total K{total:,.2f} exceeds approved quote of K{quoted_total:,.2f} '
                f'(over by K{total - quoted_total:,.2f}). '
                f'Reviewer must verify before payment.'
            )
            line_items_notes = flag_msg + ('\n\n' + line_items_notes if line_items_notes else '')

        invoice.labour_cost      = labour
        invoice.parts_cost       = parts
        invoice.total_amount     = total
        invoice.invoice_number   = invoice_number
        invoice.preparer_name    = preparer_name
        invoice.line_items_notes = line_items_notes
        invoice.status           = 'submitted'
        invoice.submitted_at     = tz.now()
        invoice.save()

        # Notify reviewer
        notif_msg = (
            f'{invoice.garage_name} has submitted an invoice for '
            f'claim {invoice.claim.claim_number}. '
            f'Amount: {invoice.total_display}.'
        )
        if exceeds_quote:
            notif_msg += (
                f' ⚠️ WARNING: Invoice amount (K{total:,.2f}) EXCEEDS '
                f'approved quotation (K{quoted_total:,.2f}). Review before payment.'
            )
        Notification.objects.create(
            notification_type='new_claim',
            title='Invoice Submitted' + (' ⚠️ Exceeds Quote' if exceeds_quote else ''),
            message=notif_msg,
            claim=invoice.claim,
        )

        return render(request, 'claims/invoice_submitted.html', {'invoice': invoice})

    # Collect images for the garage
    vehicle_images = []
    damage_images  = []

    def abs_url(field):
        url = field.url
        if url.startswith('http://') or url.startswith('https://'):
            return url
        return request.build_absolute_uri(url)

    for img in invoice.claim.images.filter(image_type='accident')[:6]:
        if img.cropped_annotated_image:
            damage_images.append(abs_url(img.cropped_annotated_image))
        elif img.annotated_image:
            damage_images.append(abs_url(img.annotated_image))
        if img.cropped_image:
            vehicle_images.append(abs_url(img.cropped_image))
        elif img.image:
            vehicle_images.append(abs_url(img.image))

    # Parse quotation line items from notes to pre-fill invoice
    import re as _re
    quotation_line_items = []
    notes = qr.garage_notes or ''
    if 'ITEMISED BREAKDOWN' in notes:
        for line in notes.split('\n'):
            line = line.strip()
            if not line or line.startswith('ITEMISED') or line.startswith('Prepared'):
                continue
            # Try to extract amount from end: "01. Front Bumper (part) — K 850.00"
            m = _re.match(r'^\d+\.\s+(.+?)\s+\((\w+)\)\s+[—-]\s+K\s*([\d.]+)$', line)
            if m:
                quotation_line_items.append({
                    'description': m.group(1),
                    'type': m.group(2),
                    'amount': m.group(3),
                })
            else:
                # Plain line — just description, no amount yet
                clean = _re.sub(r'^\d+\.\s+', '', line)
                if clean:
                    quotation_line_items.append({'description': clean, 'type': 'part', 'amount': ''})

    return render(request, 'claims/invoice_form.html', {
        'invoice': invoice,
        'qr': qr,
        'vehicle_images': vehicle_images[:3],
        'damage_images':  damage_images[:3],
        'quotation_line_items': quotation_line_items,
    })


@login_required(login_url='internal_login')
@require_GET
def invoice_status_api(request, claim_pk):
    """Returns current invoice status for all invoices on a claim as JSON."""
    claim = get_object_or_404(Claim, pk=claim_pk)
    data  = []
    for inv in claim.invoices.select_related('quotation', 'paid_by', 'requested_by').all():
        data.append({
            'id':               inv.pk,
            'garage_name':      inv.garage_name,
            'status':           inv.status,
            'invoice_ref':      inv.invoice_ref,
            'requested_at':     inv.requested_at.strftime('%b %d, %Y %H:%M'),
            'submitted_at':     inv.submitted_at.strftime('%b %d, %Y %H:%M') if inv.submitted_at else None,
            'paid_at':          inv.paid_at.strftime('%b %d, %Y %H:%M') if inv.paid_at else None,
            'paid_by':          inv.paid_by.get_full_name() or inv.paid_by.username if inv.paid_by else None,
            'payment_method':   inv.get_payment_method_display() if inv.payment_method else None,
            'payment_reference':inv.payment_reference,
            'labour_cost':      str(inv.labour_cost)   if inv.labour_cost   is not None else None,
            'parts_cost':       str(inv.parts_cost)    if inv.parts_cost    is not None else None,
            'total_amount':     str(inv.total_amount)  if inv.total_amount  is not None else None,
            'total_display':    inv.total_display,
            'quotation_total':  str(inv.quotation.total_quoted) if inv.quotation.total_quoted is not None else None,
            'excess_rate':      str(SystemConfiguration.get_excess_rate()),
            'line_items_notes': inv.line_items_notes,
            'preparer_name':    inv.preparer_name,
            'invoice_number':   inv.invoice_number,
            'quotation_id':     inv.quotation.pk,
        })
    return JsonResponse({'invoices': data, 'count': len(data)})


@login_required(login_url='internal_login')
@require_POST
def mark_invoice_paid(request, invoice_pk):
    """Reviewer marks an invoice as paid and records payment details."""
    from django.utils import timezone as tz
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.html import strip_tags

    invoice = get_object_or_404(GarageInvoice, pk=invoice_pk)

    if invoice.status != 'submitted':
        messages.error(request, 'Only submitted invoices can be marked as paid.')
        return redirect('claim_detail', pk=invoice.claim.pk)

    invoice.status            = 'paid'
    invoice.paid_at           = tz.now()
    invoice.paid_by           = request.user
    invoice.payment_method    = request.POST.get('payment_method', '').strip()
    invoice.payment_reference = request.POST.get('payment_reference', '').strip()
    invoice.payment_notes     = request.POST.get('payment_notes', '').strip()
    invoice.save()

    Notification.objects.create(
        notification_type='claim_approved',
        title='Invoice Paid',
        message=(
            f'{request.user.get_full_name() or request.user.username} marked the invoice '
            f'from {invoice.garage_name} as paid for claim {invoice.claim.claim_number}. '
            f'Amount: {invoice.total_display}. '
            f'Method: {invoice.get_payment_method_display()}. '
            f'Ref: {invoice.payment_reference or "N/A"}.'
        ),
        claim=invoice.claim,
    )

    # Notify garage
    is_placeholder = '@pending.local' in invoice.garage_email or '@noemail' in invoice.garage_email
    if not is_placeholder and invoice.garage_email:
        paid_at_str = invoice.paid_at.strftime('%B %d, %Y at %H:%M')
        context = {
            'invoice': invoice,
            'claim': invoice.claim,
            'garage_name': invoice.garage_name,
            'paid_by': request.user.get_full_name() or request.user.username,
            'paid_at': paid_at_str,
        }
        html_msg = render_to_string('claims/invoice_payment_notification_email.html', context)
        try:
            send_mail(
                subject=f'Payment Confirmed — Claim {invoice.claim.claim_number}',
                message=strip_tags(html_msg),
                html_message=html_msg,
                from_email=None,
                recipient_list=[invoice.garage_email],
                fail_silently=True,
            )
        except Exception:
            pass

    messages.success(request,
        f'Invoice from {invoice.garage_name} marked as paid. '
        f'Payment reference: {invoice.payment_reference or "N/A"}.')

    # Notify claimant of their excess amount
    from decimal import Decimal
    excess_rate   = SystemConfiguration.get_excess_rate()
    if invoice.total_amount and invoice.claim.claimant_email:
        excess_amt   = (invoice.total_amount * excess_rate / Decimal('100')).quantize(Decimal('0.01'))
        insurer_amt  = invoice.total_amount - excess_amt
        try:
            from django.core.mail import send_mail
            from django.utils.html import strip_tags
            subject = f'Repair Cost Excess Notice — Claim {invoice.claim.claim_number}'
            html = f"""
            <div style="font-family:Segoe UI,sans-serif;max-width:600px;margin:0 auto;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;">
              <div style="background:#0f172a;padding:24px 32px;">
                <h2 style="color:#fff;margin:0;font-size:18px;">FraudGuard Insurance</h2>
                <p style="color:rgba(255,255,255,.7);margin:4px 0 0;font-size:13px;">Claims &amp; Assessments Division</p>
              </div>
              <div style="padding:28px 32px;">
                <p style="color:#374151;font-size:15px;">Dear <strong>{invoice.claim.first_name} {invoice.claim.last_name}</strong>,</p>
                <p style="color:#374151;font-size:14px;line-height:1.6;">
                  The repairs to your vehicle for claim <strong>{invoice.claim.claim_number}</strong> have been completed
                  and the invoice has been processed.
                </p>
                <div style="background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:16px 20px;margin:20px 0;">
                  <div style="font-weight:700;color:#92400e;margin-bottom:10px;">Excess Payment Required</div>
                  <table style="width:100%;font-size:14px;border-collapse:collapse;">
                    <tr><td style="color:#374151;padding:4px 0;">Total Repair Cost</td><td style="text-align:right;font-weight:600;">K{invoice.total_amount:,.2f}</td></tr>
                    <tr><td style="color:#b45309;padding:4px 0;">Your Excess ({excess_rate}%)</td><td style="text-align:right;font-weight:700;color:#b45309;">K{excess_amt:,.2f}</td></tr>
                    <tr style="border-top:1px solid #fde68a;"><td style="color:#166534;padding:6px 0 0;font-weight:600;">Covered by Insurer</td><td style="text-align:right;font-weight:700;color:#166534;padding-top:6px;">K{insurer_amt:,.2f}</td></tr>
                  </table>
                </div>
                <p style="color:#374151;font-size:14px;line-height:1.6;">
                  Please arrange payment of your excess amount of <strong>K{excess_amt:,.2f}</strong>
                  to FraudGuard Insurance at your earliest convenience.
                </p>
                <p style="color:#64748b;font-size:12px;margin-top:20px;">
                  Claim Reference: {invoice.claim.claim_number} &nbsp;·&nbsp; Invoice Ref: {invoice.invoice_ref}
                </p>
              </div>
            </div>"""
            send_mail(
                subject=subject,
                message=strip_tags(html),
                html_message=html,
                from_email=None,
                recipient_list=[invoice.claim.claimant_email],
                fail_silently=True,
            )
        except Exception:
            pass

    return redirect('claim_detail', pk=invoice.claim.pk)


@login_required(login_url='internal_login')
@never_cache
def internal_reports(request):
    """
    Reports dashboard — all 5 report types with optional date range filtering.
    Superuser/admin only.
    """
    if not request.user.is_superuser:
        return HttpResponseForbidden('You do not have permission to access reports.')
    from django.db.models import Count, Sum, Avg, Q, F
    from django.db.models.functions import TruncMonth, TruncDate
    from django.utils import timezone as tz
    from datetime import date, timedelta
    import json as _json

    # ── Date range filter ──────────────────────────────────────────────────────
    today      = date.today()
    date_from_str = request.GET.get('date_from', (today - timedelta(days=30)).isoformat())
    date_to_str   = request.GET.get('date_to',   today.isoformat())
    try:
        date_from = date.fromisoformat(date_from_str)
        date_to   = date.fromisoformat(date_to_str)
    except ValueError:
        date_from = today - timedelta(days=30)
        date_to   = today

    claims_qs = Claim.objects.filter(
        created_at__date__gte=date_from,
        created_at__date__lte=date_to,
    )

    # ── 1. Claims Analytics ────────────────────────────────────────────────────
    total_claims     = claims_qs.count()
    by_status        = dict(claims_qs.values_list('status').annotate(c=Count('id')).values_list('status','c'))
    pending          = by_status.get('pending', 0)
    approved         = by_status.get('approved', 0)
    rejected         = by_status.get('rejected', 0)
    under_review     = by_status.get('under_review', 0)
    auto_rejected    = claims_qs.filter(auto_rejected_at__isnull=False).count()

    # Claims over time (by day)
    claims_over_time = list(
        claims_qs.annotate(day=TruncDate('created_at'))
        .values('day').annotate(count=Count('id')).order_by('day')
    )
    claims_chart_labels = [str(r['day']) for r in claims_over_time]
    claims_chart_data   = [r['count'] for r in claims_over_time]

    # By province
    by_province = list(
        claims_qs.exclude(province='').values('province')
        .annotate(count=Count('id')).order_by('-count')[:10]
    )

    # Avg days to decision
    decided = claims_qs.filter(status__in=['approved','rejected'])
    avg_days_to_decision = None
    if decided.exists():
        from django.db.models import ExpressionWrapper, DurationField
        deltas = []
        for c in decided[:200]:
            if c.created_at:
                deltas.append((tz.now() - c.created_at).days)
        avg_days_to_decision = round(sum(deltas) / len(deltas), 1) if deltas else None

    # ── 2. Fraud Risk ──────────────────────────────────────────────────────────
    # Auto-rejection reasons breakdown
    rejection_reasons_raw = {}
    for c in claims_qs.filter(rejection_reasons__isnull=False).exclude(rejection_reasons=[]):
        reasons = c.rejection_reasons or []
        for r in reasons:
            code = r.get('code', 'unknown')
            rejection_reasons_raw[code] = rejection_reasons_raw.get(code, 0) + 1
    rejection_reasons = sorted(rejection_reasons_raw.items(), key=lambda x: -x[1])

    # Repeat claimants (same phone, multiple claims)
    repeat_claimants = list(
        claims_qs.values('claimant_phone')
        .annotate(count=Count('id'))
        .filter(count__gte=2)
        .order_by('-count')[:10]
    )

    # Invoices exceeding quotation
    from claims.models import GarageInvoice
    exceeded_invoices = GarageInvoice.objects.filter(
        status__in=['submitted','paid'],
        total_amount__isnull=False,
        quotation__total_quoted__isnull=False,
    ).filter(
        total_amount__gt=F('quotation__total_quoted')
    ).select_related('claim', 'quotation')[:20]

    # ── 3. Garage Performance ──────────────────────────────────────────────────
    from claims.models import QuotationRequest
    garage_stats = list(
        QuotationRequest.objects.filter(
            sent_at__date__gte=date_from,
            sent_at__date__lte=date_to,
        ).exclude(garage_name='')
        .values('garage_name', 'garage_email')
        .annotate(
            total_requests=Count('id'),
            responded=Count('id', filter=Q(status__in=['responded','approved'])),
            approved=Count('id', filter=Q(status='approved')),
            avg_quote=Avg('total_quoted'),
        )
        .order_by('-total_requests')[:20]
    )

    # ── 4. Financial Summary ───────────────────────────────────────────────────
    invoices_qs = GarageInvoice.objects.filter(
        requested_at__date__gte=date_from,
        requested_at__date__lte=date_to,
    )
    total_invoiced  = invoices_qs.filter(status='paid').aggregate(t=Sum('total_amount'))['t'] or 0
    total_quoted_sum = QuotationRequest.objects.filter(
        sent_at__date__gte=date_from,
        sent_at__date__lte=date_to,
        status='approved',
    ).aggregate(t=Sum('total_quoted'))['t'] or 0
    invoice_variance = float(total_invoiced) - float(total_quoted_sum)

    paid_invoices = list(
        invoices_qs.filter(status='paid')
        .values('payment_method')
        .annotate(count=Count('id'), total=Sum('total_amount'))
        .order_by('-total')
    )

    # ── 5. Claim Summary (recent 50 for table) ─────────────────────────────────
    recent_claims = claims_qs.select_related('opened_by').order_by('-created_at')[:50]

    context = {
        'date_from':        date_from,
        'date_to':          date_to,
        # Analytics
        'total_claims':     total_claims,
        'pending':          pending,
        'approved':         approved,
        'rejected':         rejected,
        'under_review':     under_review,
        'auto_rejected':    auto_rejected,
        'claims_chart_labels': _json.dumps(claims_chart_labels),
        'claims_chart_data':   _json.dumps(claims_chart_data),
        'by_province':      by_province,
        'avg_days_to_decision': avg_days_to_decision,
        # Fraud
        'rejection_reasons': rejection_reasons,
        'repeat_claimants':  repeat_claimants,
        'exceeded_invoices': exceeded_invoices,
        # Garage
        'garage_stats':     garage_stats,
        # Financial
        'total_invoiced':   total_invoiced,
        'total_quoted_sum': total_quoted_sum,
        'invoice_variance': invoice_variance,
        'paid_invoices':    paid_invoices,
        # Summary table
        'recent_claims':    recent_claims,
        'excess_rate':      SystemConfiguration.get_excess_rate(),
    }
    return render(request, 'claims/internal_reports.html', context)


# ── PDF Report Downloads ───────────────────────────────────────────────────────

@login_required(login_url='internal_login')
def download_report_pdf(request, report_type):
    """Generate and download a PDF for the selected report type."""
    if not request.user.is_superuser:
        return HttpResponseForbidden('Admin access required.')

    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
    from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
    from django.http import HttpResponse
    from django.db.models import Count, Sum, Avg, Q, F
    from datetime import date, timedelta
    import io

    # Date range
    today     = date.today()
    date_from_str = request.GET.get('date_from', (today - timedelta(days=30)).isoformat())
    date_to_str   = request.GET.get('date_to', today.isoformat())
    try:
        date_from = date.fromisoformat(date_from_str)
        date_to   = date.fromisoformat(date_to_str)
    except ValueError:
        date_from = today - timedelta(days=30)
        date_to   = today

    # ── PDF setup ──────────────────────────────────────────────────────────────
    buffer = io.BytesIO()
    doc    = SimpleDocTemplate(buffer, pagesize=A4,
                               leftMargin=2*cm, rightMargin=2*cm,
                               topMargin=2*cm, bottomMargin=2*cm)

    styles  = getSampleStyleSheet()
    PRIMARY = colors.HexColor('#1d4ed8')
    DARK    = colors.HexColor('#0f172a')
    GRAY    = colors.HexColor('#64748b')
    LIGHT   = colors.HexColor('#f8fafc')
    RED     = colors.HexColor('#dc2626')
    GREEN   = colors.HexColor('#16a34a')

    title_style = ParagraphStyle('title', parent=styles['Title'],
                                 textColor=DARK, fontSize=18, spaceAfter=4)
    sub_style   = ParagraphStyle('sub',   parent=styles['Normal'],
                                 textColor=GRAY, fontSize=9, spaceAfter=12)
    head_style  = ParagraphStyle('head',  parent=styles['Heading2'],
                                 textColor=PRIMARY, fontSize=11, spaceBefore=12, spaceAfter=6)
    normal      = ParagraphStyle('norm',  parent=styles['Normal'],
                                 fontSize=9, leading=13)
    small_gray  = ParagraphStyle('sg',    parent=styles['Normal'],
                                 fontSize=8, textColor=GRAY)

    def header_table():
        return Table(
            [[Paragraph('<b>FraudGuard Insurance</b>', ParagraphStyle('hdr', fontSize=12, textColor=colors.white)),
              Paragraph(f'{report_type.replace("_"," ").title()} Report<br/>'
                        f'<font size=8>{date_from.strftime("%b %d, %Y")} — {date_to.strftime("%b %d, %Y")}</font>',
                        ParagraphStyle('hdr2', fontSize=10, textColor=colors.white, alignment=TA_RIGHT))]],
            colWidths=['60%','40%'],
            style=TableStyle([
                ('BACKGROUND', (0,0), (-1,-1), PRIMARY),
                ('ROWBACKGROUNDS', (0,0), (-1,-1), [PRIMARY]),
                ('TOPPADDING',   (0,0), (-1,-1), 10),
                ('BOTTOMPADDING',(0,0), (-1,-1), 10),
                ('LEFTPADDING',  (0,0), (-1,-1), 12),
                ('RIGHTPADDING', (0,0), (-1,-1), 12),
                ('ROUNDEDCORNERS', (0,0), (-1,-1), 6),
            ])
        )

    def styled_table(headers, rows, col_widths=None):
        data = [headers] + rows
        t = Table(data, colWidths=col_widths, repeatRows=1)
        t.setStyle(TableStyle([
            ('BACKGROUND',    (0,0), (-1,0), PRIMARY),
            ('TEXTCOLOR',     (0,0), (-1,0), colors.white),
            ('FONTNAME',      (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE',      (0,0), (-1,0), 8),
            ('FONTSIZE',      (0,1), (-1,-1), 8),
            ('ROWBACKGROUNDS',(0,1), (-1,-1), [colors.white, LIGHT]),
            ('GRID',          (0,0), (-1,-1), 0.3, colors.HexColor('#e2e8f0')),
            ('TOPPADDING',    (0,0), (-1,-1), 5),
            ('BOTTOMPADDING', (0,0), (-1,-1), 5),
            ('LEFTPADDING',   (0,0), (-1,-1), 6),
            ('RIGHTPADDING',  (0,0), (-1,-1), 6),
            ('VALIGN',        (0,0), (-1,-1), 'MIDDLE'),
        ]))
        return t

    story = [header_table(), Spacer(1, 0.4*cm)]
    claims_qs = Claim.objects.filter(
        created_at__date__gte=date_from,
        created_at__date__lte=date_to,
    )

    # ── Build content per report type ─────────────────────────────────────────
    if report_type == 'analytics':
        story.append(Paragraph('Claims Analytics Report', title_style))
        story.append(Paragraph(
            f'Period: {date_from.strftime("%B %d, %Y")} — {date_to.strftime("%B %d, %Y")}  |  '
            f'Generated by: {request.user.get_full_name() or request.user.username}  |  '
            f'Date: {today.strftime("%B %d, %Y")}', sub_style))
        story.append(HRFlowable(color=PRIMARY, thickness=1.5, spaceAfter=10))

        # KPIs
        by_status = dict(claims_qs.values_list('status').annotate(c=Count('id')).values_list('status','c'))
        kpi_data  = [
            ['Total Claims', str(claims_qs.count())],
            ['Pending',      str(by_status.get('pending',0))],
            ['Approved',     str(by_status.get('approved',0))],
            ['Rejected',     str(by_status.get('rejected',0))],
            ['Auto-Rejected',str(claims_qs.filter(auto_rejected_at__isnull=False).count())],
            ['Under Review', str(by_status.get('under_review',0))],
        ]
        story.append(Paragraph('Key Metrics', head_style))
        story.append(styled_table(['Metric','Value'], kpi_data, ['70%','30%']))
        story.append(Spacer(1,0.4*cm))

        # By province
        by_prov = list(claims_qs.exclude(province='').values('province').annotate(c=Count('id')).order_by('-c')[:15])
        if by_prov:
            story.append(Paragraph('Claims by Province', head_style))
            story.append(styled_table(['Province','Claims'],
                [[p['province'], str(p['c'])] for p in by_prov], ['70%','30%']))

    elif report_type == 'fraud':
        story.append(Paragraph('Fraud Risk Report', title_style))
        story.append(Paragraph(
            f'Period: {date_from.strftime("%B %d, %Y")} — {date_to.strftime("%B %d, %Y")}  |  '
            f'Generated by: {request.user.get_full_name() or request.user.username}', sub_style))
        story.append(HRFlowable(color=RED, thickness=1.5, spaceAfter=10))

        # Rejection reasons
        reasons = {}
        for c in claims_qs.filter(rejection_reasons__isnull=False).exclude(rejection_reasons=[]):
            for r in (c.rejection_reasons or []):
                code = r.get('code','unknown')
                reasons[code] = reasons.get(code,0) + 1
        if reasons:
            story.append(Paragraph('Auto-Rejection Reasons', head_style))
            story.append(styled_table(['Rule','Count'],
                sorted(reasons.items(), key=lambda x: -x[1]), ['70%','30%']))
            story.append(Spacer(1,0.3*cm))

        # Repeat claimants
        repeat = list(claims_qs.values('claimant_phone').annotate(c=Count('id'))
                      .filter(c__gte=2).order_by('-c')[:20])
        if repeat:
            story.append(Paragraph('Repeat Claimants (Same Phone)', head_style))
            story.append(styled_table(['Phone Number','Claims Filed','Risk'],
                [[r['claimant_phone'], str(r['c']),
                  'High' if r['c']>=4 else 'Medium' if r['c']==3 else 'Low']
                 for r in repeat], ['50%','25%','25%']))
            story.append(Spacer(1,0.3*cm))

        # Invoices exceeding quote
        from claims.models import GarageInvoice
        exceeded = GarageInvoice.objects.filter(
            status__in=['submitted','paid'],
            total_amount__isnull=False,
            quotation__total_quoted__isnull=False,
        ).filter(total_amount__gt=F('quotation__total_quoted')).select_related('claim','quotation')[:20]
        if exceeded:
            story.append(Paragraph('Invoices Exceeding Approved Quotation', head_style))
            story.append(styled_table(
                ['Claim','Garage','Quoted (K)','Invoiced (K)','Status'],
                [[inv.claim.claim_number, inv.garage_name,
                  f'{inv.quotation.total_quoted:,.2f}',
                  f'{inv.total_amount:,.2f}',
                  inv.get_status_display()] for inv in exceeded],
                ['20%','30%','17%','17%','16%']))

    elif report_type == 'garage':
        story.append(Paragraph('Garage Performance Report', title_style))
        story.append(Paragraph(
            f'Period: {date_from.strftime("%B %d, %Y")} — {date_to.strftime("%B %d, %Y")}  |  '
            f'Generated by: {request.user.get_full_name() or request.user.username}', sub_style))
        story.append(HRFlowable(color=PRIMARY, thickness=1.5, spaceAfter=10))

        from claims.models import QuotationRequest
        stats = list(QuotationRequest.objects.filter(
            sent_at__date__gte=date_from, sent_at__date__lte=date_to)
            .exclude(garage_name='').values('garage_name')
            .annotate(reqs=Count('id'),
                      resp=Count('id', filter=Q(status__in=['responded','approved'])),
                      appr=Count('id', filter=Q(status='approved')),
                      avg=Avg('total_quoted'))
            .order_by('-reqs')[:30])
        if stats:
            story.append(Paragraph('Quotation Activity by Garage', head_style))
            story.append(styled_table(
                ['Garage','Requests','Responded','Approved','Avg Quote (K)'],
                [[s['garage_name'], str(s['reqs']), str(s['resp']), str(s['appr']),
                  f"{s['avg']:,.2f}" if s['avg'] else '—'] for s in stats],
                ['36%','16%','16%','16%','16%']))
        else:
            story.append(Paragraph('No garage quotation data in this period.', normal))

    elif report_type == 'financial':
        story.append(Paragraph('Financial Summary Report', title_style))
        story.append(Paragraph(
            f'Period: {date_from.strftime("%B %d, %Y")} — {date_to.strftime("%B %d, %Y")}  |  '
            f'Generated by: {request.user.get_full_name() or request.user.username}', sub_style))
        story.append(HRFlowable(color=GREEN, thickness=1.5, spaceAfter=10))

        from claims.models import QuotationRequest, GarageInvoice
        total_q   = QuotationRequest.objects.filter(
            sent_at__date__gte=date_from, sent_at__date__lte=date_to,
            status='approved').aggregate(t=Sum('total_quoted'))['t'] or 0
        total_inv = GarageInvoice.objects.filter(
            requested_at__date__gte=date_from, requested_at__date__lte=date_to,
            status='paid').aggregate(t=Sum('total_amount'))['t'] or 0
        variance  = float(total_inv) - float(total_q)

        story.append(Paragraph('Summary', head_style))
        story.append(styled_table(['Item','Amount (ZMW)'],
            [['Total Approved Quotations',        f'K {float(total_q):,.2f}'],
             ['Total Paid Invoices',              f'K {float(total_inv):,.2f}'],
             ['Variance (Invoice vs Quote)',       f'{"+" if variance>0 else ""}K {variance:,.2f}'],
             [f'Total Claimant Excess ({SystemConfiguration.get_excess_rate()}%)',
              f'K {float(total_inv) * float(SystemConfiguration.get_excess_rate()) / 100:,.2f}'],
             ['Total Insurer Liability',
              f'K {float(total_inv) * (1 - float(SystemConfiguration.get_excess_rate()) / 100):,.2f}']],
            ['60%','40%']))
        story.append(Spacer(1,0.4*cm))

        paid = list(GarageInvoice.objects.filter(
            requested_at__date__gte=date_from,
            requested_at__date__lte=date_to, status='paid')
            .values('payment_method')
            .annotate(count=Count('id'), total=Sum('total_amount'))
            .order_by('-total'))
        if paid:
            story.append(Paragraph('Payments by Method', head_style))
            story.append(styled_table(['Method','Count','Total (K)'],
                [[p['payment_method'] or 'Other', str(p['count']),
                  f"{float(p['total']):,.2f}"] for p in paid],
                ['50%','20%','30%']))

    elif report_type == 'summary':
        story.append(Paragraph('Claim Summary Report', title_style))
        story.append(Paragraph(
            f'Period: {date_from.strftime("%B %d, %Y")} — {date_to.strftime("%B %d, %Y")}  |  '
            f'Generated by: {request.user.get_full_name() or request.user.username}', sub_style))
        story.append(HRFlowable(color=PRIMARY, thickness=1.5, spaceAfter=10))

        recent = claims_qs.select_related('opened_by').order_by('-created_at')[:100]
        if recent:
            story.append(styled_table(
                ['Claim No.','Claimant','Vehicle','Incident','Province','Status'],
                [[c.claim_number,
                  f'{c.first_name} {c.last_name}',
                  f'{c.car_make} {c.car_model}',
                  c.incident_date.strftime('%b %d, %Y') if c.incident_date else '—',
                  c.province or '—',
                  c.status.replace('_',' ').title()]
                 for c in recent],
                ['18%','18%','16%','14%','16%','18%']))
        else:
            story.append(Paragraph('No claims in this period.', normal))

    else:
        story.append(Paragraph('Unknown report type.', normal))

    # Footer
    story.append(Spacer(1, 0.5*cm))
    story.append(HRFlowable(color=colors.HexColor('#e2e8f0'), thickness=0.5))
    story.append(Paragraph(
        f'FraudGuard Insurance — Claims & Assessments Division  |  '
        f'Confidential  |  Generated {today.strftime("%B %d, %Y")}',
        ParagraphStyle('footer', fontSize=7, textColor=GRAY, alignment=TA_CENTER, spaceBefore=6)))

    doc.build(story)
    buffer.seek(0)
    filename = f'fraudguard_{report_type}_report_{date_from}_{date_to}.pdf'
    response = HttpResponse(buffer, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
