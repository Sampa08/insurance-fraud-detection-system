from django import forms
from django.forms import ClearableFileInput
from django.contrib.auth.forms import UserCreationForm, SetPasswordForm
from django.contrib.auth.models import User
from django.utils import timezone
from django.contrib.auth.password_validation import validate_password
from .models import Claim, ClaimImage, Garage, PartPrice, WARNING_SIGN_CHOICES


class MultipleFileInput(ClearableFileInput):
    allow_multiple_selected = True


class MultiDocInput(forms.FileInput):
    """A file input that renders the HTML ``multiple`` attribute so the user can
    pick several files at once, while still reporting a single file to the form
    field (Django's default single-file behaviour). Any extra files are read
    from ``request.FILES`` in ``claim_create`` and stored as ClaimImage rows, so
    the model's ImageField/FileField validation keeps working unchanged.
    """

    allow_multiple_selected = True  # required to allow the `multiple` attribute

    def __init__(self, attrs=None):
        attrs = {} if attrs is None else dict(attrs)
        attrs["multiple"] = True
        super().__init__(attrs)

    def value_from_datadict(self, data, files, name):
        # Only hand the last selected file to the field's clean() so the normal
        # single-file validators run; the view picks up the full list itself.
        return files.get(name)


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            result = [single_file_clean(d) for d in data]
        else:
            result = single_file_clean(data)
        return result


# Claim-form uploads that accept more than one image. The first file is saved
# to the corresponding single ImageField on Claim; any extra files are stored
# as ClaimImage rows (see claim_create). Driver's licence photos are excluded —
# they are a fixed front/back pair. Key = form/model field, value = ClaimImage
# image_type used for the extra files.
MULTI_UPLOAD_FIELDS = {
    'nrc_front':                         'nrc_front',
    'nrc_back':                          'nrc_back',
    'police_report':                     'police_report',
    'third_party_white_book':            'white_book',
    'other_property_image':              'other_property',
    'personal_injury_medical_report':    'medical_report',
    'tp_personal_injury_medical_report': 'tp_medical_report',
    'tp_injury_medical_report':          'tp_injury_report',
}
MAX_DOC_IMAGES = 5
MAX_DOC_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB per file


