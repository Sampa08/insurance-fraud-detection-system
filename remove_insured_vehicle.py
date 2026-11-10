import re

with open("templates/claims/claim_form.html", "r") as f:
    content = f.read()

pattern = r'          <hr class="my-4">\n          <h6 class="text-muted text-uppercase small fw-bold mb-3"><i class="bi bi-car-front me-1"></i> Insured Vehicle Details</h6>\n          <div class="row g-3">\n            <div class="col-md-4">\n              <label for="{{ form.car_registration_number.id_for_label }}" class="form-label">Registration Number</label>\n              {{ form.car_registration_number }}\n              {% if form.car_registration_number.errors %}<div class="invalid-feedback d-block">{{ form.car_registration_number.errors.0 }}</div>{% endif %}\n              <div class="form-text">e.g. ABC 1234</div>\n            </div>\n            <div class="col-md-4">\n              <label for="{{ form.car_make.id_for_label }}" class="form-label">Car Make</label>\n              {{ form.car_make }}\n              {% if form.car_make.errors %}<div class="invalid-feedback d-block">{{ form.car_make.errors.0 }}</div>{% endif %}\n            </div>\n            <div class="col-md-4">\n              <label for="{{ form.car_model.id_for_label }}" class="form-label">Car Model</label>\n              {{ form.car_model }}\n              {% if form.car_model.errors %}<div class="invalid-feedback d-block">{{ form.car_model.errors.0 }}</div>{% endif %}\n            </div>\n          </div>\n'

new_content = re.sub(pattern, '', content, flags=re.MULTILINE)

with open("templates/claims/claim_form.html", "w") as f:
    f.write(new_content)

