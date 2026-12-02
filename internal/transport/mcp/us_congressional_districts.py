"""Static US House congressional district counts per state.

Based on 119th Congress apportionment (post-2020 census). 435 seats total.
At-large states (1 district) use the "XX-AL" district code convention;
multi-district states use zero-padded numeric codes ("XX-01" through "XX-NN").
"""

from typing import Dict, List, Optional, Tuple

# state_code -> (state_name, total_districts)
_STATE_DISTRICTS: Dict[str, Tuple[str, int]] = {
    "AL": ("Alabama", 7),
    "AK": ("Alaska", 1),
    "AZ": ("Arizona", 9),
    "AR": ("Arkansas", 4),
    "CA": ("California", 52),
    "CO": ("Colorado", 8),
    "CT": ("Connecticut", 5),
    "DE": ("Delaware", 1),
    "FL": ("Florida", 28),
    "GA": ("Georgia", 14),
    "HI": ("Hawaii", 2),
    "ID": ("Idaho", 2),
    "IL": ("Illinois", 17),
    "IN": ("Indiana", 9),
    "IA": ("Iowa", 4),
    "KS": ("Kansas", 4),
    "KY": ("Kentucky", 6),
    "LA": ("Louisiana", 6),
    "ME": ("Maine", 2),
    "MD": ("Maryland", 8),
    "MA": ("Massachusetts", 9),
    "MI": ("Michigan", 13),
    "MN": ("Minnesota", 8),
    "MS": ("Mississippi", 4),
    "MO": ("Missouri", 8),
    "MT": ("Montana", 2),
    "NE": ("Nebraska", 3),
    "NV": ("Nevada", 4),
    "NH": ("New Hampshire", 2),
    "NJ": ("New Jersey", 12),
    "NM": ("New Mexico", 3),
    "NY": ("New York", 26),
    "NC": ("North Carolina", 14),
    "ND": ("North Dakota", 1),
    "OH": ("Ohio", 15),
    "OK": ("Oklahoma", 5),
    "OR": ("Oregon", 6),
    "PA": ("Pennsylvania", 17),
    "RI": ("Rhode Island", 2),
    "SC": ("South Carolina", 7),
    "SD": ("South Dakota", 1),
    "TN": ("Tennessee", 9),
    "TX": ("Texas", 38),
    "UT": ("Utah", 4),
    "VT": ("Vermont", 1),
    "VA": ("Virginia", 11),
    "WA": ("Washington", 10),
    "WV": ("West Virginia", 2),
    "WI": ("Wisconsin", 8),
    "WY": ("Wyoming", 1),
}

_NAME_TO_CODE: Dict[str, str] = {
    name.lower(): code for code, (name, _) in _STATE_DISTRICTS.items()
}


def resolve_state_code(state: str) -> Optional[str]:
    """Accept a state code or full name (case-insensitive); return 2-letter code or None."""
    if not state:
        return None
    s = state.strip()
    if len(s) == 2 and s.upper() in _STATE_DISTRICTS:
        return s.upper()
    return _NAME_TO_CODE.get(s.lower())


def list_district_codes(state_code: str) -> List[str]:
    """Return district codes for a state (e.g. ["AL-01", ..., "AL-07"] or ["AK-AL"])."""
    entry = _STATE_DISTRICTS.get(state_code)
    if not entry:
        return []
    _, total = entry
    if total == 1:
        return [f"{state_code}-AL"]
    return [f"{state_code}-{i:02d}" for i in range(1, total + 1)]


def get_state_info(state: str) -> Optional[Dict[str, object]]:
    """Look up a state by code or full name. Returns dict with state, state_code,
    total_districts, districts. None if state is unknown.
    """
    code = resolve_state_code(state)
    if code is None:
        return None
    name, total = _STATE_DISTRICTS[code]
    return {
        "state": name,
        "state_code": code,
        "total_districts": total,
        "districts": list_district_codes(code),
    }


def all_state_codes() -> List[str]:
    return list(_STATE_DISTRICTS.keys())
