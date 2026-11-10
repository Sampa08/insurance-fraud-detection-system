from django.contrib import admin
from unfold.admin import ModelAdmin
from unfold.admin import TabularInline
from .models import Claim, ClaimImage, Garage, PartPrice, SystemConfiguration

class ClaimImageInline(TabularInline):
    model = ClaimImage
    extra = 1

@admin.register(Claim)
class ClaimAdmin(ModelAdmin):
    list_display = ('claim_number', 'first_name', 'last_name', 'status', 'created_at')
    list_filter = ('status', 'is_opened')
    search_fields = ('claim_number', 'first_name', 'last_name', 'claimant_email')
    inlines = [ClaimImageInline]

@admin.register(Garage)
class GarageAdmin(ModelAdmin):
    list_display = ('name', 'city', 'area', 'rating')
    list_filter = ('city', 'rating')
    search_fields = ('name', 'city', 'area')
    exclude = ('latitude', 'longitude')

@admin.register(ClaimImage)
class ClaimImageAdmin(ModelAdmin):
    list_display = ('claim', 'image', 'uploaded_at', 'is_tampered', 'suspicious_pixel_percent', 'get_detected_parts')
    list_filter = ('uploaded_at', 'is_tampered')
    search_fields = ('claim__claim_number',)
    readonly_fields = (
        'ela_mean', 'ela_std', 'ela_threshold', 'suspicious_pixel_percent', 'is_tampered',
        'get_detected_parts_display',
    )
    
    fieldsets = (
        (None, {
            'fields': ('claim', 'image', 'description', 'uploaded_at')
        }),
        ('EXIF Metadata', {
            'fields': ('exif_date_taken', 'exif_date_digitized', 'exif_gps_latitude', 'exif_gps_longitude', 'exif_device_make', 'exif_device_model', 'gps_location_name')
        }),
        ('Image Integrity Analysis', {
            'fields': ('ela_mean', 'ela_std', 'ela_threshold', 'suspicious_pixel_percent', 'is_tampered')
        }),
        ('Damage Detection', {
            'fields': ('get_detected_parts_display',),
        }),
    )
    
    def get_detected_parts(self, obj):
        if obj.detected_damages:
            return ", ".join([d['part'] for d in obj.detected_damages])
        return "No damages detected"
    get_detected_parts.short_description = "Detected Parts"
    
    def get_detected_parts_display(self, obj):
        if not obj.detected_damages:
            return "No damages detected"
        
        html_parts = []
        for damage in obj.detected_damages:
            html_parts.append(
                f"<li><strong>{damage['part']}</strong> (confidence: {damage['confidence']:.2f})</li>"
            )
        return "<ul>" + "".join(html_parts) + "</ul>"
    get_detected_parts_display.allow_tags = True
    get_detected_parts_display.short_description = "Detected Damages"

@admin.register(SystemConfiguration)
class SystemConfigurationAdmin(ModelAdmin):
    list_display = ('submission_deadline_days', 'updated_at', 'updated_by')
    readonly_fields = ('updated_at', 'updated_by')

    def has_add_permission(self, request):
        # Only one row allowed — disable 'Add' if a row already exists
        return not SystemConfiguration.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PartPrice)
class PartPriceAdmin(ModelAdmin):
    list_display = ('part_name', 'category', 'car_make', 'car_model', 'repair_cost_range', 'replacement_cost_display')
    list_filter = ('category', 'car_make')
    search_fields = ('part_name', 'car_make', 'car_model')

from django.contrib.auth.models import User, Group
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from unfold.forms import UserCreationForm, UserChangeForm

admin.site.unregister(User)
admin.site.unregister(Group)


@admin.register(User)
class UserAdmin(BaseUserAdmin, ModelAdmin):
    add_form = UserCreationForm
    form = UserChangeForm
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("username", "password1", "password2"),
        }),
    )

