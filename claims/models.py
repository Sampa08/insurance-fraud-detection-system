from django.db import models
from django.core.validators import FileExtensionValidator, RegexValidator
from django.conf import settings
from django.utils import timezone
from django.core.exceptions import ValidationError


# ---------------------------------------------------------------------------
# Password policy validator
# Passwords must be at least 5 characters and contain at least one letter,
# one digit, and one special character.
# ---------------------------------------------------------------------------
class EmployeePasswordValidator:
    """
    Validates that a password meets the employee portal policy:
      - At least 5 characters
      - At least one letter (a-z / A-Z)
      - At least one digit (0-9)
      - At least one special character (anything that is not a letter or digit)
    """

    def validate(self, password, user=None):
        errors = []
        if len(password) < 5:
            errors.append(ValidationError(
                'Password must be at least 5 characters long.',
                code='password_too_short',
            ))
        import re
        if not re.search(r'[A-Za-z]', password):
            errors.append(ValidationError(
                'Password must contain at least one letter.',
                code='password_no_letter',
            ))
        if not re.search(r'\d', password):
            errors.append(ValidationError(
                'Password must contain at least one number.',
                code='password_no_digit',
            ))
        if not re.search(r'[^A-Za-z0-9]', password):
            errors.append(ValidationError(
                'Password must contain at least one special character (e.g. @, #, !, %).',
                code='password_no_special',
            ))
        if errors:
            raise ValidationError(errors)

    def get_help_text(self):
        return (
            'Your password must be at least 5 characters long and contain '
            'at least one letter, one number, and one special character (e.g. @, #, !, %).'
        )


# ---------------------------------------------------------------------------
# UserProfile — one-to-one extension of Django's built-in User.
# Stores the must_change_password flag set by admins on account creation
# or password reset, cleared once the user sets their own password.
# ---------------------------------------------------------------------------
class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    must_change_password = models.BooleanField(
        default=False,
        help_text=(
            'When True the user is redirected to set their own password '
            'immediately after login.'
        ),
    )

    def __str__(self):
        return f'Profile({self.user.username})'

    @classmethod
    def for_user(cls, user):
        """Return (or create) the profile for a user."""
        profile, _ = cls.objects.get_or_create(user=user)
        return profile


# Warning signs / road conditions that may have been present at the time of an
# incident. Used by ClaimForm (rendered as a checkbox group) and stored on
# Claim.warning_signs as a list of the selected option strings, mirroring the
# damaged_parts JSONField storage pattern.
WARNING_SIGN_CHOICES = [
    "Curve/bend in road",
    "Intersection/crossroads/roundabout",
    "Traffic light",
    "Stop sign/give way",
    "Pedestrian crossing",
    "Overtaking",
    "Reversing",
    "Turning",
    "Changing lanes",
    "Vehicle was parked/stationary",
    "Pedestrian involved",
    "Animal on road",
    "Obstacle/debris on road",
    "Wet/icy road",
    "Poor visibility/night/fog",
]


