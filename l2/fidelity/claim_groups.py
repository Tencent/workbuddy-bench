"""Group only identical explicit scope; never derive base metrics or aliases."""


def group_claims(claims):
    groups = {}
    for index, claim in enumerate(claims):
        scope = claim.get('structured') or {}
        fields = ('entity', 'metric', 'geo', 'time', 'unit')
        values = tuple(str(scope.get(k, claim.get(k, ''))) for k in fields)
        complete = all(values[i] for i in (0, 1, 3))
        key = (values, claim.get('cited_source', ''),
               tuple(sorted(claim.get('cited_urls') or []))) if complete else ('single', index)
        label = ' · '.join(v for v in values if v) if complete else claim.get('text', '')
        group = groups.setdefault(key, {'label': label, 'claim_indices': [], 'slides': []})
        group['claim_indices'].append(index)
        for slide in claim.get('slides') or [claim.get('slide')]:
            if slide is not None and slide not in group['slides']:
                group['slides'].append(slide)
    for group in groups.values():
        group['slides'].sort()
    return list(groups.values())
