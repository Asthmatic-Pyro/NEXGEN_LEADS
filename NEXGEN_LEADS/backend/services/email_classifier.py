"""AI-powered email classification service for identifying outreach-related emails."""

import json
import re
from typing import Any

from backend import config as cfg


# Keywords that indicate outreach-related emails
OUTREACH_KEYWORDS = [
    # Company/service mentions
    "nexgentics", "it support", "managed services", "msp",
    "cybersecurity", "it security", "tech support", "computer support",
    # Common outreach response patterns
    "your email", "your message", "received your", "got your",
    "reaching out", "following up", "per your", "regarding your",
    # Business response indicators
    "interested", "not interested", "remove me", "unsubscribe",
    "stop emailing", "no thank you", "thanks but", "we already have",
    "currently working with", "under contract", "budget",
    # Meeting/call related
    "schedule a call", "set up a meeting", "calendar", "available",
    "let's talk", "give me a call", "phone number",
    # Church/school specific (target audience)
    "church", "parish", "ministry", "congregation", "school", "academy",
    "principal", "pastor", "administrator", "office manager",
]

# Keywords that indicate important/urgent emails
IMPORTANT_KEYWORDS = [
    "urgent", "asap", "immediately", "right away", "emergency",
    "interested", "yes", "let's talk", "call me", "schedule",
    "budget approved", "ready to", "want to learn more",
    "can you help", "need help", "issue with", "problem",
]

# Keywords that indicate spam or non-outreach
SPAM_KEYWORDS = [
    "unsubscribe", "marketing", "newsletter", "promotional",
    "account verification", "password reset", "shipping notification",
    "order confirmation", "tracking number", "delivery",
    "linkedin", "facebook", "twitter", "social media",
    "webinar", "free trial", "discount", "coupon", "sale",
    "noreply", "no-reply", "donotreply", "automated",
]


def _keyword_score(text: str, keywords: list[str]) -> float:
    """Calculate a score based on keyword matches."""
    text_lower = text.lower()
    matches = sum(1 for kw in keywords if kw in text_lower)
    return min(1.0, matches / 3)  # Cap at 1.0, normalize by 3 matches