class ClaimForm(forms.ModelForm):
    images = MultipleFileField(
        required=True,
        widget=MultipleFileInput(attrs={
            'class': 'form-control',
            'id': 'accidentImagesInput',
            'accept': 'image/*',
            'multiple': True,
            'style': 'display:none;'
        }),
        help_text='Upload one or more accident images (JPG, PNG, GIF, HEIC, WebP, BMP, TIFF)'
    )

    # Optional checkbox group for warning signs present at the time of the
    # incident. Stored as a JSON list on Claim.warning_signs. Not required.
    # CheckboxSelectMultiple lets Django pre-check the previously saved values
    # when editing an existing claim, and surfaces validation errors for
    # tampered/invalid values automatically.
    warning_signs = forms.MultipleChoiceField(
        required=False,
        choices=[(c, c) for c in WARNING_SIGN_CHOICES],
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model = Claim
        fields = [
            'first_name',
            'last_name',
            'claimant_email',
            'claimant_phone',
            'nrc_number',
            'tpin',
            # Policy Information
            'policy_number',
            'cover_type',
            'car_registration_number',
            'car_make',
            'car_model',
            'car_year',
            'engine_number',
            # Identity Documents
            'nrc_front',
            'nrc_back',
            'drivers_license_front',
            'drivers_license_back',
            'police_report',
            # Incident
            'incident_date',
            'province',
            'incident_location',
            'narrative',
            'warning_signs',
            # Driver Information
            'driver_first_name',
            'driver_last_name',
            'driver_nrc',
            'driver_license_number',
            'driver_license_class',
            'driver_relationship',
            'driver_license_image',
            # Third Party Information
            'third_party_first_name',
            'third_party_last_name',
            'third_party_license_number',
            'third_party_insurer',
            'third_party_policy_number',
            'third_party_policy_type',
            'third_party_drivers_license_front',
            'third_party_drivers_license_back',
            'third_party_car_make',
            'third_party_car_model',
            'third_party_car_year',
            'third_party_car_registration_number',
            'third_party_vehicle_value',
            'third_party_is_hire_purchase',
            'third_party_hire_purchase_details',
            'third_party_registered_name',
            'third_party_white_book',
            # Garage Quotations
            'garage_quotation',
            # Other Property Damaged
            'other_property_type',
            'other_property_nature_of_damage',
            'other_property_estimated_cost',
            'other_property_image',
            # Personal Injuries
            'personal_injury_first_name',
            'personal_injury_last_name',
            'personal_injury_nature',
            'personal_injury_medical_report',
            # Third Party Personal Injuries
            'tp_personal_injury_first_name',
            'tp_personal_injury_last_name',
            'tp_personal_injury_nature',
            'tp_personal_injury_medical_report',
            # Third Party Injuries
            'tp_injury_first_name',
            'tp_injury_last_name',
            'tp_injury_nature',
            'tp_injury_medical_report',
        ]
        _doc_capture_attrs = {'class': 'form-control', 'accept': 'image/*'}
        _doc_pdf_capture_attrs = {'class': 'form-control', 'accept': 'image/*,application/pdf'}
        # Same as above but allow selecting several files at once. Every image
        # upload except the driver's licence photos supports multiple images;
        # the extra files are stored as ClaimImage rows on submit.
        _doc_multi_attrs = {**_doc_capture_attrs, 'multiple': True}
        _doc_pdf_multi_attrs = {**_doc_pdf_capture_attrs, 'multiple': True}

        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'First name', 'autocomplete': 'given-name', 'inputmode': 'text'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Last name', 'autocomplete': 'family-name', 'inputmode': 'text'}),
            'claimant_email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'email@example.com', 'autocomplete': 'email', 'inputmode': 'email'}),
            'claimant_phone': forms.TextInput(attrs={'class': 'form-control', 'pattern': '^[0-9]{9,10}$', 'maxlength': '10', 'title': 'Please enter 9 or 10 digits', 'autocomplete': 'tel-national', 'inputmode': 'numeric'}),
            'nrc_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 123456/78/1', 'inputmode': 'text'}),
            'tpin': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 1000000000', 'inputmode': 'numeric'}),
            # Policy Information
            'policy_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. POL-2024-001', 'autocomplete': 'off', 'inputmode': 'text'}),
            'cover_type': forms.Select(attrs={'class': 'form-select'}),
            'car_registration_number': forms.TextInput(attrs={'class': 'form-control text-uppercase', 'placeholder': 'e.g., ABC 1234', 'autocomplete': 'off', 'inputmode': 'text'}),
            'car_make': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Mazda', 'inputmode': 'text'}),
            'car_model': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. CX5', 'inputmode': 'text'}),
            'car_year': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 2011', 'min': '1900', 'max': '2100', 'inputmode': 'numeric'}),
            'engine_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 1NZFE1234567', 'inputmode': 'text'}),
            # Identity Documents
            'nrc_front': MultiDocInput(_doc_multi_attrs),
            'nrc_back': MultiDocInput(_doc_multi_attrs),
            'drivers_license_front': forms.FileInput({**_doc_capture_attrs, 'id': 'id_drivers_license_front'}),
            'drivers_license_back': forms.FileInput({**_doc_capture_attrs, 'id': 'id_drivers_license_back'}),
            'police_report': MultiDocInput(_doc_multi_attrs),
            # Incident
            'incident_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'province': forms.HiddenInput(),
            'incident_location': forms.HiddenInput(attrs={'id': 'hidden_incident_location'}),
            # damaged_parts is handled manually in the view — not via form field
            'narrative': forms.Textarea(attrs={'class': 'form-control', 'placeholder': 'Provide a detailed account of the incident...', 'rows': 6, 'inputmode': 'text'}),
            # Driver Information
            'driver_first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': "Driver's first name", 'autocomplete': 'given-name', 'inputmode': 'text'}),
            'driver_last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': "Driver's last name", 'autocomplete': 'family-name', 'inputmode': 'text'}),
            'driver_nrc': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 123456/78/1', 'inputmode': 'text'}),
            'driver_license_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'License number (10 digits)', 'pattern': '^[0-9]{10}$', 'maxlength': '10', 'title': 'License number must be exactly 10 digits', 'inputmode': 'numeric'}),
            'driver_license_class': forms.Select(attrs={'class': 'form-select'}),
            'driver_relationship': forms.Select(attrs={'class': 'form-select'}),
            'driver_license_image': forms.FileInput(_doc_capture_attrs),

            # Third Party Information
            'third_party_first_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "Third Party First Name",
                'autocomplete': 'given-name',
                'inputmode': 'text',
            }),
            'third_party_last_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "Third Party Last Name",
                'autocomplete': 'family-name',
                'inputmode': 'text',
            }),
            'third_party_license_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "License number (10 digits)",
                'pattern': '^[0-9]{10}$',
                'maxlength': '10',
                'title': 'License number must be exactly 10 digits',
                'inputmode': 'numeric',
            }),
            'third_party_insurer': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "Insurer Name",
                'inputmode': 'text',
            }),
            'third_party_policy_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "Policy Number",
                'inputmode': 'text',
            }),
            'third_party_policy_type': forms.Select(
                attrs={'class': 'form-select'},
            ),
            'third_party_drivers_license_front': forms.FileInput(_doc_capture_attrs),
            'third_party_drivers_license_back': forms.FileInput(_doc_capture_attrs),

            # Third Party Vehicle Information
            'third_party_car_make': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Toyota',
                'inputmode': 'text',
            }),
            'third_party_car_model': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Corolla',
                'inputmode': 'text',
            }),
            'third_party_car_year': forms.NumberInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. 2011',
                'min': '1900',
                'max': '2100',
                'inputmode': 'numeric',
            }),
            'third_party_is_hire_purchase': forms.Select(attrs={
                'class': 'form-select',
                'id': 'id_third_party_is_hire_purchase'
            }),
            'third_party_hire_purchase_details': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Provide hire purchase or loan details...',
                'rows': 3,
                'id': 'id_third_party_hire_purchase_details',
                'inputmode': 'text',
            }),
            'third_party_registered_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Full name of the registered vehicle owner',
                'inputmode': 'text',
            }),
            'third_party_white_book': MultiDocInput(_doc_multi_attrs),
            # Garage Quotations
            'garage_quotation': forms.FileInput(_doc_pdf_capture_attrs),
            # Other Property Damaged
            'other_property_type': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Building, Fence, Wall, Merchandise',
                'inputmode': 'text',
            }),
            'other_property_nature_of_damage': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Describe the damage to the other property...',
                'rows': 3,
                'inputmode': 'text',
            }),
            'other_property_estimated_cost': forms.NumberInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. 5000.00',
                'step': '0.01',
                'min': '0',
                'inputmode': 'decimal',
            }),
            'other_property_image': MultiDocInput(_doc_multi_attrs),
            # Personal Injuries
            'personal_injury_first_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'First name',
                'autocomplete': 'given-name',
                'inputmode': 'text',
            }),
            'personal_injury_last_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Last name',
                'autocomplete': 'family-name',
                'inputmode': 'text',
            }),
            'personal_injury_nature': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Describe the nature of personal injuries sustained...',
                'rows': 3,
                'inputmode': 'text',
            }),
            'personal_injury_medical_report': MultiDocInput(_doc_pdf_multi_attrs),
            # Third Party Personal Injuries
            'tp_personal_injury_first_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'First name',
                'autocomplete': 'given-name',
                'inputmode': 'text',
            }),
            'tp_personal_injury_last_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Last name',
                'autocomplete': 'family-name',
                'inputmode': 'text',
            }),
            'tp_personal_injury_nature': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Describe the nature of personal injuries sustained by the third party...',
                'rows': 3,
                'inputmode': 'text',
            }),
            'tp_personal_injury_medical_report': MultiDocInput(_doc_pdf_multi_attrs),
            # Third Party Injuries
            'tp_injury_first_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'First name',
                'autocomplete': 'given-name',
                'inputmode': 'text',
            }),
            'tp_injury_last_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Last name',
                'autocomplete': 'family-name',
                'inputmode': 'text',
            }),
            'tp_injury_nature': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Describe the nature of third party injuries sustained...',
                'rows': 3,
                'inputmode': 'text',
            }),
            'tp_injury_medical_report': MultiDocInput(_doc_pdf_multi_attrs),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['drivers_license_front'].required = True
        self.fields['drivers_license_back'].required = True
        self.fields['police_report'].required = True
        self.fields['incident_location'].required = False
        self.fields['province'].required = False
        self.fields['incident_date'].widget.attrs['max'] = timezone.localdate().isoformat()

        # Section 2 — Driver at the Time of the Accident is optional
        for fname in [
            'driver_first_name', 'driver_last_name',
            'driver_license_number', 'driver_license_class',
            'drivers_license_front', 'drivers_license_back',
        ]:
            if fname in self.fields:
                self.fields[fname].required = False

        # Driver's licence numbers must be exactly 10 digits — enforce the hard
        # 10-character limit at the field level so the browser blocks input
        # beyond 10 digits (the model's max_length would otherwise allow more).
        for fname in ['driver_license_number', 'third_party_license_number']:
            if fname in self.fields:
                self.fields[fname].max_length = 10
                self.fields[fname].widget.attrs['maxlength'] = '10'

        # Section 3 — Third Party is entirely optional
        for fname in [
            'third_party_first_name', 'third_party_last_name',
            'third_party_license_number', 'third_party_insurer',
            'third_party_policy_number', 'third_party_policy_type',
            'third_party_drivers_license_front', 'third_party_drivers_license_back',
            'third_party_car_make', 'third_party_car_model', 'third_party_car_year',
            'third_party_car_registration_number', 'third_party_vehicle_value',
            'third_party_is_hire_purchase', 'third_party_hire_purchase_details',
            'third_party_registered_name', 'third_party_white_book',
        ]:
            if fname in self.fields:
                self.fields[fname].required = False

    def clean(self):
        cleaned = super().clean()
        # Enforce count/size limits for the multi-image document uploads. A
        # plain FileField only validates the last selected file, so we check
        # every file submitted for each field here.
        for field_name in MULTI_UPLOAD_FIELDS:
            files = self.files.getlist(field_name)
            if not files:
                continue
            if len(files) > MAX_DOC_IMAGES:
                self.add_error(
                    field_name,
                    f'You can upload a maximum of {MAX_DOC_IMAGES} files.',
                )
            for f in files:
                if f.size > MAX_DOC_IMAGE_BYTES:
                    self.add_error(field_name, 'Each file must be 20 MB or smaller.')
        return cleaned

    def clean_incident_date(self):
        incident_date = self.cleaned_data.get('incident_date')
        if incident_date and incident_date > timezone.localdate():
            raise forms.ValidationError('Incident date cannot be in the future.')
        return incident_date

    def clean_images(self):
        images = self.cleaned_data.get('images')
        if not images:
            raise forms.ValidationError('Please upload at least one accident image.')

        # Enforce maximum number of images
        if isinstance(images, (list, tuple)) and len(images) > 5:
            raise forms.ValidationError('You can upload a maximum of 5 accident images.')

        for image in images if isinstance(images, list) else [images]:
            if image.size > 20 * 1024 * 1024:  # 20MB limit
                raise forms.ValidationError(
                    'Image file too large ( > 20 MB )'
                )
        return images

    def clean_claimant_phone(self):
        phone = self.cleaned_data.get('claimant_phone', '')
        if phone:
            import re
            phone = re.sub(r'\D', '', phone)
            if len(phone) > 10 and phone.startswith('260'):
                phone = phone[3:]
            if len(phone) not in [9, 10]:
                raise forms.ValidationError('Phone number must be 9 or 10 digits (e.g. 770732181 or 0970732181).')
        return phone

    def clean_driver_license_number(self):
        number = self.cleaned_data.get('driver_license_number', '')
        if number:
            import re
            digits = re.sub(r'\D', '', number)
            if len(digits) != 10:
                raise forms.ValidationError("Driver's License Number must be exactly 10 digits.")
            return digits
        return number

    def clean_third_party_license_number(self):
        number = self.cleaned_data.get('third_party_license_number', '')
        if number:
            import re
            digits = re.sub(r'\D', '', number)
            if len(digits) != 10:
                raise forms.ValidationError("Driver's License Number must be exactly 10 digits.")
            return digits
        return number

    def _clean_file_field(self, field_name):
        file = self.cleaned_data.get(field_name)
        if file and file.size > 20 * 1024 * 1024:  # 20MB limit
            raise forms.ValidationError('File too large ( > 20 MB )')
        return file

    def clean_police_report(self):
        return self._clean_file_field('police_report')

    def clean_drivers_license_front(self):
        return self._clean_file_field('drivers_license_front')

    def clean_drivers_license_back(self):
        return self._clean_file_field('drivers_license_back')

    def clean_third_party_drivers_license_front(self):
        return self._clean_file_field('third_party_drivers_license_front')

    def clean_third_party_drivers_license_back(self):
        return self._clean_file_field('third_party_drivers_license_back')

    def clean_third_party_white_book(self):
        return self._clean_file_field('third_party_white_book')

    def clean_garage_quotation(self):
        return self._clean_file_field('garage_quotation')

    def clean_other_property_image(self):
        return self._clean_file_field('other_property_image')

    def clean_personal_injury_medical_report(self):
        return self._clean_file_field('personal_injury_medical_report')

    def clean_tp_personal_injury_medical_report(self):
        return self._clean_file_field('tp_personal_injury_medical_report')

    def clean_tp_injury_medical_report(self):
        return self._clean_file_field('tp_injury_medical_report')


