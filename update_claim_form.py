import re

with open("templates/claims/claim_form.html", "r") as f:
    content = f.read()

# 1. Update progress bar
content = content.replace(
    '<span class="step-dot" data-step="4">4</span>\n      </div>',
    '<span class="step-dot" data-step="4">4</span>\n        <span class="step-line" data-between="4-5"></span>\n        <span class="step-dot" data-step="5">5</span>\n      </div>'
)

# 2. Remove Vehicle Details from Section 1
vehicle_details_pattern = r'          <label class="form-label mt-3">Vehicle Details</label>\n          <div class="row g-3 mt-1">.*?</div>\n          </div>'
content = re.sub(vehicle_details_pattern, '', content, flags=re.DOTALL)

# 3. Update Section 2 middle part
section2_middle_old = """            <div class="col-md-6">
              <label for="{{ form.third_party_nrc_number.id_for_label }}" class="form-label">NRC Number</label>
              {{ form.third_party_nrc_number }}
              {% if form.third_party_nrc_number.errors %}<div class="invalid-feedback d-block">{{ form.third_party_nrc_number.errors.0 }}</div>{% endif %}
            </div>
          </div>

          <div class="row g-3 mt-1">
            <div class="col-md-6">
              <label for="{{ form.third_party_email.id_for_label }}" class="form-label">Email Address</label>
              {{ form.third_party_email }}
              {% if form.third_party_email.errors %}<div class="invalid-feedback d-block">{{ form.third_party_email.errors.0 }}</div>{% endif %}
            </div>
            <div class="col-md-6">
              <label for="{{ form.third_party_policy_type.id_for_label }}" class="form-label">Type of Policy</label>
              {{ form.third_party_policy_type }}
              {% if form.third_party_policy_type.errors %}<div class="invalid-feedback d-block">{{ form.third_party_policy_type.errors.0 }}</div>{% endif %}
            </div>
          </div>"""

section2_middle_new = """            <div class="col-md-6">
              <label for="{{ form.third_party_insurer.id_for_label }}" class="form-label">Insurer</label>
              {{ form.third_party_insurer }}
              {% if form.third_party_insurer.errors %}<div class="invalid-feedback d-block">{{ form.third_party_insurer.errors.0 }}</div>{% endif %}
            </div>
          </div>

          <div class="row g-3 mt-1">
            <div class="col-md-6">
              <label for="{{ form.third_party_policy_number.id_for_label }}" class="form-label">Policy Number</label>
              {{ form.third_party_policy_number }}
              {% if form.third_party_policy_number.errors %}<div class="invalid-feedback d-block">{{ form.third_party_policy_number.errors.0 }}</div>{% endif %}
            </div>
            <div class="col-md-6">
              <label for="{{ form.third_party_policy_type.id_for_label }}" class="form-label">Policy Type</label>
              {{ form.third_party_policy_type }}
              {% if form.third_party_policy_type.errors %}<div class="invalid-feedback d-block">{{ form.third_party_policy_type.errors.0 }}</div>{% endif %}
            </div>
          </div>
          
          <hr class="my-4">
          <h6 class="text-muted text-uppercase small fw-bold mb-3"><i class="bi bi-person-badge me-1"></i> Third Party Driver's License</h6>
          <div class="row g-3">
            <div class="col-md-6">
              <label for="{{ form.third_party_drivers_license_front.id_for_label }}" class="form-label">Driver's License (Front)</label>
              {{ form.third_party_drivers_license_front }}
              {% if form.third_party_drivers_license_front.errors %}<div class="invalid-feedback d-block">{{ form.third_party_drivers_license_front.errors.0 }}</div>{% endif %}
            </div>
            <div class="col-md-6">
              <label for="{{ form.third_party_drivers_license_back.id_for_label }}" class="form-label">Driver's License (Back)</label>
              {{ form.third_party_drivers_license_back }}
              {% if form.third_party_drivers_license_back.errors %}<div class="invalid-feedback d-block">{{ form.third_party_drivers_license_back.errors.0 }}</div>{% endif %}
            </div>
          </div>
          
          <hr class="my-4">
          <h6 class="text-muted text-uppercase small fw-bold mb-3"><i class="bi bi-car-front me-1"></i> Insured Vehicle Details</h6>
          <div class="row g-3">
            <div class="col-md-4">
              <label for="{{ form.car_registration_number.id_for_label }}" class="form-label">Registration Number</label>
              {{ form.car_registration_number }}
              {% if form.car_registration_number.errors %}<div class="invalid-feedback d-block">{{ form.car_registration_number.errors.0 }}</div>{% endif %}
              <div class="form-text">e.g. ABC 1234</div>
            </div>
            <div class="col-md-4">
              <label for="{{ form.car_make.id_for_label }}" class="form-label">Car Make</label>
              {{ form.car_make }}
              {% if form.car_make.errors %}<div class="invalid-feedback d-block">{{ form.car_make.errors.0 }}</div>{% endif %}
            </div>
            <div class="col-md-4">
              <label for="{{ form.car_model.id_for_label }}" class="form-label">Car Model</label>
              {{ form.car_model }}
              {% if form.car_model.errors %}<div class="invalid-feedback d-block">{{ form.car_model.errors.0 }}</div>{% endif %}
            </div>
          </div>"""

