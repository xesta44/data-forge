"""
processor.py — AI processing logic for DataForge
Supports OpenAI API with local fallback for demos.
"""
import os
import json
import re
import random
from typing import Any

try:
    from openai import OpenAI
    _openai_available = True
except ImportError:
    _openai_available = False

TEMPLATES = {
    "sentiment": {
        "name": "Sentiment Analysis",
        "description": "Classify text as positive, negative, or neutral with topic extraction",
        "input_hint": "text or review column",
        "system_prompt": (
            "You are a sentiment analysis engine. For each input text, return a JSON object with:\n"
            "- sentiment: 'positive', 'negative', or 'neutral'\n"
            "- confidence: float 0-1\n"
            "- topics: array of up to 3 topic strings\n"
            "- summary: one-sentence summary\n"
            "Return ONLY the JSON object, no other text."
        ),
    },
    "product_attributes": {
        "name": "Product Attribute Extraction",
        "description": "Extract structured attributes from product descriptions",
        "input_hint": "product description column",
        "system_prompt": (
            "You are a product data extraction engine. For each product description, return a JSON object with:\n"
            "- name: product name (string)\n"
            "- price: extracted price (string or null)\n"
            "- color: color(s) (array of strings)\n"
            "- material: material(s) (array of strings)\n"
            "- size: size info (string or null)\n"
            "- brand: brand name (string or null)\n"
            "- category: product category (string)\n"
            "Return ONLY the JSON object, no other text."
        ),
    },
    "entity_extraction": {
        "name": "Entity Extraction",
        "description": "Extract people, organizations, locations, and dates from text",
        "input_hint": "text or document column",
        "system_prompt": (
            "You are a named entity recognition engine. For each input text, return a JSON object with:\n"
            "- persons: array of person names\n"
            "- organizations: array of org names\n"
            "- locations: array of location names\n"
            "- dates: array of date strings\n"
            "- monetary: array of monetary values\n"
            "Return ONLY the JSON object, no other text."
        ),
    },
    "classification": {
        "name": "Data Classification",
        "description": "Categorize support tickets by urgency and department",
        "input_hint": "ticket or message column",
        "system_prompt": (
            "You are a support ticket classification engine. For each ticket, return a JSON object with:\n"
            "- urgency: 'critical', 'high', 'medium', or 'low'\n"
            "- department: 'technical', 'billing', 'sales', 'general', or 'other'\n"
            "- intent: brief description of what the customer wants\n"
            "- suggested_action: recommended next step\n"
            "Return ONLY the JSON object, no other text."
        ),
    },
}


# ── Local fallback (no OpenAI key) ────────────────────────────────────────────

def _local_sentiment(text: str) -> dict:
    positive_words = ["good", "great", "excellent", "amazing", "love", "best", "perfect", "happy", "awesome"]
    negative_words = ["bad", "terrible", "awful", "hate", "worst", "broken", "poor", "disappointed"]
    text_lower = text.lower()
    pos = sum(1 for w in positive_words if w in text_lower)
    neg = sum(1 for w in negative_words if w in text_lower)
    if pos > neg:
        sentiment, confidence = "positive", round(0.6 + min(pos * 0.08, 0.35), 2)
    elif neg > pos:
        sentiment, confidence = "negative", round(0.6 + min(neg * 0.08, 0.35), 2)
    else:
        sentiment, confidence = "neutral", round(0.5 + random.uniform(0, 0.15), 2)
    words = [w for w in text.split() if len(w) > 4]
    topics = list(set(words[:3])) if words else ["general"]
    return {
        "sentiment": sentiment,
        "confidence": confidence,
        "topics": topics[:3],
        "summary": text[:80] + ("..." if len(text) > 80 else ""),
    }