class EmployeeUserCreationForm(UserCreationForm):
    email = forms.EmailField(required=True, widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'email@example.com'}))
    ROLE_CHOICES = [
        ('staff', 'Staff'),
        ('superuser', 'Admin'),
    ]
    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        required=True,
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_role'})
    )

    class Meta:
        model = User
        fields = ['email', 'role', 'password1', 'password2']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Meta.widgets doesn't apply to form-level fields like password1/password2,
        # so we set them here directly to match the email styling.
        self.fields['password1'].widget = forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Password',
            'autocomplete': 'new-password',
        })
        self.fields['password2'].widget = forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Confirm Password',
            'autocomplete': 'new-password',
        })

    def clean_email(self):
        # The email is the login credential, so it must be unique. The username
        # is kept in sync with the email, hence both columns are checked.
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if User.objects.filter(email__iexact=email).exists() or \
                User.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError('A user with this email already exists.')
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        email = self.cleaned_data.get('email', '')
        # The email is the login credential, so it also becomes the username.
        user.email = email
        user.username = email
        role = self.cleaned_data.get('role', 'staff')

        # Set staff status for both roles
        user.is_staff = True
        if role == 'superuser':
            user.is_superuser = True

        if commit:
            user.save()
            # Flag the account so the user is forced to set their own password
            # on first login — the admin-set password is only a temporary credential.
            from .models import UserProfile
            profile = UserProfile.for_user(user)
            profile.must_change_password = True
            profile.save()
        return user


