"""Validate and normalize US city/state location queries for Discover."""

from __future__ import annotations

import re
from typing import Any

try:
    import us.states
except ImportError:
    us = None  # type: ignore[assignment]

try:
    from geopy.geocoders import Nominatim
    from geopy.exc import GeocoderTimedOut, GeocoderServiceError
except ImportError:
    Nominatim = None  # type: ignore[misc, assignment]
    GeocoderTimedOut = Exception  # type: ignore[misc, assignment]
    GeocoderServiceError = Exception  # type: ignore[misc, assignment]


def _state_lookup(token: str) -> Any:
    """Return State object if token is a valid US state name or abbreviation, else None."""
    if not us or not token or len(token) > 50:
        return None
    token = token.strip()
    if not token:
        return None
    # Try as-is, then lenient variants so "oh", "OH", "ohio", "Ohio" all work
    for candidate in (token, token.upper() if len(token) == 2 else None, token.title()):
        if candidate is None:
            continue
        try:
            state = us.states.lookup(candidate)
            if state:
                return state
        except Exception:
            pass
    return None


def normalize_query_for_validation(query: str) -> str:
    """
    Expand state abbreviations and normalize state names in the query so
    "oh", "OH", "ohio" become "Ohio" and "columbus oh" becomes "columbus Ohio".
    """
    if not query or not query.strip():
        return query
    q = query.strip()
    tokens = re.split(r"[\s,]+", q)
    out = []
    for t in tokens:
        if not t:
            continue
        state = _state_lookup(t)
        if state:
            out.append(state.name)
        else:
            out.append(t)
    return " ".join(out)


# Fallback list so the dropdown always has states even if the us package is missing or fails
_US_STATES_FALLBACK = [
    {"abbr": "AL", "name": "Alabama"}, {"abbr": "AK", "name": "Alaska"}, {"abbr": "AZ", "name": "Arizona"},
    {"abbr": "AR", "name": "Arkansas"}, {"abbr": "CA", "name": "California"}, {"abbr": "CO", "name": "Colorado"},
    {"abbr": "CT", "name": "Connecticut"}, {"abbr": "DE", "name": "Delaware"}, {"abbr": "DC", "name": "District of Columbia"},
    {"abbr": "FL", "name": "Florida"}, {"abbr": "GA", "name": "Georgia"}, {"abbr": "HI", "name": "Hawaii"},
    {"abbr": "ID", "name": "Idaho"}, {"abbr": "IL", "name": "Illinois"}, {"abbr": "IN", "name": "Indiana"},
    {"abbr": "IA", "name": "Iowa"}, {"abbr": "KS", "name": "Kansas"}, {"abbr": "KY", "name": "Kentucky"},
    {"abbr": "LA", "name": "Louisiana"}, {"abbr": "ME", "name": "Maine"}, {"abbr": "MD", "name": "Maryland"},
    {"abbr": "MA", "name": "Massachusetts"}, {"abbr": "MI", "name": "Michigan"}, {"abbr": "MN", "name": "Minnesota"},
    {"abbr": "MS", "name": "Mississippi"}, {"abbr": "MO", "name": "Missouri"}, {"abbr": "MT", "name": "Montana"},
    {"abbr": "NE", "name": "Nebraska"}, {"abbr": "NV", "name": "Nevada"}, {"abbr": "NH", "name": "New Hampshire"},
    {"abbr": "NJ", "name": "New Jersey"}, {"abbr": "NM", "name": "New Mexico"}, {"abbr": "NY", "name": "New York"},
    {"abbr": "NC", "name": "North Carolina"}, {"abbr": "ND", "name": "North Dakota"}, {"abbr": "OH", "name": "Ohio"},
    {"abbr": "OK", "name": "Oklahoma"}, {"abbr": "OR", "name": "Oregon"}, {"abbr": "PA", "name": "Pennsylvania"},
    {"abbr": "RI", "name": "Rhode Island"}, {"abbr": "SC", "name": "South Carolina"}, {"abbr": "SD", "name": "South Dakota"},
    {"abbr": "TN", "name": "Tennessee"}, {"abbr": "TX", "name": "Texas"}, {"abbr": "UT", "name": "Utah"},
    {"abbr": "VT", "name": "Vermont"}, {"abbr": "VA", "name": "Virginia"}, {"abbr": "WA", "name": "Washington"},
    {"abbr": "WV", "name": "West Virginia"}, {"abbr": "WI", "name": "Wisconsin"}, {"abbr": "WY", "name": "Wyoming"},
]


