"""
URL configuration for fraud_detection_system project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from django.conf import settings
from django.conf.urls.static import static

from claims import views

from django.contrib.auth.views import LogoutView
from unfold.sites import UnfoldAdminSite

# Use Unfold's AdminSite which registers required URLs like 'search'
admin.site.__class__ = UnfoldAdminSite

urlpatterns = [
    # Override admin logout to redirect straight to login (no confirmation page)
    path('admin/logout/', LogoutView.as_view(next_page='/admin/login/'), name='admin_logout'),
    path('admin/', admin.site.urls),
    path('', views.home, name='home'),
    path('home/', RedirectView.as_view(pattern_name='home', permanent=False)),
    # Short, shareable links for claim submission on any device
    path('claim/', views.claim_create, name='short_claim'),
    path('submit/', views.claim_create, name='submit_claim'),
    path('file-a-claim/', views.claim_create, name='file_a_claim'),
    path('login/', views.login_view, name='login'),
    path('internal/', views.internal_login_view, name='internal_portal'),
    path('internal/login/', views.internal_login_view, name='internal_login'),
    path('logout/', views.logout_view, name='logout'),
    path('internal/create-user/', views.internal_create_user, name='internal_create_user'),
    path('internal/set-password/', views.set_own_password, name='set_own_password'),
    path('internal/admin/', views.internal_admin_home, name='internal_admin_home'),
    path('internal/admin/users/', views.internal_admin_users, name='internal_admin_users'),
    path('internal/admin/garages/', views.internal_admin_garages, name='internal_admin_garages'),
    path('internal/admin/part-pricing/', views.internal_part_pricing, name='internal_part_pricing'),
    path('internal/admin/submission-config/', views.internal_admin_submission_config, name='internal_admin_submission_config'),
    path('internal/home/', views.internal_home, name='internal_home'),
    path('internal/claims/', views.internal_claim_list, name='internal_claim_list'),
    path('internal/claims/<int:pk>/delete/', views.delete_claim, name='delete_claim'),
    path('internal/settings/', views.internal_settings, name='internal_settings'),
    path('internal/reports/', views.internal_reports, name='internal_reports'),
    path('internal/reports/download/<str:report_type>/', views.download_report_pdf, name='download_report_pdf'),
    path('claims/', include('claims.urls')),
    path('claims/damage-diagram/', views.damage_diagram, name='damage_diagram'),
    path('claims/save-damaged-parts/', views.save_damaged_parts_session, name='save_damaged_parts'),
    path('claims/submitted/<str:claim_number>/', views.claim_success, name='claim_success'),
    # Public quotation response page — no login required, secured by UUID token
    path('quotation/respond/<uuid:token>/', views.quotation_respond, name='quotation_respond'),
    # Public invoice submission page — no login required, secured by UUID token
    path('invoice/submit/<uuid:token>/', views.invoice_submit, name='invoice_submit'),
]

# Serve media files in both development and production.
# In production on Railway, files are on the persistent volume at /app/media.
from django.views.static import serve
from django.urls import re_path

urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]

