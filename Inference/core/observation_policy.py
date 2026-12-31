"""Apply the exam's frozen policy to candidate observations."""
OBJECT_TYPES = frozenset({'book', 'laptop', 'cell_phone'})


def apply_policy(observations, session):
    allowed = OBJECT_TYPES.intersection(session.get('allowedObjects') or [])
    paper = session.get('proctoring', {}).get('allowPaper', False)
    return [v for v in observations if v['type'] not in allowed
            and not (paper and v['type'] == 'looking_down')
            and (session.get('flagHeadMovement', True) or not v['type'].startswith('looking_'))]
