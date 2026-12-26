"""Read-only threshold witnesses. No proof, scheduling or pricing authority."""
from decimal import Decimal
import re

from .markets import array, rule_hash
from .util import Blocked, digest

# Entire retained description, with only the documented threshold slots replaced.
TEMPLATES = {
    'meteor': 'cb1665af4efff88fcdbe4c5e1b448174d9af37f482cd04e2462634dd9d113504',
    'fed': '343d27908bc0ef9ba903e98a88bba8ec43aac1ec1cb410651bebabdf24c265bf',
}
SEARCH = {'meteor': '%meteor strike%', 'fed': '%upper bound reach%higher in 2027?'}


def parse(m):
    """Bind title, metadata and every threshold occurrence to one known body."""
    q = m.get('question')
    text = m.get('description')
    if not isinstance(q, str) or not isinstance(text, str):
        return None
    if (not re.fullmatch('[1-9][0-9]{0,19}', str(m.get('id')))
            or m.get('negRisk') is not False or m.get('resolutionMechanism') != 'oracle'
            or m.get('umaResolutionStatuses') != '[]' or m.get('additionalContext') is not None
            or m.get('clarifications') is not None):
        return None
    try:
        if array(m.get('outcomes')) != ['Yes', 'No']:
            return None
    except Blocked:
        return None

    fed = re.fullmatch(r"Will the Fed's upper bound reach ([0-9]{1,2}(?:\.[0-9]{1,3})?)% or higher in 2027\?", q)
    if fed:
        family = 'fed'
        value = fed[1]
        if (m.get('resolutionSource') != 'https://www.federalreserve.gov/monetarypolicy/openmarket.htm'
                or m.get('endDate') != '2028-01-01T04:59:00Z' or m.get('version') != 'v2'
                or m.get('fallbackResolutionType') != 'equal_split' or m.get('groupItemTitle') != f'↑ {value}%'):
            return None
        slot = f'at or above {value}%'
        if text.count(slot) != 2:
            return None
        template = text.replace(slot, 'at or above #%')
    else:
        family = 'meteor'
        kt = re.fullmatch(r'([1-9][0-9]{0,6})kt meteor strike in 2026\?', q)
        if kt:
            value, token = kt[1], kt[1] + ' kilotons'
        elif q == 'Major meteor strike (10kt+) in 2026?':
            value, token = '10', '10 kilotons'
        elif q == '1 megaton meteor strike in 2026?':
            value, token = '1000', '1 megaton (1000 kilotons)'
        else:
            return None
        if (m.get('resolutionSource') != 'https://cneos.jpl.nasa.gov/fireballs/'
                or m.get('endDate') != '2027-03-01T04:59:00Z' or m.get('version') != 'v1'
                or m.get('fallbackResolutionType') != 'none' or m.get('groupItemTitle') != ''):
            return None
        slot = f'greater than or equal to {token} of TNT'
        if text.count(slot) != 1:
            return None
        template = text.replace(slot, 'greater than or equal to # of TNT')
    if digest(template) == TEMPLATES[family]:
        return family, Decimal(value)
    return None


def compare(seed, peers):
    """Assume one shared maximum and binary outcomes. At low, the reverse pays zero."""
    parsed = parse(seed)
    if not parsed:
        return None
    family, threshold = parsed
    choices = []
    seen = {str(seed['id'])}
    for peer in peers:
        other = parse(peer)
        if not other or other[0] != family or other[1] == threshold or str(peer['id']) in seen:
            continue
        seen.add(str(peer['id']))
        low, high = sorted((threshold, other[1]))
        a, b = (seed, peer) if threshold == high else (peer, seed)
        payouts = []
        for maximum in (low - 1, low, high):
            yes_a, yes_b = maximum >= high, maximum >= low
            payouts.append([int(not yes_a) + yes_b, int(not yes_b) + yes_a])
        choices.append(dict(high=str(a['id']), low=str(b['id']), upper=str(high), lower=str(low),
                            payouts=payouts, peer=peer, peer_version=rule_hash(peer)))
    if choices:
        return dict(family=family, scope='conditional_only', version=rule_hash(seed), choices=choices)
    return None
