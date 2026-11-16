from django.urls import path
from . import views

urlpatterns = [
    path('', views.claim_list, name='claim_list'),
    path('new/', views.claim_create, name='claim_create'),
    path('<int:pk>/', views.claim_detail, name='claim_detail'),
    path('<int:pk>/open/', views.claim_loading, name='claim_loading'),
    path('<int:pk>/update_status/', views.update_claim_status, name='update_claim_status'),
    path('<int:pk>/dismiss_recommendation/', views.dismiss_recommendation, name='dismiss_recommendation'),
    path('<int:pk>/update_damaged_parts/', views.update_damaged_parts, name='update_damaged_parts'),
    path('<int:pk>/analysis/', views.claim_analysis_api, name='claim_analysis_api'),
    path('notifications/<int:pk>/read/', views.mark_notification_read, name='mark_notification_read'),
    path('notifications/mark-all-read/', views.mark_all_notifications_read, name='mark_all_notifications_read'),
    path('notifications/api/', views.notifications_api, name='notifications_api'),
    path(
        '<int:claim_id>/image/<int:image_id>/delete/',
        views.claim_delete_image,
        name='claim_delete_image'
    ),
    path('bulk-delete/', views.bulk_delete_claims, name='bulk_delete_claims'),
    path('api/admin-recent-claims/', views.admin_recent_claims_api, name='admin_recent_claims_api'),
    path('<int:claim_pk>/send-quotation/', views.send_quotation_request, name='send_quotation_request'),
    path('<int:claim_pk>/log-quotation/', views.log_manual_quotation, name='log_manual_quotation'),
    path('<int:claim_pk>/generate-quotation-link/', views.generate_quotation_link, name='generate_quotation_link'),
    path('<int:claim_pk>/quotation-status/', views.quotation_requests_api, name='quotation_requests_api'),
    path('quotation/<int:qr_pk>/approve/', views.approve_quotation, name='approve_quotation'),
    path('quotation/<int:qr_pk>/accept-inspection/', views.accept_inspection, name='accept_inspection'),
    path('quotation/<int:qr_pk>/reject-inspection/', views.reject_inspection, name='reject_inspection'),
    path('quotation/<int:qr_pk>/resend-approval/', views.resend_approval_email, name='resend_approval_email'),
    path('quotation/<int:qr_pk>/request-invoice/', views.request_invoice, name='request_invoice'),
    path('<int:claim_pk>/invoice-status/', views.invoice_status_api, name='invoice_status_api'),
    path('invoice/<int:invoice_pk>/mark-paid/', views.mark_invoice_paid, name='mark_invoice_paid'),
]
