"""Website scraper service to extract email addresses from business websites."""

import re
import urllib.request
import urllib.error
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse


# Email regex pattern
EMAIL_PATTERN = re.compile(
    r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
    re.IGNORECASE
)

# Common contact page paths to check
CONTACT_PATHS = [
    "/contact",
    "/contact-us",
    "/contactus",
    "/about",
    "/about-us",
    "/aboutus",
    "/connect",
    "/get-in-touch",
    "/reach-us",
]

# Email domains to skip (generic/spam traps/tracking)
SKIP_DOMAINS = {
    "example.com",
    "email.com",
    "domain.com",
    "yoursite.com",
    "yourdomain.com",
    "sentry.io",
    "wixpress.com",
    "sentry-next.wixpress.com",
    "sentry.wixpress.com",
    "wix.com",
    "squarespace.com",
    "mailchimp.com",
    "constantcontact.com",
    "hubspot.com",
    "salesforce.com",
    "zendesk.com",
    "intercom.io",
    "crisp.chat",
    "tawk.to",
    "livechat.com",
}

# Common non-contact emails to skip
SKIP_EMAIL_PREFIXES = [
    "noreply",
    "no-reply",
    "donotreply",
    "support@wix",
    "privacy@",
    "abuse@",
    "postmaster@",
    "mailer-daemon",
    "webmaster@",
    "hostmaster@",
    "admin@wix",
    "security@",
]

# Patterns that indicate tracking/system emails (not real contacts)
SKIP_EMAIL_PATTERNS = [
    r"^[a-f0-9]{20,}@",  # Long hex strings (like Sentry IDs)
    r"@.*sentry",        # Any sentry domain
    r"@.*tracking",      # Tracking domains
    r"@.*analytics",     # Analytics domains
]


class LinkExtractor(HTMLParser):
    """Extract links and mailto: hrefs from HTML."""
    
    def __init__(self):
        super().__init__()
        self.links = []
        self.mailto_emails = []
        self.text_content = []
        self._in_body = False
    
    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == "body":
            self._in_body = True
        if tag == "a":
            href = attrs_dict.get("href", "")
            if href.startswith("mailto:"):
                # Extract email(s) from mailto: - can have multiple separated by ; or ,
                email_part = href.replace("mailto:", "").split("?")[0].strip()
                # Split on semicolon, comma, or space
                for sep in [";", ",", " "]:
                    if sep in email_part:
                        emails = [e.strip() for e in email_part.split(sep)]
                        for email in emails:
                            if email and "@" in email:
                                self.mailto_emails.append(email.lower())
                        break
                else:
                    # No separator found, single email
                    if email_part and "@" in email_part:
                        self.mailto_emails.append(email_part.lower())
            elif href and not href.startswith("#") and not href.startswith("javascript:"):
                self.links.append(href)
    
    def handle_data(self, data):
        if self._in_body:
            self.text_content.append(data)
    
    def handle_endtag(self, tag):
        if tag == "body":
            self._in_body = False


def _fetch_page(url: str, timeout: int = 10) -> tuple[str, str | None]:
    """Fetch a web page. Returns (html_content, error_message)."""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_type = resp.headers.get("Content-Type", "")
            if "text/html" not in content_type.lower():
                return "", "Not HTML content"
            charset = "utf-8"
            if "charset=" in content_type:
                charset = content_type.split("charset=")[-1].split(";")[0].strip()
            html = resp.read().decode(charset, errors="replace")
            return html, None
    except urllib.error.HTTPError as e:
        return "", f"HTTP {e.code}"
    except urllib.error.URLError as e:
        return "", f"URL error: {e.reason}"
    except Exception as e:
        return "", f"{type(e).__name__}: {str(e)[:100]}"


def _is_valid_email(email: str) -> bool:
    """Check if email is valid and not a skip email."""
    if not email or "@" not in email:
        return False
    email_lower = email.lower().strip()
    # Check domain blacklist
    domain = email_lower.split("@")[-1]
    if domain in SKIP_DOMAINS:
        return False
    # Check if domain contains any skip domain as substring
    for skip_domain in SKIP_DOMAINS:
        if skip_domain in domain:
            return False
    # Check prefix blacklist
    for prefix in SKIP_EMAIL_PREFIXES:
        if email_lower.startswith(prefix):
            return False
    # Check regex patterns for system/tracking emails
    for pattern in SKIP_EMAIL_PATTERNS:
        if re.match(pattern, email_lower):
            return False
    # Basic format check
    if not EMAIL_PATTERN.match(email):
        return False
    return True


