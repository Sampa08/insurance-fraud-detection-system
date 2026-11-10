import re

with open("templates/claims/claim_form.html", "r") as f:
    content = f.read()

# Extract Section 2
sec2_start = content.find("<!-- ─── 2. Third Party Information ─── -->")
sec3_start = content.find("<!-- ─── 3. Driver at the Time of the Accident ─── -->")
sec4_start = content.find("<!-- ─── 4. Police Report & Photos ─── -->")

if sec2_start != -1 and sec3_start != -1 and sec4_start != -1:
    section2_content = content[sec2_start:sec3_start]
    section3_content = content[sec3_start:sec4_start]

    # Swap their data-section numbers and step badges
    section2_swapped = section2_content.replace('data-section="2"', 'data-section="3"').replace('<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">2</span>', '<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">3</span>').replace('<!-- ─── 2. Third Party Information ─── -->', '<!-- ─── 3. Third Party Information ─── -->')
    
    section3_swapped = section3_content.replace('data-section="3"', 'data-section="2"').replace('<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">3</span>', '<span class="step-badge" style="background:rgba(255,255,255,.2);color:#fff;">2</span>').replace('<!-- ─── 3. Driver at the Time of the Accident ─── -->', '<!-- ─── 2. Driver at the Time of the Accident ─── -->')

    # Reassemble the file
    new_content = content[:sec2_start] + section3_swapped + section2_swapped + content[sec4_start:]

    with open("templates/claims/claim_form.html", "w") as f:
        f.write(new_content)
    print("Successfully swapped sections.")
else:
    print("Could not find section markers.")