class SetOwnPasswordForm(forms.Form):
    """
    Shown to a user who must change their admin-assigned password on first login,
    or after a password reset by an admin.  Enforces the employee password policy
    via AUTH_PASSWORD_VALIDATORS (claims.models.EmployeePasswordValidator).
    """
    new_password1 = forms.CharField(
        label='New Password',
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter your new password',
            'autocomplete': 'new-password',
            'autofocus': True,
        }),
    )
    new_password2 = forms.CharField(
        label='Confirm New Password',
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Confirm your new password',
            'autocomplete': 'new-password',
        }),
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_new_password1(self):
        password = self.cleaned_data.get('new_password1')
        if password:
            # Reject if the new password is the same as the current admin-set one
            if self.user.check_password(password):
                raise forms.ValidationError(
                    'Your new password must be different from the temporary password assigned by the admin.'
                )
            # Run all AUTH_PASSWORD_VALIDATORS including EmployeePasswordValidator
            validate_password(password, self.user)
        return password

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get('new_password1')
        p2 = cleaned.get('new_password2')
        if p1 and p2 and p1 != p2:
            self.add_error('new_password2', 'The two passwords do not match.')
        return cleaned

    def save(self):
        """Set the new password and clear the must_change_password flag."""
        password = self.cleaned_data['new_password1']
        self.user.set_password(password)
        self.user.save()
        from .models import UserProfile
        profile = UserProfile.for_user(self.user)
        profile.must_change_password = False
        profile.save()
        return self.user


