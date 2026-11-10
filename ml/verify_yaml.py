import yaml
with open('ml/datasets/car-damage/data.yaml') as f:
    d = yaml.safe_load(f)
print('nc:', d['nc'])
print('names count:', len(d['names']))
print('names:')
for i, n in enumerate(d['names']):
    n_clean = n.split('#')[0].strip()
    print(f'  {i}: {n_clean}')