def list_us_states_for_dropdown() -> list[dict[str, str]]:
    """Return list of US states (and DC) for dropdowns: [{"abbr": "OH", "name": "Ohio"}, ...]."""
    result: list[dict[str, str]] = []
    if us:
        states_list = getattr(us, "STATES", None) or getattr(us.states, "STATES", [])
        if states_list:
            result = [{"abbr": getattr(s, "abbr", ""), "name": getattr(s, "name", "")} for s in states_list]
            dc = getattr(us.states, "DC", None)
            if dc and not any(r.get("abbr") == "DC" for r in result):
                result.append({"abbr": dc.abbr, "name": dc.name})
    if not result:
        result = list(_US_STATES_FALLBACK)
    return sorted(result, key=lambda x: (x.get("name") or ""))


def _query_contains_state(query: str) -> tuple[bool, str | None, str | None]:
    """
    Check if query contains a valid US state (name or abbrev).
    Returns (found, state_name, matched_token). state_name is full name for normalized output.
    """
    if not query or not query.strip():
        return False, None, None
    # Try whole query first (e.g. "Ohio")
    state = _state_lookup(query.strip())
    if state:
        return True, state.name, query.strip()
    # Try tokens: last token often state abbrev (e.g. "Columbus OH", "Franklin OH")
    tokens = re.split(r"[\s,]+", query.strip())
    for i in range(len(tokens) - 1, -1, -1):
        state = _state_lookup(tokens[i])
        if state:
            return True, state.name, tokens[i]
    return False, None, None


def _geocode_us(query: str, timeout: int = 5) -> dict[str, Any] | None:
    """
    Geocode query with Nominatim, restricted to US. Returns raw address dict if found in US, else None.
    """
    if not Nominatim or not query or not query.strip():
        return None
    try:
        geolocator = Nominatim(user_agent="nexgentics-leads-discovery")
        # Restrict to US via viewbox (continental US approx) or addressdetails
        location = geolocator.geocode(
            f"{query.strip()}, USA",
            timeout=timeout,
            addressdetails=True,
            exactly_one=True,
        )
        if not location or not location.raw:
            return None
        addr = location.raw.get("address") or {}
        country = (addr.get("country_code") or "").upper()
        if country != "US":
            return None
        return location.raw
    except (GeocoderTimedOut, GeocoderServiceError, Exception):
        return None


def _known_state_names() -> set[str]:
    """Set of official US state names (and DC) for simple acceptance."""
    names = set()
    for s in list_us_states_for_dropdown():
        names.add((s.get("name") or "").strip())
    return names


def validate_location(query: str) -> tuple[bool, str, str | None]:
    """
    Validate a Discover location query (city and/or state). US only.
    Returns (is_valid, normalized_query, error_message).
    - Accepts "Ohio", "Columbus, Ohio", "columbus, oh" (lenient).
    """
    if not query or not query.strip():
        return False, "", "Enter a location (state, or city and state)."
    q = query.strip()
    known = _known_state_names()
    # Fast path: "Ohio" or "Columbus, Ohio" when state name is in our list
    if q in known:
        return True, q, None
    if "," in q:
        part = q.split(",")[-1].strip()
        if part in known:
            return True, q, None
    # Lenient normalization: "oh" → "Ohio", "columbus oh" → "columbus Ohio"
    q = normalize_query_for_validation(q)
    if q in known:
        return True, q, None
    if "," in q:
        part = q.split(",")[-1].strip()
        if part in known:
            return True, q, None
    has_state, state_name, matched_token = _query_contains_state(q)
    if not has_state:
        return False, q, "Select a state from the dropdown (or enter a valid US state name)."
    # Normalize: if we only have state, use state name
    tokens = re.split(r"[\s,]+", q)
    if len(tokens) == 1:
        return True, state_name or q, None
    # Has multiple parts: try to validate as "City, State" via geocode (soft check)
    raw = _geocode_us(q)
    if raw:
        addr = raw.get("address") or {}
        city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality") or ""
        state = addr.get("state") or state_name or ""
        if city and state:
            normalized = f"{city}, {state}"
        elif state:
            normalized = f"{q.split(',')[0].strip()}, {state}" if "," in q else f"{q}, {state_name}"
        else:
            normalized = f"{q}, {state_name}" if state_name and state_name not in q else q
        return True, normalized, None
    # Geocode failed or not in US: still allow if we have a valid state in the query
    if has_state and state_name and matched_token:
        # Remove the state token to get city/rest; normalize to "City, StateName"
        rest = re.sub(r"\b" + re.escape(matched_token) + r"\b", "", q, flags=re.IGNORECASE).strip(" ,")
        if rest:
            normalized = f"{rest}, {state_name}"
        else:
            normalized = state_name
        return True, normalized, None
    if has_state and state_name:
        normalized = state_name
        return True, normalized, None
    return False, q, "Could not validate city. Use a valid US city and state (e.g. Columbus, OH)."
