"""Google Places API (New) service for discovering churches and schools."""

import json
import urllib.parse
import urllib.request
from typing import Any

from backend import config as cfg

# Places API (New) - not Legacy
TEXT_SEARCH_NEW_URL = "https://places.googleapis.com/v1/places:searchText"
PLACE_DETAILS_NEW_URL = "https://places.googleapis.com/v1/places"  # GET /places/PLACE_ID
FIELD_MASK_SEARCH = "places.id,places.displayName,places.formattedAddress"
FIELD_MASK_DETAILS = "websiteUri,nationalPhoneNumber,internationalPhoneNumber"
MAX_RESULTS_DEFAULT = 20
MAX_DETAILS_PER_RUN = 20  # limit Place Details calls to stay within free tier
PAGE_SIZE = 20  # Places API max per page


def _api_post(url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[dict[str, Any], str | None]:
    """POST JSON body; return (response_json, error_message_if_failed)."""
    try:
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={**headers, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode()), None
    except urllib.error.HTTPError as e:
        try:
            err_body = e.read().decode()
        except Exception:
            err_body = ""
        return {}, f"HTTP {e.code}: {err_body[:500] if err_body else e.reason}"
    except urllib.error.URLError as e:
        return {}, f"URLError: {e.reason}"
    except json.JSONDecodeError as e:
        return {}, f"JSON decode: {e!s}"
    except Exception as e:
        return {}, f"{type(e).__name__}: {e!s}"


# We do not guess or assume emails; Places API does not provide email. Places API does not provide email; leave blank for discovered leads.


def _api_get(url: str, headers: dict[str, str]) -> tuple[dict[str, Any], str | None]:
    """GET request; return (response_json, error_message_if_failed)."""
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode()), None
    except urllib.error.HTTPError as e:
        try:
            err_body = e.read().decode()
        except Exception:
            err_body = ""
        return {}, f"HTTP {e.code}: {err_body[:500] if err_body else e.reason}"
    except urllib.error.URLError as e:
        return {}, f"URLError: {e.reason}"
    except json.JSONDecodeError as e:
        return {}, f"JSON decode: {e!s}"
    except Exception as e:
        return {}, f"{type(e).__name__}: {e!s}"


def _get_place_details_new(place_id: str, key: str) -> dict[str, Any]:
    """Fetch Place Details (New) for website and phone."""
    if not place_id or not key:
        return {}
    # Place id from New API is like "ChIJ..." or "places/ChIJ..."; URL is /v1/places/ChIJ...
    pid = place_id.replace("places/", "") if place_id.startswith("places/") else place_id
    url = f"{PLACE_DETAILS_NEW_URL}/{pid}?fields={FIELD_MASK_DETAILS.replace(',', '%2C')}"
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK_DETAILS}
    data, _ = _api_get(url, headers)
    return data if isinstance(data, dict) else {}


def _search_one_page(
    text_query: str,
    place_type: str,
    page_token: str | None,
    key: str,
    headers: dict[str, str],
) -> tuple[list[dict], str | None, str | None]:
    """One Places API searchText request. Returns (raw_places, next_page_token, error)."""
    body: dict[str, Any] = {"textQuery": text_query, "pageSize": PAGE_SIZE, "includedType": place_type}
    if page_token:
        body["pageToken"] = page_token
    data, api_error = _api_post(TEXT_SEARCH_NEW_URL, body, headers)
    if api_error:
        return [], None, api_error
    raw_places = data.get("places", []) if isinstance(data, dict) else []
    next_token = (data.get("nextPageToken") or "").strip() or None
    return raw_places, next_token, None


