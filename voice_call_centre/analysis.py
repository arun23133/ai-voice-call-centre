"""Deterministic transcript text analysis.

This is lexicon/keyword analysis of *text that is supplied to it*. It is
not speech recognition, not a trained ML model, and makes no accuracy
claim; it exists so QA/sentiment/intent plumbing can be demonstrated and
tested end to end.
"""
import re

from .errors import ValidationError

_POSITIVE = {"good", "great", "excellent", "happy", "thanks", "thank",
             "perfect", "awesome", "satisfied", "helpful", "resolved",
             "love", "pleased", "wonderful", "fantastic"}
_NEGATIVE = {"bad", "terrible", "awful", "angry", "frustrated", "hate",
             "worst", "broken", "useless", "disappointed", "furious",
             "unacceptable", "rude", "slow", "fail", "failed", "problem"}
_PROFANITY = {"damn", "hell", "stupid", "idiot", "shut"}

_INTENTS = {
    "complaint": {"complaint", "complain", "angry", "terrible", "worst",
                  "unacceptable", "escalate"},
    "billing": {"bill", "billing", "charge", "charged", "invoice",
                "refund", "payment", "price", "cost"},
    "cancellation": {"cancel", "cancellation", "unsubscribe", "close",
                     "terminate"},
    "purchase": {"buy", "purchase", "order", "upgrade", "plan", "offer",
                 "discount"},
    "appointment": {"appointment", "schedule", "reschedule", "book",
                    "visit", "slot"},
    "support": {"help", "support", "broken", "error", "issue", "not",
                "working", "fix", "login"},
}

_QA_CHECKS = {
    "greeting": ("hello", "good morning", "good afternoon", "namaste",
                 "welcome"),
    "identity_or_purpose": ("calling from", "this is", "i am calling",
                            "on behalf"),
    "empathy": ("sorry", "understand", "apologise", "apologize",
                "i hear you"),
    "resolution_offered": ("i can help", "we will", "resolved", "fixed",
                           "solution", "i have"),
    "compliance_disclosure": ("recorded", "consent", "opt out",
                              "do not call", "privacy"),
    "closing": ("thank you", "thanks for", "goodbye", "have a great",
                "anything else"),
}


def _words(text):
    return re.findall(r"[a-z']+", text.lower())


def analyse_transcript(text):
    """Return sentiment, intent, QA score and talk-ratio for a transcript."""
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("transcript must be a non-empty string")
    if len(text) > 20000:
        raise ValidationError("transcript exceeds 20000 characters")
    words = _words(text)
    word_set = set(words)
    pos = sum(1 for w in words if w in _POSITIVE)
    neg = sum(1 for w in words if w in _NEGATIVE)
    total = pos + neg
    score = round((pos - neg) / total, 4) if total else 0.0
    label = "positive" if score > 0.2 else "negative" if score < -0.2 \
        else "neutral"

    intent_scores = {name: len(word_set & keys)
                     for name, keys in _INTENTS.items()}
    best = max(intent_scores.values())
    intent = "general" if best == 0 else sorted(
        name for name, s in intent_scores.items() if s == best)[0]

    lowered = text.lower()
    qa_checks = {name: any(phrase in lowered for phrase in phrases)
                 for name, phrases in _QA_CHECKS.items()}
    qa_score = round(100 * sum(qa_checks.values()) / len(qa_checks))
    flags = []
    if word_set & _PROFANITY:
        flags.append("profanity_detected")
    if not qa_checks["compliance_disclosure"]:
        flags.append("missing_compliance_disclosure")
    if label == "negative":
        flags.append("negative_sentiment")

    agent_words = customer_words = 0
    for line in text.splitlines():
        low = line.strip().lower()
        if low.startswith(("agent:", "ai:")):
            agent_words += len(_words(line.split(":", 1)[1]))
        elif low.startswith(("customer:", "caller:")):
            customer_words += len(_words(line.split(":", 1)[1]))
    spoken = agent_words + customer_words
    talk_ratio = round(agent_words / spoken, 4) if spoken else None
    if talk_ratio is not None and talk_ratio > 0.75:
        flags.append("agent_talk_ratio_high")

    return {
        "sentiment": label,
        "sentiment_score": score,
        "positive_hits": pos,
        "negative_hits": neg,
        "intent": intent,
        "intent_scores": intent_scores,
        "qa_score": qa_score,
        "qa_checks": qa_checks,
        "flags": flags,
        "word_count": len(words),
        "agent_talk_ratio": talk_ratio,
        "method": "lexicon/keyword text analysis (not ASR, not trained ML)",
    }