content = content.replace(section2_middle_old, section2_middle_new)

# 4. Section 3 Creation
section3_old = """          <div class="row g-3">
            <div class="col-12">
              <h6 class="text-muted text-uppercase small fw-bold"><i class="bi bi-card-text me-1"></i> Driver's License</h6>"""

section3_new = """        </div>
      </div>

      <!-- ─── 3. Driver at the Time of the Accident ─── -->
      <div class="section-card card" data-section="3">
        <div class="card-header" style="background:linear-gradient(135deg,#f8961e,#f3722c);color:#fff;">
          <span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">3</span>
          <div><h5 class="mb-0"><i class="bi bi-person-lines-fill me-2"></i>Driver at the Time of the Accident</h5></div>
        </div>
        <div class="card-body">
          <div class="row g-3 mb-4">
            <div class="col-md-6">
              <label for="{{ form.driver_first_name.id_for_label }}" class="form-label">First Name <span class="text-danger">*</span></label>
              {{ form.driver_first_name }}
              {% if form.driver_first_name.errors %}<div class="invalid-feedback d-block">{{ form.driver_first_name.errors.0 }}</div>{% endif %}
            </div>
            <div class="col-md-6">
              <label for="{{ form.driver_last_name.id_for_label }}" class="form-label">Last Name <span class="text-danger">*</span></label>
              {{ form.driver_last_name }}
              {% if form.driver_last_name.errors %}<div class="invalid-feedback d-block">{{ form.driver_last_name.errors.0 }}</div>{% endif %}
            </div>
          </div>
          <div class="row g-3 mb-4">
            <div class="col-md-6">
              <label for="{{ form.driver_license_class.id_for_label }}" class="form-label">License Class <span class="text-danger">*</span></label>
              {{ form.driver_license_class }}
              {% if form.driver_license_class.errors %}<div class="invalid-feedback d-block">{{ form.driver_license_class.errors.0 }}</div>{% endif %}
            </div>
            <div class="col-md-6">
              <label for="{{ form.driver_license_number.id_for_label }}" class="form-label">Driver's License Number <span class="text-danger">*</span></label>
              {{ form.driver_license_number }}
              {% if form.driver_license_number.errors %}<div class="invalid-feedback d-block">{{ form.driver_license_number.errors.0 }}</div>{% endif %}
            </div>
          </div>

          <div class="row g-3">
            <div class="col-12">
              <h6 class="text-muted text-uppercase small fw-bold"><i class="bi bi-card-text me-1"></i> Driver's License Images</h6>"""

content = content.replace(section3_old, section3_new)

# 5. Shift sections 3 -> 4, and 4 -> 5
content = content.replace(
    '<!-- ─── 3. Police Report & Photos ─── -->\n      <div class="section-card card" data-section="3">',
    '<!-- ─── 4. Police Report & Photos ─── -->\n      <div class="section-card card" data-section="4">'
)
content = content.replace(
    '<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">3</span>\n          <div><h5 class="mb-0"><i class="bi bi-shield-check me-2"></i>Police Report',
    '<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">4</span>\n          <div><h5 class="mb-0"><i class="bi bi-shield-check me-2"></i>Police Report'
)

content = content.replace(
    '<!-- ─── 4. Incident Details ─── -->\n      <div class="section-card card" data-section="4">',
    '<!-- ─── 5. Incident Details ─── -->\n      <div class="section-card card" data-section="5">'
)
content = content.replace(
    '<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">4</span>\n          <div><h5 class="mb-0"><i class="bi bi-journal-text me-2"></i>Incident Details</h5></div>',
    '<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">5</span>\n          <div><h5 class="mb-0"><i class="bi bi-journal-text me-2"></i>Incident Details</h5></div>'
)

with open("templates/claims/claim_form.html", "w") as f:
    f.write(content)

