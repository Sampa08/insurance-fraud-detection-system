path = 'templates/claims/claim_form.html'
lines = open(path, encoding='utf-8').readlines()

# Find start: the 3.5 Damage section comment
# Find end: the 4. Police Report section
start = end = None
for i, l in enumerate(lines):
    if start is None and '3.5 Damage' in l:
        start = i
    if start is not None and end is None and '4. Police Report' in l and 'Photos' in l:
        end = i
        break

print(f"Removing lines {start+1}–{end} ({end-start} lines)")
new_lines = lines[:start] + lines[end:]
open(path, 'w', encoding='utf-8').writelines(new_lines)
print(f"Done. {len(new_lines)} lines remaining.")