def classify_email_basic(email_data: dict[str, Any], leads: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Basic rule-based email classification (no AI).
    
    Returns classification with:
    - is_outreach_related: bool - Is this email related to our outreach?
    - importance: str - "high", "medium", "low"
    - classification: str - "interested", "not_interested", "question", "bounce", "spam", "unknown"
    - confidence: float - 0.0 to 1.0
    - reason: str - Explanation for the classification
    """
    from_email = (email_data.get("from_email") or "").lower()
    subject = (email_data.get("subject") or "").lower()
    snippet = (email_data.get("snippet") or "").lower()
    full_text = f"{subject} {snippet}"
    matched_lead = email_data.get("matched_lead")
    
    # Initialize result
    result = {
        "is_outreach_related": False,
        "importance": "low",
        "classification": "unknown",
        "confidence": 0.0,
        "reason": "",
    }
    
    # Check for spam indicators first
    spam_score = _keyword_score(full_text, SPAM_KEYWORDS)
    if spam_score > 0.5 or "noreply" in from_email or "no-reply" in from_email:
        result["classification"] = "spam"
        result["confidence"] = spam_score
        result["reason"] = "Automated/marketing email detected"
        return result
    
    # Check if matched to a lead (strongest indicator)
    if matched_lead:
        result["is_outreach_related"] = True
        result["confidence"] = 0.9
        result["reason"] = f"Email from known lead: {matched_lead.get('Company', '')}"
    else:
        # Check outreach keywords
        outreach_score = _keyword_score(full_text, OUTREACH_KEYWORDS)
        if outreach_score > 0.3:
            result["is_outreach_related"] = True
            result["confidence"] = outreach_score
            result["reason"] = "Contains outreach-related keywords"
        else:
            # Check if sender email matches any lead
            for lead in leads:
                lead_email = (lead.get("Email") or "").lower()
                if lead_email and lead_email == from_email:
                    result["is_outreach_related"] = True
                    result["confidence"] = 0.85
                    result["reason"] = f"Email matches lead: {lead.get('Company', '')}"
                    break
    
    # Classify the response type
    if result["is_outreach_related"]:
        # Check for interest signals
        interest_patterns = [
            r"\byes\b", r"\binterested\b", r"\blet'?s talk\b", r"\bcall me\b",
            r"\bschedule\b", r"\bmeeting\b", r"\bavailable\b", r"\bwant to\b",
            r"\btell me more\b", r"\blearn more\b",
        ]
        not_interested_patterns = [
            r"\bnot interested\b", r"\bno thanks?\b", r"\bremove\b",
            r"\bunsubscribe\b", r"\bstop\b", r"\balready have\b",
            r"\bunder contract\b", r"\bno budget\b",
        ]
        question_patterns = [
            r"\bwhat\b.*\?", r"\bhow\b.*\?", r"\bwhen\b.*\?", r"\bwhere\b.*\?",
            r"\bcan you\b.*\?", r"\bdo you\b.*\?", r"\bcould you\b.*\?",
        ]
        bounce_patterns = [
            r"delivery.*failed", r"undeliverable", r"bounce", r"rejected",
            r"mailbox.*full", r"user.*unknown", r"address.*not found",
        ]
        
        # Check patterns
        for pattern in interest_patterns:
            if re.search(pattern, full_text, re.IGNORECASE):
                result["classification"] = "interested"
                result["importance"] = "high"
                result["reason"] = "Shows interest in our services"
                break
        
        if result["classification"] == "unknown":
            for pattern in not_interested_patterns:
                if re.search(pattern, full_text, re.IGNORECASE):
                    result["classification"] = "not_interested"
                    result["importance"] = "low"
                    result["reason"] = "Declined or requested removal"
                    break
        
        if result["classification"] == "unknown":
            for pattern in bounce_patterns:
                if re.search(pattern, full_text, re.IGNORECASE):
                    result["classification"] = "bounce"
                    result["importance"] = "medium"
                    result["reason"] = "Email delivery failed"
                    break
        
        if result["classification"] == "unknown":
            for pattern in question_patterns:
                if re.search(pattern, full_text, re.IGNORECASE):
                    result["classification"] = "question"
                    result["importance"] = "high"
                    result["reason"] = "Has questions about our services"
                    break
        
        if result["classification"] == "unknown":
            result["classification"] = "reply"
            result["importance"] = "medium"
            result["reason"] = "General reply to outreach"
    
    # Check importance based on keywords
    importance_score = _keyword_score(full_text, IMPORTANT_KEYWORDS)
    if importance_score > 0.5:
        result["importance"] = "high"
    elif importance_score > 0.2:
        result["importance"] = "medium"
    
    return result


async def classify_email_ai(email_data: dict[str, Any], leads: list[dict[str, Any]]) -> dict[str, Any]:
    """
    AI-powered email classification using OpenAI.
    Falls back to basic classification if OpenAI is not configured.
    """
    # First, do basic classification
    basic_result = classify_email_basic(email_data, leads)
    
    # If no OpenAI key, return basic result
    if not cfg.OPENAI_API_KEY:
        basic_result["ai_used"] = False
        return basic_result
    
    try:
        import openai
        client = openai.OpenAI(api_key=cfg.OPENAI_API_KEY)
        
        from_email = email_data.get("from_email", "")
        from_name = email_data.get("from_name", "")
        subject = email_data.get("subject", "")
        snippet = email_data.get("snippet", "")
        matched_lead = email_data.get("matched_lead")
        
        # Build context about our business
        context = """You are classifying emails for a B2B IT services company (Nexgentics) that does cold outreach to churches and schools in Ohio. The company offers managed IT services, cybersecurity, and tech support.

We need to identify:
1. Is this email a reply to our outreach campaign? (vs. spam, newsletters, unrelated emails)
2. How important is it? (high = needs immediate attention, medium = should review soon, low = can wait)
3. What type of response is it?

Response types:
- interested: Shows interest in our services, wants to talk
- question: Has questions about our services
- not_interested: Declined or asked to be removed
- bounce: Email delivery failed
- spam: Marketing/automated email not related to our outreach
- other: General reply or unclear"""

        matched_info = ""
        if matched_lead:
            matched_info = f"\nThis email is from a known lead: {matched_lead.get('Company', '')} ({matched_lead.get('Email', '')})"
        
        prompt = f"""{context}

Email to classify:
From: {from_name} <{from_email}>
Subject: {subject}
Body preview: {snippet}
{matched_info}

Respond ONLY with a JSON object (no markdown, no explanation):
{{"is_outreach_related": true/false, "importance": "high"/"medium"/"low", "classification": "interested"/"question"/"not_interested"/"bounce"/"spam"/"other", "reason": "brief explanation"}}"""

        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=150,
        )
        
        response_text = response.choices[0].message.content.strip()
        
        # Parse JSON response
        # Handle potential markdown code blocks
        if response_text.startswith("```"):
            response_text = re.sub(r"```(?:json)?\n?", "", response_text)
            response_text = response_text.strip()
        
        ai_result = json.loads(response_text)
        
        return {
            "is_outreach_related": ai_result.get("is_outreach_related", basic_result["is_outreach_related"]),
            "importance": ai_result.get("importance", basic_result["importance"]),
            "classification": ai_result.get("classification", basic_result["classification"]),
            "confidence": 0.9,  # AI classification is high confidence
            "reason": ai_result.get("reason", basic_result["reason"]),
            "ai_used": True,
        }
        
    except Exception as e:
        # Fall back to basic classification on any error
        basic_result["ai_used"] = False
        basic_result["ai_error"] = str(e)
        return basic_result


def classify_emails_batch(emails: list[dict[str, Any]], leads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Classify a batch of emails using basic classification.
    For async AI classification, use classify_emails_batch_ai instead.
    """
    results = []
    for email in emails:
        classification = classify_email_basic(email, leads)
        email_with_class = {**email, "classification": classification}
        results.append(email_with_class)
    return results


async def classify_emails_batch_ai(emails: list[dict[str, Any]], leads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Classify a batch of emails using AI classification.
    """
    results = []
    for email in emails:
        classification = await classify_email_ai(email, leads)
        email_with_class = {**email, "classification": classification}
        results.append(email_with_class)
    return results


def filter_outreach_emails(classified_emails: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filter to only show outreach-related emails."""
    return [e for e in classified_emails if e.get("classification", {}).get("is_outreach_related", False)]


def get_important_emails(classified_emails: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Get emails marked as high importance."""
    return [
        e for e in classified_emails 
        if e.get("classification", {}).get("importance") == "high"
        and e.get("classification", {}).get("is_outreach_related", False)
    ]


def get_inbox_summary(classified_emails: list[dict[str, Any]]) -> dict[str, Any]:
    """Get a summary of the inbox for notifications."""
    outreach_emails = filter_outreach_emails(classified_emails)
    important_emails = get_important_emails(classified_emails)
    
    # Count by classification
    by_classification = {}
    for email in outreach_emails:
        cls = email.get("classification", {}).get("classification", "unknown")
        by_classification[cls] = by_classification.get(cls, 0) + 1
    
    return {
        "total_emails": len(classified_emails),
        "outreach_related": len(outreach_emails),
        "important_count": len(important_emails),
        "interested_count": by_classification.get("interested", 0),
        "question_count": by_classification.get("question", 0),
        "not_interested_count": by_classification.get("not_interested", 0),
        "needs_attention": len(important_emails) > 0,
        "important_emails": important_emails[:5],  # Top 5 important emails
        "by_classification": by_classification,
    }