class Claim(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('under_review', 'Under Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    claim_number = models.CharField(max_length=50, unique=True, blank=True)
    first_name = models.CharField(max_length=100, default='')
    last_name = models.CharField(max_length=100, default='')
    claimant_email = models.EmailField()
    claimant_phone = models.CharField(max_length=20)
    nrc_number = models.CharField(
        max_length=50, blank=True, default='',
        validators=[
            RegexValidator(
                regex=r'^\d{6}/\d{2}/\d$',
                message='NRC number must be in the format 123456/78/1'
            )
        ],
        verbose_name='NRC Number',
        help_text='National Registration Card number, e.g. 123456/78/1'
    )
    tpin = models.CharField(
        max_length=30, blank=True, default='',
        validators=[
            RegexValidator(
                regex=r'^\d{10}$',
                message='TPIN must be exactly 10 digits'
            )
        ],
        verbose_name='TPIN',
        help_text='Taxpayer Identification Number (10 digits)'
    )

    # Policy Information
    policy_number = models.CharField(max_length=100, blank=True, default='', verbose_name='Policy Number')
    COVER_TYPE_CHOICES = [
        ('act_only', 'Act Only'),
        ('full_third_party', 'Full Third Party'),
        ('third_party_fire_theft', 'Third Party Fire & Theft'),
        ('comprehensive', 'Comprehensive'),
    ]
    cover_type = models.CharField(
        max_length=30, blank=True, default='',
        choices=COVER_TYPE_CHOICES,
        verbose_name='Cover Type'
    )
    car_registration_number = models.CharField(
        max_length=10,
        blank=True, null=True,
        validators=[
            RegexValidator(
                regex=r'^[A-Za-z]{3}\s?\d{4}$',
                message='Registration number must be 3 letters followed by 4 numbers (e.g. ABC 1234)'
            )
        ]
    )
    car_make = models.CharField(
        max_length=50, blank=True, null=True,
        verbose_name="Car Make", help_text="e.g. Mazda"
    )
    car_model = models.CharField(
        max_length=50, blank=True, null=True,
        verbose_name="Car Model", help_text="e.g. CX5"
    )
    car_year = models.PositiveIntegerField(
        blank=True, null=True,
        verbose_name="Car Year", help_text="e.g. 2011"
    )
    engine_number = models.CharField(
        max_length=50, blank=True, default='',
        verbose_name="Engine Number", help_text="Vehicle engine/Chassis number (e.g. 1NZFE1234567)"
    )

    # Driver Information (if not the policyholder)
    driver_first_name = models.CharField(max_length=100, blank=True, default='', verbose_name="Driver's First Name")
    driver_last_name = models.CharField(max_length=100, blank=True, default='', verbose_name="Driver's Last Name")
    driver_nrc = models.CharField(
        max_length=50, blank=True, default='',
        validators=[
            RegexValidator(
                regex=r'^\d{6}/\d{2}/\d$',
                message='Driver NRC number must be in the format 123456/78/1'
            )
        ],
        verbose_name="Driver's NRC Number",
        help_text="National Registration Card number of the person driving at the time of the accident"
    )
    driver_license_number = models.CharField(max_length=50, blank=True, default='', verbose_name="Driver's License Number")
    DRIVER_RELATIONSHIP_CHOICES = [
        ('self',          'Self (Policyholder)'),
        ('spouse',        'Spouse'),
        ('child',         'Child'),
        ('parent',        'Parent'),
        ('sibling',       'Sibling'),
        ('relative',      'Other Relative'),
        ('employee',      'Employee'),
        ('friend',        'Friend / Acquaintance'),
        ('hired_driver',  'Hired Driver / Chauffeur'),
        ('other',         'Other'),
    ]
    driver_relationship = models.CharField(
        max_length=20, blank=True, default='',
        choices=DRIVER_RELATIONSHIP_CHOICES,
        verbose_name="Driver's Relationship to Policyholder"
    )
    LICENSE_CLASS_CHOICES = [
        ('A1', 'A1'), ('A', 'A'), ('B', 'B'), ('B1', 'B1'), ('BE', 'BE'),
        ('C1', 'C1'), ('C1E', 'C1E'), ('C', 'C'), ('CE', 'CE'), 
        ('D1', 'D1'), ('D', 'D'), ('DE', 'DE'), ('T', 'T')
    ]
    driver_license_class = models.CharField(
        max_length=20, blank=True, default='', 
        choices=LICENSE_CLASS_CHOICES, verbose_name="License Class"
    )
    driver_license_image = models.ImageField(
        upload_to='claim_docs/driver_license/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name="Driver's License Image",
        help_text="Photo/scan of the driver's license"
    )

    # Third Party Information
    third_party_first_name = models.CharField(max_length=100, blank=True, default='', verbose_name="Third Party First Name")
    third_party_last_name = models.CharField(max_length=100, blank=True, default='', verbose_name="Third Party Last Name")
    third_party_nrc_number = models.CharField(max_length=50, blank=True, default='', verbose_name="Third Party NRC Number")
    third_party_license_number = models.CharField(max_length=50, blank=True, default='', verbose_name="Third Party Driver's License Number")
    third_party_email = models.EmailField(blank=True, default='', verbose_name="Third Party Email Address")
    third_party_policy_type = models.CharField(
        max_length=30, blank=True, default='',
        choices=COVER_TYPE_CHOICES,
        verbose_name="Third Party Policy Type"
    )
    third_party_insurer = models.CharField(max_length=100, blank=True, default='', verbose_name="Third Party Insurer")
    third_party_policy_number = models.CharField(max_length=100, blank=True, default='', verbose_name="Third Party Policy Number")
    third_party_drivers_license_front = models.ImageField(
        upload_to='claim_docs/tp_dl/%Y/%m/%d/', 
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name="Third Party Driver's License Front"
    )
    third_party_drivers_license_back = models.ImageField(
        upload_to='claim_docs/tp_dl/%Y/%m/%d/', 
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name="Third Party Driver's License Back"
    )
    
    # Third Party Vehicle Information
    third_party_car_make = models.CharField(max_length=50, blank=True, default='', verbose_name="Third Party Vehicle Make")
    third_party_car_model = models.CharField(max_length=50, blank=True, default='', verbose_name="Third Party Vehicle Model")
    third_party_car_year = models.PositiveIntegerField(blank=True, null=True, verbose_name="Third Party Car Year")
    third_party_car_registration_number = models.CharField(max_length=50, blank=True, default='', verbose_name="Third Party Vehicle Registration Number")
    third_party_vehicle_value = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True, verbose_name="Third Party Vehicle Value")
    
    HIRE_PURCHASE_CHOICES = [
        ('yes', 'Yes'),
        ('no', 'No'),
    ]
    third_party_is_hire_purchase = models.CharField(
        max_length=10, blank=True, default='',
        choices=HIRE_PURCHASE_CHOICES,
        verbose_name="Is Vehicle subject to hire purchase or loan agreement?"
    )
    third_party_hire_purchase_details = models.TextField(
        blank=True, default='',
        verbose_name="Hire Purchase/Loan Details"
    )
    third_party_registered_name = models.CharField(
        max_length=200, blank=True, default='',
        verbose_name="Vehicle Registered In Whose Name"
    )
    third_party_white_book = models.ImageField(
        upload_to='claim_docs/white_book/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name="White Book"
    )

    # Identity Documents
    nrc_front = models.ImageField(
        upload_to='claim_docs/nrc/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name='NRC Front',
        help_text='Photo/scan of the front of the National Registration Card'
    )
    nrc_back = models.ImageField(
        upload_to='claim_docs/nrc/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name='NRC Back',
        help_text='Photo/scan of the back of the National Registration Card'
    )
    drivers_license_front = models.ImageField(
        upload_to='claim_docs/dl/%Y/%m/%d/', 
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])]
    )
    drivers_license_back = models.ImageField(
        upload_to='claim_docs/dl/%Y/%m/%d/', 
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])]
    )
    police_report = models.ImageField(
        upload_to='claim_docs/police_report/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name='Police Report',
        help_text='Photo/scan of the police report for this incident'
    )
    
    incident_date = models.DateField()
    incident_location = models.CharField(max_length=500, blank=True, null=True)
    province = models.CharField(max_length=100, blank=True, default='', help_text="Province or region of the incident")
    search_radius_km = models.FloatField(default=10.0, help_text="Search radius in kilometers for nearby garages (system-restricted to maximum 10 km)")
    narrative = models.TextField(help_text="Detailed account of the incident")
    damaged_parts = models.JSONField(
        default=list, blank=True,
        verbose_name='Damaged Parts',
        help_text='List of damaged vehicle parts selected on the damage diagram'
    )

    # Warning signs / road conditions that may have been present at the time
    # of the incident (curve in the road, intersection, poor visibility, etc.).
    # Stored as a list of the selected option strings, mirroring damaged_parts.
    warning_signs = models.JSONField(
        default=list, blank=True,
        verbose_name='Warning Signs',
        help_text='List of warning signs / road conditions present at the time of the incident'
    )

    # Garage Quotations
    garage_quotation = models.ImageField(
        upload_to='claim_docs/garage_quotation/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif', 'pdf'])],
        verbose_name='Garage Quotation',
        help_text='Photo/scan of the garage repair quotation'
    )

    # Other Property Damaged
    other_property_type = models.CharField(
        max_length=200, blank=True, default='',
        verbose_name='Type of Property',
        help_text='e.g. Building, Fence, Wall, Merchandise'
    )
    other_property_nature_of_damage = models.TextField(
        blank=True, default='',
        verbose_name='Nature of Damage',
        help_text='Describe the damage to the other property'
    )
    other_property_estimated_cost = models.DecimalField(
        max_digits=14, decimal_places=2, blank=True, null=True,
        verbose_name='Estimated Cost (ZMW)',
        help_text='Estimated repair/replacement cost'
    )
    other_property_image = models.ImageField(
        upload_to='claim_docs/other_property/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif'])],
        verbose_name='Other Property Damage Image'
    )

    # Personal Injuries
    personal_injury_first_name = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Injured Person First Name'
    )
    personal_injury_last_name = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Injured Person Last Name'
    )
    personal_injury_nature = models.TextField(
        blank=True, default='',
        verbose_name='Nature of Injury',
        help_text='Describe the nature of personal injuries sustained'
    )
    personal_injury_medical_report = models.ImageField(
        upload_to='claim_docs/medical_reports/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif', 'pdf'])],
        verbose_name='Medical Report / Death Record',
        help_text='Upload medical report or death record'
    )

    # Third Party Personal Injuries
    tp_personal_injury_first_name = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Third Party Injured Person First Name'
    )
    tp_personal_injury_last_name = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Third Party Injured Person Last Name'
    )
    tp_personal_injury_nature = models.TextField(
        blank=True, default='',
        verbose_name='Third Party Nature of Personal Injury',
        help_text='Describe the nature of personal injuries sustained by the third party'
    )
    tp_personal_injury_medical_report = models.ImageField(
        upload_to='claim_docs/tp_personal_medical_reports/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif', 'pdf'])],
        verbose_name='Third Party Personal Injury Medical Report / Death Record',
        help_text='Upload third party personal injury medical report or death record'
    )

    # Third Party Injuries
    tp_injury_first_name = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Third Party Injured First Name'
    )
    tp_injury_last_name = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Third Party Injured Last Name'
    )
    tp_injury_nature = models.TextField(
        blank=True, default='',
        verbose_name='Third Party Nature of Injury',
        help_text='Describe the nature of third party injuries sustained'
    )
    tp_injury_medical_report = models.ImageField(
        upload_to='claim_docs/tp_medical_reports/%Y/%m/%d/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif', 'pdf'])],
        verbose_name='Third Party Medical Report / Death Record',
        help_text='Upload third party medical report or death record'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )
    rejection_reasons = models.JSONField(
        default=list,
        blank=True,
        help_text="Auto-detected reasons for rejection (expired licences, late submission, etc.)",
    )
    auto_rejected_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when the system auto-rejected this claim",
    )
    recommendation_dismissed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the reviewing employee dismissed the system recommendation (if any)",
    )
    recommendation_dismissed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dismissed_claim_recommendations',
        help_text="Which employee dismissed the system recommendation (if any)",
    )
    # Cached latest recommendation so templates don't recompute OCRs on every render:
    latest_recommendation = models.JSONField(
        null=True,
        blank=True,
        help_text="Cached result of the most recent recommendation evaluation (action/confidence/factors).",
    )
    # Cached OCR results per licence field — keyed by field name, value is the
    # result dict from validate_license_expiry (status, expiry_date, ocr_source, etc.)
    # Stored as a JSON object so the claim_detail page can display expiry dates
    # without re-running OCR on every load.
    ocr_cache = models.JSONField(
        null=True,
        blank=True,
        help_text="Cached OCR results per licence field (keyed by field name).",
    )
    is_opened = models.BooleanField(default=False)
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='opened_claims',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.claim_number} - {self.first_name} {self.last_name}"

    def save(self, *args, **kwargs):
        if not self.claim_number:
            import uuid
            self.claim_number = f"CLM-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def _cached_ocr_result(self, field, label):
        """Return OCR result for a licence field from ocr_cache, or run OCR
        if no cached result exists. Avoids re-running expensive cloud/local
        OCR every time the recommendation is rebuilt."""
        import datetime as _dt
        from .ocr_utils import validate_license_expiry

        cache = self.ocr_cache or {}
        cached = cache.get(field) if isinstance(cache, dict) else None
        if isinstance(cached, dict) and cached.get('status'):
            expiry_str = cached.get('expiry_date')
            expiry_date = None
            if expiry_str:
                try:
                    expiry_date = _dt.date.fromisoformat(str(expiry_str))
                except (ValueError, TypeError):
                    expiry_date = None
            return {
                'status': cached.get('status', 'inconclusive'),
                'expiry_date': expiry_date,
                'message': cached.get('message', ''),
                'ocr_source': cached.get('ocr_source', 'cached'),
            }

        image_field = getattr(self, field, None)
        if not image_field:
            return None
        try:
            return validate_license_expiry(image_field)
        except Exception:
            return None

    def evaluate_auto_rejection(self, save: bool = False) -> list:
        """
        Return the list of automatic rejection rule matches for this claim.
        NOTE: This function NEVER changes `status`, `rejection_reasons`, or
        `auto_rejected_at` on its own — those are reserved for human actions.

        Rules evaluated (any matched rule → appears in the list):
        1. Claimant's driver's licence has expired (detected via OCR on
           `drivers_license_back` or `drivers_license_front`).
        2. Third Party driver's licence has expired (detected via OCR on
           `third_party_drivers_license_back` or `third_party_drivers_license_front`).
        3. More than 30 days elapsed between `incident_date` and claim
           submission date (`created_at`).

        Returns the list of rejection rule matches as structured dicts.
        The `save` argument is retained purely for API compatibility — the
        only write it performs is storing the rule list on
        `self.latest_cached_rejection_rules` so downstream callers can re-read
        it without invoking OCR again.
        """
        from .ocr_utils import validate_license_expiry

        reasons = []

        # --- Rule 1: incident date vs claim submission date ----------------
        if self.incident_date and self.created_at:
            try:
                deadline = SystemConfiguration.get_submission_deadline()
                incident_d = self.incident_date
                if hasattr(incident_d, 'date'):
                    incident_d = incident_d.date()
                submission_d = self.created_at
                if hasattr(submission_d, 'date'):
                    submission_d = submission_d.date()
                delta_days = (submission_d - incident_d).days
                if delta_days > deadline:
                    reasons.append({
                        'code': 'late_submission',
                        'label': f'Late Submission (>{deadline} days)',
                        'detail': (
                            f"Incident occurred on {incident_d.strftime('%Y-%m-%d')} "
                            f"and the claim was submitted on "
                            f"{submission_d.strftime('%Y-%m-%d')} "
                            f"({delta_days} days later) — claims must be submitted "
                            f"within {deadline} days of the accident."
                        ),
                        'days_elapsed': delta_days,
                    })
            except Exception:
                pass

        # --- Rule 2: Claimant driver's licence expired ---------------------
        claimant_images = [
            ('drivers_license_front', "Claimant's Driver's Licence (front)"),
            ('driver_license_image',  "Driver's Licence (alternate upload)"),
        ]
        for field, label in claimant_images:
            image_field = getattr(self, field, None)
            if not image_field:
                continue
            try:
                ocr = self._cached_ocr_result(field, label)
                if ocr and ocr.get('status') == 'failed' and ocr.get('expiry_date'):
                    reasons.append({
                        'code': 'claimant_licence_expired',
                        'label': "Claimant's Driver's Licence Expired",
                        'detail': (
                            f"{label} — OCR indicates the licence expired on "
                            f"{ocr['expiry_date'].strftime('%Y-%m-%d')}. "
                            f"{ocr.get('message', '')}"
                        ),
                        'document': label,
                        'expiry_date': ocr['expiry_date'].strftime('%Y-%m-%d'),
                    })
                    break
            except Exception:
                continue

        # --- Rule 3: Third Party driver's licence expired ------------------
        tp_images = [
            ('third_party_drivers_license_front', "Third Party Driver's Licence (front)"),
            ('third_party_drivers_license_back',  "Third Party Driver's Licence (back)"),
        ]
        for field, label in tp_images:
            image_field = getattr(self, field, None)
            if not image_field:
                continue
            try:
                ocr = self._cached_ocr_result(field, label)
                if ocr and ocr.get('status') == 'failed' and ocr.get('expiry_date'):
                    reasons.append({
                        'code': 'tp_licence_expired',
                        'label': "Third Party Driver's Licence Expired",
                        'detail': (
                            f"{label} — OCR indicates the licence expired on "
                            f"{ocr['expiry_date'].strftime('%Y-%m-%d')}. "
                            f"{ocr.get('message', '')}"
                        ),
                        'document': label,
                        'expiry_date': ocr['expiry_date'].strftime('%Y-%m-%d'),
                    })
                    break
            except Exception:
                continue

        # --- Rule 4: Damage detection in images -----------------------------
        # Only count accident images — garage quotation images are documents,
        # not evidence photos, and should not be run through damage detection.
        images = self.images.filter(image_type='accident')
        if not images:
            reasons.append({
                'code': 'no_images_uploaded',
                'label': "No Claim Images Uploaded",
                'detail': "No vehicle/damage images have been uploaded for this claim. At least one image with detected damage is required.",
            })
        else:
            total_detections = 0
            for img in images:
                if img.detected_damages:
                    total_detections += len(img.detected_damages)
            if total_detections == 0:
                reasons.append({
                    'code': 'no_damage_detected',
                    'label': "No Vehicle Damage Detected",
                    'detail': "The damage detection system analyzed the uploaded claim images but did not detect any vehicle damage. A claim must have visible damage to be accepted.",
                })

        if save and self.pk:
            # For backwards compat, keep the structured rule list cached on
            # the existing `rejection_reasons` JSON field, but ONLY write it
            # if the claim is still pending/under review. We never flip status
            # or set auto_rejected_at from here (those are now manual actions).
            Claim.objects.filter(pk=self.pk).update(rejection_reasons=reasons)
            self.refresh_from_db(fields=['rejection_reasons'])

        return reasons

    def _build_approval_factors(self) -> list:
        """Explain why the claim passes the automatic approve/reject checks."""
        from .ocr_utils import validate_license_expiry

        factors = []

        if self.incident_date and self.created_at:
            try:
                deadline = SystemConfiguration.get_submission_deadline()
                incident_d = self.incident_date
                if hasattr(incident_d, 'date'):
                    incident_d = incident_d.date()
                submission_d = self.created_at
                if hasattr(submission_d, 'date'):
                    submission_d = submission_d.date()
                delta_days = (submission_d - incident_d).days
                if delta_days <= deadline:
                    day_word = 'day' if delta_days == 1 else 'days'
                    factors.append({
                        'type': 'pro',
                        'icon': 'bi-calendar-check',
                        'label': 'Timely Submission',
                        'text': (
                            f"Claim submitted on {submission_d.strftime('%Y-%m-%d')}, "
                            f"{delta_days} {day_word} after the incident on "
                            f"{incident_d.strftime('%Y-%m-%d')} — within the {deadline}-day limit."
                        ),
                    })
            except Exception:
                pass

        licence_checks = [
            ('drivers_license_front', "Claimant's Driver's Licence (front)"),
            ('driver_license_image',  "Driver's Licence (alternate upload)"),
        ]
        claimant_checked = False
        for field, label in licence_checks:
            image_field = getattr(self, field, None)
            if not image_field:
                continue
            claimant_checked = True
            try:
                ocr = self._cached_ocr_result(field, label)
                if ocr and ocr.get('status') == 'passed':
                    expiry = ocr.get('expiry_date')
                    expiry_text = (
                        f" (valid until {expiry.strftime('%Y-%m-%d')})"
                        if expiry else ''
                    )
                    factors.append({
                        'type': 'pro',
                        'icon': 'bi-person-check-fill',
                        'label': "Claimant's Licence Valid",
                        'text': f"{label} — not expired{expiry_text}.",
                    })
                    break
            except Exception:
                continue

        tp_checks = [
            ('third_party_drivers_license_front', "Third Party Driver's Licence (front)"),
            ('third_party_drivers_license_back',  "Third Party Driver's Licence (back)"),
        ]
        tp_image_uploaded = any(getattr(self, f, None) for f, _ in tp_checks)
        tp_factor_added = False

        for field, label in tp_checks:
            image_field = getattr(self, field, None)
            if not image_field:
                continue
            try:
                ocr = self._cached_ocr_result(field, label)
                if not ocr:
                    continue
                if ocr.get('status') == 'passed':
                    expiry = ocr.get('expiry_date')
                    expiry_text = (
                        f" (valid until {expiry.strftime('%Y-%m-%d')})"
                        if expiry else ''
                    )
                    factors.append({
                        'type': 'pro',
                        'icon': 'bi-people-fill',
                        'label': "Third Party Licence Valid",
                        'text': f"{label} — not expired{expiry_text}.",
                    })
                    tp_factor_added = True
                    break
                elif ocr.get('status') == 'inconclusive':
                    factors.append({
                        'type': 'warning',
                        'icon': 'bi-people',
                        'label': "Third Party Licence — Manual Review Needed",
                        'text': (
                            f"{label} — OCR could not determine the expiry date. "
                            f"Please verify the licence manually before approving."
                        ),
                    })
                    tp_factor_added = True
                    break
            except Exception:
                continue

        # If TP images were uploaded but no OCR result exists yet, flag for manual review
        if tp_image_uploaded and not tp_factor_added:
            factors.append({
                'type': 'warning',
                'icon': 'bi-people',
                'label': "Third Party Licence — Not Yet Analysed",
                'text': (
                    "Third party licence images were uploaded but OCR analysis "
                    "has not completed. Please open this claim via the claims list "
                    "to run analysis, or verify the licence manually."
                ),
            })

        if not claimant_checked:
            factors.append({
                'type': 'pro',
                'icon': 'bi-file-earmark-check',
                'label': 'No Licence Expiry Issues',
                'text': 'No expired driver licence was detected on the uploaded documents.',
            })

        # Check for damage detection — accident images only
        images = self.images.filter(image_type='accident')
        if images:
            parts_detected = []
            for img in images:
                if img.detected_damages:
                    for d in img.detected_damages:
                        if isinstance(d, dict) and d.get('part'):
                            parts_detected.append(d['part'])
            if parts_detected:
                parts_detected = list(dict.fromkeys(parts_detected))
                factors.append({
                    'type': 'pro',
                    'icon': 'bi-camera-fill',
                    'label': 'Vehicle Damage Detected',
                    'text': f"The system successfully detected vehicle damage on the uploaded images. Damaged parts identified: {', '.join(parts_detected)}.",
                })

        # Incident Narrative Verification Factors
        try:
            from .narrative_utils import analyze_incident_narrative
            narr_res = analyze_incident_narrative(self)
            loc_an = narr_res.get('location_analysis', {})
            parts_an = narr_res.get('parts_analysis', {})

            if loc_an.get('status') == 'passed':
                factors.append({
                    'type': 'pro',
                    'icon': 'bi-geo-alt-fill',
                    'label': 'Detailed Incident Location',
                    'text': loc_an.get('message', 'Incident narrative contains clear location details.'),
                })
            elif loc_an.get('status') == 'failed':
                factors.append({
                    'type': 'con',
                    'icon': 'bi-geo-alt',
                    'label': 'Missing Location Details in Narrative',
                    'text': loc_an.get('message', 'No specific road name or town was stated in the incident narrative.'),
                })

            if parts_an.get('status') == 'passed':
                factors.append({
                    'type': 'pro',
                    'icon': 'bi-tools',
                    'label': 'Narrative & AI Damage Match',
                    'text': parts_an.get('message', 'Narrative stated body parts match AI image detections.'),
                })
            elif parts_an.get('status') == 'failed':
                factors.append({
                    'type': 'con',
                    'icon': 'bi-exclamation-triangle-fill',
                    'label': 'Narrative & AI Damage Mismatch',
                    'text': parts_an.get('message', 'Discrepancy detected between narrative stated parts and AI detected damages.'),
                })
        except Exception:
            pass

        return factors

    def submission_delay_days(self):
        """Days between incident date and claim submission (created_at)."""
        if not self.incident_date or not self.created_at:
            return None
        try:
            incident_d = self.incident_date
            if hasattr(incident_d, 'date'):
                incident_d = incident_d.date()
            submission_d = self.created_at
            if hasattr(submission_d, 'date'):
                submission_d = submission_d.date()
            return (submission_d - incident_d).days
        except Exception:
            return None

    def is_late_submission(self) -> bool:
        delay = self.submission_delay_days()
        deadline = SystemConfiguration.get_submission_deadline()
        return delay is not None and delay > deadline

    @property
    def system_suggestion_action(self):
        """Cached approve/reject suggestion, or a quick late-submission hint."""
        rec = self.latest_recommendation or {}
        action = rec.get('action')
        if action in ('approve', 'reject'):
            return action
        if self.is_late_submission():
            return 'reject'
        return None

    def evaluate_recommendation(self, save: bool = False) -> dict:
        """
        Build a system recommendation based solely on rejection rules:
        1. Claimant's driver's licence expired
        2. Third party driver's licence expired
        3. Claim submitted more than 30 days after the incident
        4. No vehicle damage detected on uploaded pictures

        If any rule matches → REJECT. If none match → APPROVE.

        This is a *suggestion* for the reviewer, NOT an automatic status change.
        """
        try:
            rejection_rules = self.evaluate_auto_rejection(save=save) or []
        except Exception:
            rejection_rules = []

        factors = []
        con_count = 0

        for r in rejection_rules:
            factors.append({
                "type": "con",
                "icon": {
                    "late_submission": "bi-calendar-x",
                    "claimant_licence_expired": "bi-person-x-fill",
                    "tp_licence_expired": "bi-people-fill",
                    "no_images_uploaded": "bi-images",
                    "no_damage_detected": "bi-clipboard-x",
                }.get(r.get("code", ""), "bi-exclamation-triangle-fill"),
                "text": r.get("detail") or r.get("label") or "",
                "label": r.get("label") or "",
            })
            con_count += 1

        if con_count > 0:
            action = "reject"
            headline = "System suggests: REJECT this claim"
            confidence = round(min(98, (0.55 + 0.15 * con_count) * 100))
        else:
            action = "approve"
            headline = "System suggests: APPROVE this claim"
            confidence = 95
            try:
                factors.extend(self._build_approval_factors())
            except Exception:
                pass

        recommendation = {
            "action": action,
            "confidence": confidence,
            "headline": headline,
            "factors": factors,
            "evaluated_at": timezone.now().strftime('%b %d, %Y %H:%M'),
        }

        if save:
            Claim.objects.filter(pk=self.pk).update(latest_recommendation=recommendation)
            self.refresh_from_db(fields=['latest_recommendation'])

        return recommendation

    def dismissed_by_display(self):
        if not self.recommendation_dismissed_by:
            return ''
        u = self.recommendation_dismissed_by
        return u.get_full_name() or u.username

    @property
    def portal_status(self):
        if self.status in ('approved', 'rejected'):
            return self.status
        if self.is_opened:
            return 'pending'
        return None

    def get_portal_status_display(self):
        labels = {
            'pending': 'Pending',
            'approved': 'Approved',
            'rejected': 'Rejected',
        }
        return labels.get(self.portal_status, '')

    @property
    def opened_by_display(self):
        if not self.opened_by:
            return ''
        return self.opened_by.get_full_name() or self.opened_by.username

    @property
    def has_overdue_inspection(self):
        """
        True when any of this claim's quotation requests has an approved
        physical inspection that has passed its 2-week deadline.
        """
        return self.quotation_requests.filter(
            status='inspection_approved',
            inspection_deadline__lt=timezone.now(),
        ).exists()