def _extract_emails_from_html(html: str) -> tuple[list[str], list[str]]:
    """Extract emails from HTML content. Returns (mailto_emails, text_emails)."""
    parser = LinkExtractor()
    try:
        parser.feed(html)
    except Exception:
        pass
    
    # Get mailto emails
    mailto_emails = [e for e in parser.mailto_emails if _is_valid_email(e)]
    
    # Get emails from text content
    text = " ".join(parser.text_content)
    text_emails = []
    for match in EMAIL_PATTERN.findall(text):
        if _is_valid_email(match) and match.lower() not in [e.lower() for e in mailto_emails]:
            text_emails.append(match.lower())
    
    # Also check raw HTML for emails (some are in attributes, scripts, etc.)
    for match in EMAIL_PATTERN.findall(html):
        match_lower = match.lower()
        if _is_valid_email(match) and match_lower not in [e.lower() for e in mailto_emails + text_emails]:
            text_emails.append(match_lower)
    
    return mailto_emails, text_emails


def _normalize_url(url: str) -> str:
    """Normalize URL to include scheme."""
    url = url.strip()
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def scrape_email_from_website(url: str, check_contact_pages: bool = True) -> dict[str, Any]:
    """
    Scrape a website to find email addresses.
    
    Returns dict with:
        - email: str - Best email found (or empty)
        - all_emails: list[str] - All emails found
        - source: str - Where the email was found (homepage, mailto, contact page, etc.)
        - error: str | None - Error message if failed
    """
    url = _normalize_url(url)
    if not url:
        return {"email": "", "all_emails": [], "source": "", "error": "No URL provided"}
    
    result = {
        "email": "",
        "all_emails": [],
        "source": "",
        "error": None,
    }
    
    # Parse base URL
    parsed = urlparse(url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    
    # First, try the main page
    html, err = _fetch_page(url)
    if err:
        result["error"] = err
        return result
    
    mailto_emails, text_emails = _extract_emails_from_html(html)
    
    # Prefer mailto emails (more reliable)
    if mailto_emails:
        result["email"] = mailto_emails[0]
        result["all_emails"] = list(set(mailto_emails + text_emails))
        result["source"] = "mailto (homepage)"
        return result
    
    if text_emails:
        result["email"] = text_emails[0]
        result["all_emails"] = text_emails
        result["source"] = "text (homepage)"
        # Continue to check contact pages for better emails
    
    # Try contact pages
    if check_contact_pages:
        for path in CONTACT_PATHS:
            contact_url = urljoin(base_url, path)
            html, err = _fetch_page(contact_url, timeout=5)
            if err:
                continue
            
            mailto_emails, text_emails = _extract_emails_from_html(html)
            
            if mailto_emails:
                # Found mailto on contact page - this is best
                if not result["email"] or result["source"] != "mailto (homepage)":
                    result["email"] = mailto_emails[0]
                    result["source"] = f"mailto ({path})"
                result["all_emails"] = list(set(result["all_emails"] + mailto_emails + text_emails))
                return result
            
            if text_emails and not result["email"]:
                result["email"] = text_emails[0]
                result["all_emails"] = list(set(result["all_emails"] + text_emails))
                result["source"] = f"text ({path})"
    
    if not result["email"] and not result["all_emails"]:
        result["error"] = "No email found"
    
    return result


def scrape_emails_batch(urls: list[str], max_per_batch: int = 20) -> list[dict[str, Any]]:
    """
    Scrape multiple websites for emails.
    
    Args:
        urls: List of website URLs
        max_per_batch: Maximum number of sites to scrape (to limit time/requests)
    
    Returns list of results, one per URL.
    """
    results = []
    for url in urls[:max_per_batch]:
        if not url or not url.strip():
            results.append({"url": url, "email": "", "all_emails": [], "source": "", "error": "Empty URL"})
            continue
        try:
            result = scrape_email_from_website(url)
            result["url"] = url
            results.append(result)
        except Exception as e:
            results.append({"url": url, "email": "", "all_emails": [], "source": "", "error": str(e)})
    return results