def search_places(
    query: str,
    target: str,
    max_results: int = MAX_RESULTS_DEFAULT,
    fetch_details: bool = True,
    existing_counts: dict[str, int] | None = None,
    page_tokens: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Search for churches and/or schools via Google Places API (New) Text Search.
    target: "churches" | "schools" | "both"
    existing_counts: optional {"church": N, "school": M} to skip N/M results per type (first call only).
    page_tokens: optional {"church": token, "school": token} to fetch next page (continuation).
    Returns { "places": [...], "next_page_tokens": {"church": token or None, "school": token or None}, "debug": {...} }.
    """
    key = cfg.GOOGLE_PLACES_API_KEY or ""
    debug_steps: list[dict[str, Any]] = []
    summary_parts: list[str] = []
    existing_counts = existing_counts or {}
    next_page_tokens: dict[str, str | None] = {}

    if not key:
        return {
            "places": [],
            "next_page_tokens": {},
            "debug": {
                "steps": [{"query": query, "target": target, "error": "GOOGLE_PLACES_API_KEY not set"}],
                "summary": "Places API key not set. Add it in Configure.",
            },
        }

    if target == "churches":
        types_to_search = [("church", "churches")]
    elif target == "schools":
        types_to_search = [("school", "schools")]
    else:
        types_to_search = [("church", "churches"), ("school", "schools")]

    query_norm = (query or "").strip() or "any"
    results: list[dict[str, Any]] = []
    seen_place_ids: set[str] = set()
    per_type = max(5, min(PAGE_SIZE, max_results // len(types_to_search)))
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK_SEARCH}

    for place_type, target_key in types_to_search:
        text_query = (f"{place_type} in {query}" if query else place_type).strip()
        discovery_key = f"{query_norm}|{target_key}"
        page_token: str | None = page_tokens.get(place_type) if page_tokens else None
        skip_count = 0 if page_tokens else existing_counts.get(place_type, 0)

        # When continuing (page_tokens), no skip. Otherwise skip already-seen pages.
        while skip_count > 0:
            raw_places, next_token, err = _search_one_page(text_query, place_type, page_token, key, headers)
            if err:
                debug_steps.append({"request": {"query": text_query, "type": place_type}, "error": err})
                summary_parts.append(f"{place_type}: {err}")
                break
            debug_steps.append({
                "request": {"query": text_query, "type": place_type, "skip_page": True},
                "response_status": "OK",
                "results_count": len(raw_places),
            })
            skip_count -= len(raw_places)
            page_token = next_token
            if not page_token or skip_count <= 0:
                break

        raw_places, next_token, err = _search_one_page(text_query, place_type, page_token, key, headers)
        next_page_tokens[place_type] = next_token
        if err:
            debug_steps.append({"request": {"query": text_query, "type": place_type}, "error": err})
            summary_parts.append(f"{place_type}: {err}")
            continue
        debug_steps.append({
            "request": {"query": text_query, "type": place_type},
            "response_status": "OK",
            "results_count": len(raw_places),
        })
        summary_parts.append(f"{place_type}: status=OK, results={len(raw_places)}")

        for p in raw_places[:per_type]:
            raw_id = p.get("id") or ""
            place_id = raw_id.replace("places/", "") if raw_id.startswith("places/") else raw_id
            if not place_id or place_id in seen_place_ids:
                continue
            seen_place_ids.add(place_id)
            display_name = p.get("displayName") or {}
            name = (display_name.get("text") or "").strip() if isinstance(display_name, dict) else ""
            address = (p.get("formattedAddress") or "").strip()
            website = ""
            phone = ""
            email = ""
            if fetch_details and len(results) < MAX_DETAILS_PER_RUN:
                details = _get_place_details_new(raw_id, key)
                website = (details.get("websiteUri") or "").strip()
                phone = (details.get("nationalPhoneNumber") or details.get("internationalPhoneNumber") or "").strip()
                # Scrape website for email if we have a URL
                if website:
                    try:
                        from backend.services.scraper import scrape_email_from_website
                        scrape_result = scrape_email_from_website(website, check_contact_pages=True)
                        email = scrape_result.get("email", "")
                    except Exception:
                        pass  # Scraping failed, leave email empty
            # Email scraped from website; leave empty if scraping failed
            results.append({
                "name": "",
                "company": name,
                "email": email,
                "website": website,
                "phone": phone,
                "address": address,
                "discovery_key": discovery_key,
            })
            if len(results) >= max_results:
                break
        if len(results) >= max_results:
            break

    summary = "; ".join(summary_parts) if summary_parts else "No API calls made."
    return {
        "places": results[:max_results],
        "next_page_tokens": next_page_tokens,
        "debug": {"steps": debug_steps, "summary": summary},
    }