def _local_product(text: str) -> dict:
    price_match = re.search(r'[\$€£]\s?[\d,]+\.?\d*', text)
    colors = [c for c in ["red", "blue", "green", "black", "white", "grey", "silver", "gold"] if c in text.lower()]
    materials = [m for m in ["cotton", "leather", "metal", "wood", "plastic", "glass", "steel"] if m in text.lower()]
    size_match = re.search(r'\b(XS|S|M|L|XL|XXL|\d+\s?cm|\d+\s?mm|\d+\s?inch)\b', text, re.I)
    return {
        "name": text.split('.')[0][:60],
        "price": price_match.group(0) if price_match else None,
        "color": colors or ["unknown"],
        "material": materials or ["unknown"],
        "size": size_match.group(0) if size_match else None,
        "brand": None,
        "category": "General Product",
    }


def _local_entities(text: str) -> dict:
    words = text.split()
    capitalized = [w.strip('.,;:') for w in words if w and w[0].isupper() and len(w) > 1]
    date_pattern = re.findall(r'\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d+', text)
    money_pattern = re.findall(r'[\$€£]\s?[\d,]+\.?\d*', text)
    return {
        "persons": capitalized[:3],
        "organizations": [],
        "locations": [],
        "dates": date_pattern[:3],
        "monetary": money_pattern[:3],
    }


def _local_classification(text: str) -> dict:
    text_lower = text.lower()
    critical_kw = ["urgent", "broken", "crash", "down", "emergency", "asap", "cannot access"]
    high_kw = ["error", "fail", "not working", "issue", "problem", "help"]
    billing_kw = ["invoice", "charge", "payment", "refund", "billing", "subscription"]
    tech_kw = ["bug", "error", "crash", "api", "login", "password", "install"]
    sales_kw = ["price", "discount", "upgrade", "plan", "purchase", "buy"]

    if any(k in text_lower for k in critical_kw):
        urgency = "critical"
    elif any(k in text_lower for k in high_kw):
        urgency = "high"
    elif len(text) > 200:
        urgency = "medium"
    else:
        urgency = "low"

    if any(k in text_lower for k in billing_kw):
        dept = "billing"
    elif any(k in text_lower for k in tech_kw):
        dept = "technical"
    elif any(k in text_lower for k in sales_kw):
        dept = "sales"
    else:
        dept = "general"

    return {
        "urgency": urgency,
        "department": dept,
        "intent": f"Customer inquiry about {dept} matter",
        "suggested_action": "Route to " + dept + " team for review",
    }


_LOCAL_HANDLERS = {
    "sentiment": _local_sentiment,
    "product_attributes": _local_product,
    "entity_extraction": _local_entities,
    "classification": _local_classification,
}


# ── Main processor ─────────────────────────────────────────────────────────────

class DataProcessor:
    def __init__(self):
        self.api_key = os.getenv("OPENAI_API_KEY", "")
        self.use_ai = bool(self.api_key and _openai_available)
        self.client = OpenAI(api_key=self.api_key) if self.use_ai else None
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    def _ai_process(self, text: str, template_key: str) -> dict:
        tpl = TEMPLATES[template_key]
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": tpl["system_prompt"]},
                {"role": "user", "content": text[:2000]},
            ],
            temperature=0.1,
            max_tokens=400,
        )
        raw = response.choices[0].message.content.strip()
        return json.loads(raw)

    def process_item(self, text: str, template_key: str) -> dict:
        if not text or not text.strip():
            return {"error": "empty input"}
        try:
            if self.use_ai:
                return self._ai_process(text, template_key)
            return _LOCAL_HANDLERS[template_key](text)
        except json.JSONDecodeError:
            return _LOCAL_HANDLERS[template_key](text)
        except Exception as e:
            return {"error": str(e)}

    def process_batch(self, items: list[str], template_key: str,
                      progress_cb=None) -> list[dict]:
        results = []
        for i, item in enumerate(items):
            result = self.process_item(str(item), template_key)
            results.append({"input": str(item)[:200], "output": result})
            if progress_cb:
                progress_cb(i + 1)
        return results