class GarageForm(forms.ModelForm):
    address = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Cairo Road, Lusaka, Zambia',
        }),
        help_text='Street address or area — coordinates will be resolved automatically.'
    )

    class Meta:
        model = Garage
        fields = [
            'name',
            'city',
            'area',
            'province',
            'specialties',
            'rating',
            'contact_info',
            'email',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Garage name'}),
            'city': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'City'}),
            'area': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Area or neighborhood'}),
            'province': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Northern Province'}),
            'specialties': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Mazda, Toyota, Honda'}),
            'rating': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.1', 'min': '0.0', 'max': '5.0'}),
            'contact_info': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Contact phone number'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'garage@example.com'}),
        }

    def clean_rating(self):
        rating = self.cleaned_data.get('rating')
        if rating is None:
            return rating
        if rating < 0 or rating > 5:
            raise forms.ValidationError('Rating must be between 0 and 5.')
        return rating

class PartPriceForm(forms.ModelForm):
    class Meta:
        model = PartPrice
        fields = [
            'part_name', 'category', 'car_make', 'car_model',
            'min_price', 'max_price', 'full_replacement_cost',
            'estimated_repair_time', 'notes',
        ]
        widgets = {
            'part_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Front Bumper, Door Shell'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'car_make': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Toyota (leave blank for universal)'}),
            'car_model': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Corolla (leave blank for all models)'}),
            'min_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': 'Optional'}),
            'max_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': 'Optional'}),
            'full_replacement_cost': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': 'Optional'}),
            'estimated_repair_time': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 2-3 days, 1 week'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'e.g. OEM pricing, aftermarket available'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in ('min_price', 'max_price', 'full_replacement_cost'):
            self.fields[field_name].required = False

    def clean(self):
        cleaned = super().clean()
        min_p = cleaned.get('min_price')
        max_p = cleaned.get('max_price')
        if min_p is not None and max_p is not None and max_p < min_p:
            raise forms.ValidationError('Max repair cost cannot be less than the min repair cost.')
        return cleaned

