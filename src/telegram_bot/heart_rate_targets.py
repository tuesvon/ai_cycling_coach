"""Use explicit absolute cycling HR zone upper boundaries, not estimated HRmax."""
from math import isfinite


def build_hr_zones(profile):
    values = profile.get('hr_zones')
    names = profile.get('hr_zone_names')
    maximum = profile.get('max_heart_rate')
    # Explicit absolute boundaries are usable even if max HR is absent.
    limit=maximum if type(maximum) in (int,float) and isfinite(maximum) and 60<=maximum<=260 else 260
    if (not isinstance(values,list) or not 2 <= len(values) <= 12
            or not isinstance(names,list) or len(names) != len(values)
            or any(type(v) not in (int,float) or not isfinite(v) or not 40 <= v <= limit or int(v)!=v for v in values)
            or any(a >= b for a,b in zip(values,values[1:]))
            or any(not isinstance(n,str) or not n.strip() for n in names)):
        return []
    return [{'zone': i+1, 'name': names[i], 'min_bpm': None if i==0 else int(values[i-1])+1, 'max_bpm': int(v)} for i,v in enumerate(values)]


def easy_hr_guidance(decision, profile, caps):
    """Only use HR as an easy-session guide. Do not equate HR Z5 with power Z5."""
    if not caps.get('has_heart_rate_monitor'):
        return 'ЧСС: пульсометр не указан; ориентируйся на самочувствие.'
    zones = build_hr_zones(profile)
    if not zones:
        return 'ЧСС: нет подтверждённых индивидуальных границ зон.'
    intensity = decision.get('today',{}).get('intensity')
    if intensity not in ('easy','recovery'):
        return 'ЧСС: контроль реакции организма; не догоняй целевой пульс на коротких интервалах.'
    # The first two conventional cycling zones can be used only when their labels
    # explicitly identify recovery/endurance rather than arbitrary custom zones.
    def conventional(name, number):
        import re
        label = ' '.join(name.casefold().replace('_',' ').replace('-',' ').split())
        label = re.sub(r'^z(?:one)?\s*'+str(number)+r'\s*[:.]?\s+', '', label)
        return label in ({'active recovery','recovery','z1','zone 1','восстановление','активное восстановление'} if number==1 else {'endurance','aerobic endurance','aerobic','endurance training','z2','zone 2','выносливость','аэробная выносливость'})
    if not conventional(zones[0]['name'],1) or (intensity=='easy' and not conventional(zones[1]['name'],2)):
        return ('ЧСС: названия индивидуальных зон неоднозначны; целевой диапазон не назначен. '
                + 'Границы из профиля: ' + '; '.join(f"Z{z['zone']} {z['name']}: до {z['max_bpm']}" for z in zones) + ' уд/мин.')
    first = zones[0]['max_bpm']
    if intensity=='recovery':
        return f'ЧСС: восстановительная Z1 — до {first} уд/мин; не нужно специально повышать пульс.'
    second = zones[1]
    return (f"ЧСС: основной лёгкий блок Z2 — {second['min_bpm']}–{second['max_bpm']} уд/мин; "
            f'разминка/заминка Z1 — до {first} уд/мин. При росте пульса снизь нагрузку, не догоняй диапазон.')