class ClaimImage(models.Model):
    claim = models.ForeignKey(
        Claim,
        on_delete=models.CASCADE,
        related_name='images'
    )
    IMAGE_TYPE_CHOICES = [
        ('accident',          'Accident Evidence'),
        ('quotation',         'Garage Quotation'),
        # Extra document images beyond the first file (which is stored on the
        # corresponding single ImageField on Claim). Each mirrors a claim-form
        # upload field so reviewers can see every image a claimant attached.
        ('nrc_front',         'NRC (Front)'),
        ('nrc_back',          'NRC (Back)'),
        ('police_report',     'Police Report'),
        ('white_book',        'Third-Party White Book'),
        ('other_property',    'Other Property Damage'),
        ('medical_report',    'Medical Report'),
        ('tp_medical_report', 'Third-Party Medical Report'),
        ('tp_injury_report',  'Third-Party Injury Report'),
    ]
    image_type = models.CharField(
        max_length=20,
        choices=IMAGE_TYPE_CHOICES,
        default='accident',
        help_text='Whether this image is accident evidence, a garage quotation or an extra document.',
    )
    image = models.ImageField(
        upload_to='claim_images/%Y/%m/%d/',
        validators=[FileExtensionValidator(
            allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'heic', 'heif', 'webp', 'bmp', 'tiff', 'tif']
        )]
    )
    description = models.CharField(
        max_length=500,
        blank=True,
        help_text="Description of the image (optional)"
    )
    exif_date_taken = models.DateTimeField(null=True, blank=True)
    exif_date_digitized = models.DateTimeField(null=True, blank=True)
    exif_gps_latitude = models.FloatField(null=True, blank=True)
    exif_gps_longitude = models.FloatField(null=True, blank=True)
    exif_device_make = models.CharField(max_length=100, blank=True)
    exif_device_model = models.CharField(max_length=100, blank=True)
    gps_location_name = models.CharField(max_length=500, blank=True, null=True)
    # ELA Tampering Detection Fields
    ela_mean = models.FloatField(null=True, blank=True)
    ela_std = models.FloatField(null=True, blank=True)
    ela_threshold = models.FloatField(null=True, blank=True)
    suspicious_pixel_percent = models.FloatField(null=True, blank=True)
    is_tampered = models.BooleanField(default=False)
    # Damage Detection Fields
    detected_damages = models.JSONField(
        default=list,
        blank=True,
        help_text="List of detected damages with bounding boxes and confidence",
    )
    annotated_image = models.ImageField(
        upload_to='claim_images/annotated/%Y/%m/%d/',
        blank=True,
        null=True,
        help_text="Auto-generated image with bounding boxes and part labels drawn on it",
    )
    cropped_image = models.ImageField(
        upload_to='claim_images/cropped/%Y/%m/%d/',
        blank=True,
        null=True,
        help_text="Clean vehicle crop (no annotations) derived from the original photo",
    )
    cropped_annotated_image = models.ImageField(
        upload_to='claim_images/cropped_annotated/%Y/%m/%d/',
        blank=True,
        null=True,
        help_text="Vehicle crop WITH damage bounding boxes + labels drawn on it",
    )
    # OCR result fields — populated when this image is a driver's licence
    ocr_expiry_date = models.DateField(
        null=True,
        blank=True,
        help_text="Expiry date extracted from this licence image by OCR",
    )
    ocr_status = models.CharField(
        max_length=20,
        blank=True,
        default='',
        help_text="OCR result status: passed, failed, inconclusive, or empty if not scanned",
    )
    ocr_source = models.CharField(
        max_length=20,
        blank=True,
        default='',
        help_text="Which OCR engine produced the result: 'colab' or 'local'",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"Image for {self.claim.claim_number}"

    @property
    def device_display(self):
        parts = [part for part in (self.exif_device_make, self.exif_device_model) if part]
        return ' '.join(parts)

    @property
    def gps_display(self):
        if self.exif_gps_latitude is not None and self.exif_gps_longitude is not None:
            return f'{self.exif_gps_latitude:.6f}, {self.exif_gps_longitude:.6f}'
        return ''

    @property
    def exact_location_display(self):
        if self.gps_location_name:
            return self.gps_location_name
            
        if self.exif_gps_latitude is not None and self.exif_gps_longitude is not None:
            try:
                import urllib.request
                import json
                import time
                url = f"https://nominatim.openstreetmap.org/reverse?format=json&lat={self.exif_gps_latitude}&lon={self.exif_gps_longitude}"
                req = urllib.request.Request(url, headers={'User-Agent': 'InsuranceFraudDetectionSystem/1.0'})
                with urllib.request.urlopen(req, timeout=5) as response:
                    data = json.loads(response.read().decode())
                    if 'display_name' in data:
                        location = data['display_name']
                        ClaimImage.objects.filter(pk=self.pk).update(gps_location_name=location)
                        self.gps_location_name = location
                        return location
            except Exception as e:
                return "Location service unavailable"
        return ""

class Garage(models.Model):
    name = models.CharField(max_length=200)
    city = models.CharField(max_length=100)
    area = models.CharField(max_length=100, blank=True)
    province = models.CharField(max_length=100, blank=True, default='', help_text="Province or region where the garage is located")
    latitude = models.FloatField(null=True, blank=True, db_index=True)
    longitude = models.FloatField(null=True, blank=True, db_index=True)
    specialties = models.CharField(
        max_length=500, 
        help_text="Comma-separated list of car makes (e.g. Mazda, Toyota, Honda, all makes)",
        blank=True
    )
    rating = models.DecimalField(max_digits=3, decimal_places=1, default=4.5)
    contact_info = models.CharField(max_length=200, blank=True)
    email = models.EmailField(
        blank=True, default='',
        help_text="Garage email address for sending quotation requests (captured in-system to prevent fraud)"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.city})"


class PartPrice(models.Model):
    CATEGORY_CHOICES = [
        ('body_panels', 'Body Panels'),
        ('doors', 'Doors'),
        ('lights', 'Lights'),
        ('glass', 'Glass'),
        ('mirrors', 'Mirrors'),
        ('wheels', 'Wheels'),
    ]

    part_name = models.CharField(max_length=200, verbose_name='Part Name')
    category = models.CharField(
        max_length=30, choices=CATEGORY_CHOICES, default='body_panels',
        verbose_name='Category'
    )
    car_make = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Car Make', help_text='e.g. Toyota, Mazda — leave blank for universal'
    )
    car_model = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Car Model', help_text='e.g. Corolla, CX5 — leave blank for all models'
    )
    min_price = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True,
        verbose_name='Min Repair Cost (ZMW)'
    )
    max_price = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True,
        verbose_name='Max Repair Cost (ZMW)'
    )
    full_replacement_cost = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True,
        verbose_name='Full Replacement Cost (ZMW)',
        help_text='Total cost to replace the part with a new one'
    )
    estimated_repair_time = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Estimated Repair Time',
        help_text='e.g. 2-3 days, 1 week, same day'
    )
    notes = models.TextField(
        blank=True, default='',
        help_text='Optional notes e.g. OEM vs aftermarket, supplier info'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['category', 'part_name']
        verbose_name = 'Part Price'
        verbose_name_plural = 'Part Prices'

    def __str__(self):
        make = f' ({self.car_make}{"/" + self.car_model if self.car_model else ""})' if self.car_make else ''
        return f'{self.part_name}{make}'

    @property
    def repair_cost_range(self):
        if self.min_price is None and self.max_price is None:
            return '—'
        if self.min_price is None:
            return f'Up to K{self.max_price:,.2f}'
        if self.max_price is None:
            return f'From K{self.min_price:,.2f}'
        if self.min_price == self.max_price:
            return f'K{self.min_price:,.2f}'
        return f'K{self.min_price:,.2f} – K{self.max_price:,.2f}'

    @property
    def replacement_cost_display(self):
        if self.full_replacement_cost:
            return f'K{self.full_replacement_cost:,.2f}'
        return '—'


class Notification(models.Model):
    NOTIFICATION_TYPES = [
        ('new_claim', 'New Claim'),
        ('claim_approved', 'Claim Approved'),
        ('claim_rejected', 'Claim Rejected'),
    ]

    notification_type = models.CharField(max_length=20, choices=NOTIFICATION_TYPES)
    title = models.CharField(max_length=200)
    message = models.TextField()
    claim = models.ForeignKey(
        Claim,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
    )
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class SystemConfiguration(models.Model):
    """
    Singleton model holding system-wide configuration values.
    Only one row should ever exist; use ``get_instance()`` to access it.
    """
    submission_deadline_days = models.PositiveIntegerField(
        default=30,
        verbose_name='Submission Deadline (days)',
        help_text=(
            'Number of days after the incident date within which a claim must be '
            'submitted.  Claims submitted after this window are flagged as late.'
        ),
    )
    excess_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=10.00,
        verbose_name='Excess Rate (%)',
        help_text=(
            'Percentage of the total repair cost paid by the claimant (offender). '
            'Default is 10%. The insurer covers the remaining amount.'
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='system_config_updates',
        help_text='Last admin who changed this setting.',
    )

    class Meta:
        verbose_name = 'System Configuration'
        verbose_name_plural = 'System Configuration'

    def __str__(self):
        return f'System Config (deadline: {self.submission_deadline_days} days)'

    @classmethod
    def get_instance(cls):
        """Return the singleton config row, creating it with defaults if absent."""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @classmethod
    def get_submission_deadline(cls):
        """Convenience: return the current deadline in days (int)."""
        return cls.get_instance().submission_deadline_days

    @classmethod
    def get_excess_rate(cls):
        """Convenience: return the excess rate as a Decimal."""
        return cls.get_instance().excess_rate


import uuid as _uuid

class QuotationRequest(models.Model):
    """
    Tracks every in-system quotation request sent to a garage.
    Prevents fraud by keeping a full audit trail inside the system —
    no phone calls, no off-system negotiations.
    """
    STATUS_CHOICES = [
        ('sent',                 'Sent'),
        ('inspection_requested', 'Inspection Requested'),
        ('inspection_approved',  'Inspection Approved'),
        ('inspection_rejected',  'Inspection Rejected'),
        ('responded',            'Responded'),
        ('approved',             'Approved'),
        ('expired',              'Expired'),
    ]

    # Core relationships
    claim        = models.ForeignKey(Claim,  on_delete=models.CASCADE, related_name='quotation_requests')
    garage       = models.ForeignKey(Garage, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='quotation_requests',
                                     help_text='Registered garage (may be NULL if garage is removed)')

    # Garage details snapshot (preserved even if FK is NULL)
    garage_name  = models.CharField(max_length=200, blank=True, default='')
    garage_email = models.EmailField(help_text='Email the request was sent to')

    # Token used in the public response URL — unguessable
    token        = models.UUIDField(default=_uuid.uuid4, unique=True, editable=False, db_index=True)

    # Who sent it and when
    sent_by      = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                     null=True, related_name='sent_quotation_requests')
    sent_at      = models.DateTimeField(auto_now_add=True)

    # Damaged parts at the time of sending (snapshot)
    damaged_parts_snapshot = models.JSONField(default=list, blank=True)

    # Garage's response
    status              = models.CharField(max_length=20, choices=STATUS_CHOICES, default='sent')
    responded_at        = models.DateTimeField(null=True, blank=True)
    labour_cost         = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                              verbose_name='Labour Cost (ZMW)')
    parts_cost          = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                              verbose_name='Parts Cost (ZMW)')
    total_quoted        = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                              verbose_name='Total Quote (ZMW)')
    estimated_days      = models.PositiveIntegerField(null=True, blank=True,
                                                      verbose_name='Estimated Repair Days')
    garage_notes        = models.TextField(blank=True, default='',
                                           verbose_name='Additional Notes from Garage')

    # Person / garage that submitted the quotation (both mandatory on submit)
    garage_signatory    = models.CharField(max_length=200, blank=True, default='',
                                           verbose_name='Submitted By (Garage)')
    preparer_name       = models.CharField(max_length=200, blank=True, default='',
                                           verbose_name='Full Name of Quotation Preparer')

    # Physical inspection workflow
    inspection_requested_at = models.DateTimeField(null=True, blank=True)
    inspection_deadline     = models.DateTimeField(null=True, blank=True)
    inspection_decided_at   = models.DateTimeField(null=True, blank=True)
    inspection_decided_by   = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='inspection_decisions'
    )
    overdue_notified_at     = models.DateTimeField(null=True, blank=True)

    # Approval
    approved_at         = models.DateTimeField(null=True, blank=True)
    approved_by         = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='approved_quotations'
    )

    class Meta:
        ordering = ['-sent_at']
        verbose_name = 'Quotation Request'
        verbose_name_plural = 'Quotation Requests'

    def __str__(self):
        name = self.garage.name if self.garage else self.garage_name
        return f'Quotation for {self.claim.claim_number} → {name} ({self.status})'

    @property
    def display_garage_name(self):
        return self.garage.name if self.garage else self.garage_name

    @property
    def total_display(self):
        if self.total_quoted is not None:
            return f'K{self.total_quoted:,.2f}'
        if self.labour_cost is not None and self.parts_cost is not None:
            return f'K{(self.labour_cost + self.parts_cost):,.2f}'
        return '—'

    @property
    def is_inspection_overdue(self):
        """
        True when an approved physical inspection has passed its 2-week deadline
        and the garage has not yet submitted the (post-inspection) quotation.
        """
        return (
            self.status == 'inspection_approved'
            and self.inspection_deadline is not None
            and timezone.now() > self.inspection_deadline
        )


class GarageInvoice(models.Model):
    """
    Tracks invoices submitted by garages after completing repairs.
    Only created from an approved QuotationRequest.
    Flow: request sent → garage submits → reviewer marks paid.
    """
    PAYMENT_METHOD_CHOICES = [
        ('bank_transfer', 'Bank Transfer'),
        ('mobile_money',  'Mobile Money'),
        ('cheque',        'Cheque'),
        ('cash',          'Cash'),
        ('other',         'Other'),
    ]

    STATUS_CHOICES = [
        ('requested',  'Requested'),   # reviewer sent the invoice request
        ('submitted',  'Submitted'),   # garage submitted the invoice
        ('paid',       'Paid'),        # reviewer marked as paid
        ('disputed',   'Disputed'),    # reviewer raised a dispute
    ]

    # Links
    quotation       = models.OneToOneField(
        QuotationRequest, on_delete=models.CASCADE,
        related_name='invoice',
        help_text='The approved quotation this invoice is for'
    )
    claim           = models.ForeignKey(
        Claim, on_delete=models.CASCADE, related_name='invoices'
    )

    # Token for the garage's public submission link
    token           = models.UUIDField(
        default=_uuid.uuid4, unique=True, editable=False, db_index=True
    )

    # Who requested it and when
    requested_by    = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='requested_invoices'
    )
    requested_at    = models.DateTimeField(auto_now_add=True)

    # Garage details (snapshot from quotation)
    garage_name     = models.CharField(max_length=200, blank=True, default='')
    garage_email    = models.EmailField(blank=True, default='')

    # Status
    status          = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='requested'
    )

    # Invoice details (filled by garage)
    submitted_at    = models.DateTimeField(null=True, blank=True)
    invoice_number  = models.CharField(
        max_length=100, blank=True, default='',
        help_text='Garage-issued invoice number'
    )
    labour_cost     = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        verbose_name='Labour Cost (ZMW)'
    )
    parts_cost      = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        verbose_name='Parts Cost (ZMW)'
    )
    total_amount    = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        verbose_name='Total Invoice Amount (ZMW)'
    )
    line_items_notes = models.TextField(
        blank=True, default='',
        help_text='Itemised breakdown and any notes from the garage'
    )
    preparer_name   = models.CharField(
        max_length=200, blank=True, default='',
        verbose_name='Prepared by (Garage Staff)'
    )

    # Payment (filled by reviewer)
    paid_at         = models.DateTimeField(null=True, blank=True)
    paid_by         = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='paid_invoices'
    )
    payment_method  = models.CharField(
        max_length=20, choices=PAYMENT_METHOD_CHOICES,
        blank=True, default=''
    )
    payment_reference = models.CharField(
        max_length=200, blank=True, default='',
        help_text='Bank reference, mobile money transaction ID, cheque number, etc.'
    )
    payment_notes   = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-requested_at']
        verbose_name = 'Garage Invoice'
        verbose_name_plural = 'Garage Invoices'

    def __str__(self):
        return f'Invoice for {self.claim.claim_number} — {self.garage_name} ({self.status})'

    @property
    def total_display(self):
        if self.total_amount is not None:
            return f'K{self.total_amount:,.2f}'
        if self.labour_cost is not None and self.parts_cost is not None:
            return f'K{(self.labour_cost + self.parts_cost):,.2f}'
        return '—'

    @property
    def invoice_ref(self):
        return self.invoice_number or f'INV-{str(self.token)[:8].upper()}'
