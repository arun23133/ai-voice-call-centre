"""AI voice call-centre platform service.

Campaigns, a priority call queue with skill/capacity agent routing, a
call lifecycle, compliance gates (do-not-call list, consent, calling
hours), transcript text analysis, recording *metadata* and analytics.

Honest scope: there is no telephony, no SIP/PSTN trunk, no TTS/ASR and
no real audio anywhere in this module. Calls are simulated records and
are labelled ``simulated: true``; transcripts are text supplied by the
caller (or generated from fixed demo templates by ``simulate_call``).
"""
import hashlib
import math
import re
from copy import deepcopy
from datetime import datetime, timezone

from .analysis import analyse_transcript
from .errors import ConflictError, NotFoundError, ValidationError
from .store import JsonStore

DIRECTIONS = ("outbound", "inbound")
AGENT_STATUSES = ("available", "busy", "offline")
OUTCOMES = ("connected", "no_answer", "busy", "voicemail", "failed")
_PHONE_RE = re.compile(r"^\+?[0-9][0-9 \-]{5,18}[0-9]$")

_SIM_TEMPLATES = [
    ("connected", 214,
     "Agent: Hello, this is the demo team calling from Example Co. "
     "This call may be recorded with your consent.\n"
     "Customer: Thank you, that is great, I am happy with the offer.\n"
     "Agent: I can help you upgrade the plan today. Anything else?\n"
     "Customer: No, perfect, thanks for your help."),
    ("connected", 342,
     "Agent: Good morning, I am calling from Example Co about your bill. "
     "This call may be recorded.\n"
     "Customer: I was charged twice, this is a problem and I am frustrated.\n"
     "Agent: I am sorry, I understand. We will refund the extra charge.\n"
     "Customer: Thank you, that resolved it."),
    ("no_answer", 0, ""),
    ("busy", 0, ""),
    ("voicemail", 28,
     "Agent: Hello, this is Example Co calling from our demo desk. "
     "Please call us back. Thank you."),
    ("connected", 158,
     "Agent: Namaste, welcome to Example Co support. "
     "This call may be recorded with consent.\n"
     "Customer: My login is not working, please help fix the error.\n"
     "Agent: I can help, I have reset it. Anything else?\n"
     "Customer: Great, it is resolved, thank you."),
]


def _now():
    return datetime.now(timezone.utc).isoformat()


def _text(value, field, max_len=200, required=True):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} must be a non-empty string")
    value = value.strip()
    if len(value) > max_len:
        raise ValidationError(f"{field} exceeds {max_len} characters")
    return value


def _int(value, field, lo, hi, default=None):
    if value is None and default is not None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer")
    if not lo <= value <= hi:
        raise ValidationError(f"{field} must be between {lo} and {hi}")
    return value


def _number(value, field, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{field} must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValidationError(f"{field} must be finite (no NaN/infinity)")
    if not lo <= value <= hi:
        raise ValidationError(f"{field} must be between {lo} and {hi}")
    return float(value)


def _bool(value, field, default=False):
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValidationError(f"{field} must be a boolean")
    return value


def _str_list(value, field, max_items=20):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > max_items:
        raise ValidationError(f"{field} must be a list of at most {max_items}")
    return [_text(v, field, 60) for v in value]


def _phone(value):
    value = _text(value, "phone", 25)
    if not _PHONE_RE.match(value):
        raise ValidationError("phone must be 7-20 digits, optionally +-prefixed")
    return value


class CallCentreService:
    def __init__(self, store=None):
        self.store = store or JsonStore()

    # -- internals -----------------------------------------------------
    def _next_id(self, kind, prefix):
        counters = self.store.data["counters"]
        counters[kind] = int(counters.get(kind, 0)) + 1
        return f"{prefix}-{counters[kind]:04d}"

    def _get(self, collection, item_id, label):
        item_id = _text(item_id, f"{label}_id", 80)
        item = self.store.data[collection].get(item_id)
        if item is None:
            raise NotFoundError(f"{label} {item_id!r} not found")
        return item

    # -- campaigns / agents / contacts ---------------------------------
    def create_campaign(self, payload):
        if not isinstance(payload, dict):
            raise ValidationError("campaign payload must be a JSON object")
        direction = payload.get("direction", "outbound")
        if direction not in DIRECTIONS:
            raise ValidationError(f"direction must be one of {DIRECTIONS}")
        start = _int(payload.get("calling_start_hour"), "calling_start_hour",
                     0, 23, default=9)
        end = _int(payload.get("calling_end_hour"), "calling_end_hour",
                   1, 24, default=21)
        if start >= end:
            raise ValidationError(
                "calling_start_hour must be before calling_end_hour")
        with self.store.lock:
            cid = self._next_id("campaign", "camp")
            campaign = {
                "id": cid,
                "name": _text(payload.get("name"), "name"),
                "direction": direction,
                "script": _text(payload.get("script"), "script", 2000,
                                required=False) or "",
                "required_skill": _text(payload.get("required_skill"),
                                        "required_skill", 60,
                                        required=False),
                "calling_start_hour": start,
                "calling_end_hour": end,
                "max_attempts": _int(payload.get("max_attempts"),
                                     "max_attempts", 1, 10, default=3),
                "priority": _int(payload.get("priority"), "priority",
                                 1, 10, default=5),
                "status": "active",
                "created_at": _now(),
            }
            self.store.data["campaigns"][cid] = campaign
            self.store.save()
            return deepcopy(campaign)

    def list_campaigns(self):
        with self.store.lock:
            return deepcopy(list(self.store.data["campaigns"].values()))

    def get_campaign(self, campaign_id):
        with self.store.lock:
            return deepcopy(self._get("campaigns", campaign_id, "campaign"))

    def set_campaign_status(self, campaign_id, status):
        if status not in ("active", "paused", "completed"):
            raise ValidationError("status must be active, paused or completed")
        with self.store.lock:
            campaign = self._get("campaigns", campaign_id, "campaign")
            campaign["status"] = status
            self.store.save()
            return deepcopy(campaign)

    def create_agent(self, payload):
        if not isinstance(payload, dict):
            raise ValidationError("agent payload must be a JSON object")
        status = payload.get("status", "available")
        if status not in AGENT_STATUSES:
            raise ValidationError(f"status must be one of {AGENT_STATUSES}")
        kind = payload.get("kind", "ai")
        if kind not in ("ai", "human"):
            raise ValidationError("kind must be 'ai' or 'human'")
        with self.store.lock:
            aid = self._next_id("agent", "agent")
            agent = {
                "id": aid,
                "name": _text(payload.get("name"), "name"),
                "kind": kind,
                "skills": _str_list(payload.get("skills"), "skills"),
                "languages": _str_list(payload.get("languages"), "languages")
                or ["en"],
                "capacity": _int(payload.get("capacity"), "capacity",
                                 1, 50, default=1),
                "status": status,
                "created_at": _now(),
            }
            self.store.data["agents"][aid] = agent
            self.store.save()
            return deepcopy(agent)

    def list_agents(self):
        with self.store.lock:
            agents = deepcopy(list(self.store.data["agents"].values()))
            for agent in agents:
                agent["active_calls"] = self._active_calls(agent["id"])
            return agents

    def set_agent_status(self, agent_id, status):
        if status not in AGENT_STATUSES:
            raise ValidationError(f"status must be one of {AGENT_STATUSES}")
        with self.store.lock:
            agent = self._get("agents", agent_id, "agent")
            agent["status"] = status
            self.store.save()
            return deepcopy(agent)

    def add_contact(self, payload):
        if not isinstance(payload, dict):
            raise ValidationError("contact payload must be a JSON object")
        phone = _phone(payload.get("phone"))
        with self.store.lock:
            for existing in self.store.data["contacts"].values():
                if existing["phone"] == phone:
                    raise ConflictError(
                        f"contact with phone {phone} already exists")
            cid = self._next_id("contact", "contact")
            contact = {
                "id": cid,
                "name": _text(payload.get("name"), "name"),
                "phone": phone,
                "consent": _bool(payload.get("consent"), "consent"),
                "tags": _str_list(payload.get("tags"), "tags"),
                "created_at": _now(),
            }
            self.store.data["contacts"][cid] = contact
            self.store.save()
            return deepcopy(contact)

    def list_contacts(self):
        with self.store.lock:
            return deepcopy(list(self.store.data["contacts"].values()))

    # -- compliance -----------------------------------------------------
    def add_dnd(self, phone, reason=None):
        phone = _phone(phone)
        with self.store.lock:
            entry = {"phone": phone,
                     "reason": _text(reason, "reason", 200, required=False)
                     or "requested",
                     "added_at": _now()}
            self.store.data["dnd"][phone] = entry
            self.store.save()
            return deepcopy(entry)

    def remove_dnd(self, phone):
        phone = _phone(phone)
        with self.store.lock:
            if phone not in self.store.data["dnd"]:
                raise NotFoundError(f"phone {phone} is not on the DND list")
            del self.store.data["dnd"][phone]
            self.store.save()
            return {"phone": phone, "removed": True}

    def list_dnd(self):
        with self.store.lock:
            return deepcopy(list(self.store.data["dnd"].values()))

    def check_compliance(self, campaign_id, contact_id, hour=None):
        """Gate an outbound attempt: DND, consent and calling hours."""
        hour = _int(hour, "hour", 0, 23,
                    default=datetime.now(timezone.utc).hour)
        with self.store.lock:
            campaign = self._get("campaigns", campaign_id, "campaign")
            contact = self._get("contacts", contact_id, "contact")
            reasons = []
            if contact["phone"] in self.store.data["dnd"]:
                reasons.append("on_do_not_call_list")
            if campaign["direction"] == "outbound" and not contact["consent"]:
                reasons.append("no_consent_for_outbound")
            if not campaign["calling_start_hour"] <= hour \
                    < campaign["calling_end_hour"]:
                reasons.append("outside_calling_hours")
            if campaign["status"] != "active":
                reasons.append("campaign_not_active")
            return {"allowed": not reasons, "reasons": reasons,
                    "campaign_id": campaign_id, "contact_id": contact_id,
                    "hour_checked": hour}

    # -- queue, routing, lifecycle --------------------------------------
    def enqueue_call(self, payload):
        if not isinstance(payload, dict):
            raise ValidationError("call payload must be a JSON object")
        campaign_id = _text(payload.get("campaign_id"), "campaign_id", 80)
        contact_id = _text(payload.get("contact_id"), "contact_id", 80)
        hour = payload.get("hour")
        with self.store.lock:
            campaign = self._get("campaigns", campaign_id, "campaign")
            contact = self._get("contacts", contact_id, "contact")
            attempts = sum(
                1 for c in self.store.data["calls"].values()
                if c["campaign_id"] == campaign_id
                and c["contact_id"] == contact_id
                and c["status"] != "blocked_compliance")
            if attempts >= campaign["max_attempts"]:
                raise ConflictError(
                    f"max_attempts ({campaign['max_attempts']}) reached for "
                    "this contact in this campaign")
            compliance = self.check_compliance(campaign_id, contact_id, hour)
            call_id = self._next_id("call", "call")
            call = {
                "id": call_id,
                "campaign_id": campaign_id,
                "contact_id": contact_id,
                "contact_name": contact["name"],
                "phone": contact["phone"],
                "direction": campaign["direction"],
                "priority": _int(payload.get("priority"), "priority", 1, 10,
                                 default=campaign["priority"]),
                "status": "queued" if compliance["allowed"]
                else "blocked_compliance",
                "compliance_reasons": compliance["reasons"],
                "agent_id": None,
                "outcome": None,
                "duration_sec": None,
                "transcript": None,
                "analysis": None,
                "csat": None,
                "simulated": True,
                "created_at": _now(),
                "completed_at": None,
            }
            self.store.data["calls"][call_id] = call
            self.store.save()
            return deepcopy(call)

    def _active_calls(self, agent_id):
        return sum(1 for c in self.store.data["calls"].values()
                   if c["agent_id"] == agent_id
                   and c["status"] in ("ringing", "in_progress"))

    def route_next(self, agent_id=None):
        """Assign the highest-priority queued call to a suitable agent.

        Routing honours campaign required_skill and per-agent capacity;
        an explicit agent_id restricts routing to that agent.
        """
        with self.store.lock:
            queued = [c for c in self.store.data["calls"].values()
                      if c["status"] == "queued"]
            queued.sort(key=lambda c: (-c["priority"], c["created_at"],
                                       c["id"]))
            if not queued:
                return {"assigned": None, "reason": "queue_empty"}
            agents = list(self.store.data["agents"].values())
            if agent_id is not None:
                agents = [self._get("agents", agent_id, "agent")]
            for call in queued:
                campaign = self.store.data["campaigns"][call["campaign_id"]]
                skill = campaign.get("required_skill")
                candidates = [
                    a for a in agents
                    if a["status"] == "available"
                    and self._active_calls(a["id"]) < a["capacity"]
                    and (not skill or skill in a["skills"])]
                if not candidates:
                    continue
                candidates.sort(key=lambda a: (self._active_calls(a["id"]),
                                               a["id"]))
                agent = candidates[0]
                call["agent_id"] = agent["id"]
                call["status"] = "ringing"
                self.store.save()
                return {"assigned": deepcopy(call), "agent_id": agent["id"],
                        "reason": "routed"}
            return {"assigned": None,
                    "reason": "no_available_agent_with_required_skill_or_capacity",
                    "queued": len(queued)}

    def start_call(self, call_id):
        with self.store.lock:
            call = self._get("calls", call_id, "call")
            if call["status"] != "ringing":
                raise ConflictError(
                    f"call is {call['status']}, only ringing calls can start")
            call["status"] = "in_progress"
            self.store.save()
            return deepcopy(call)

    def complete_call(self, call_id, payload=None):
        payload = payload or {}
        if not isinstance(payload, dict):
            raise ValidationError("completion payload must be a JSON object")
        outcome = payload.get("outcome", "connected")
        if outcome not in OUTCOMES:
            raise ValidationError(f"outcome must be one of {OUTCOMES}")
        duration = _int(payload.get("duration_sec"), "duration_sec",
                        0, 86400, default=0)
        transcript = payload.get("transcript")
        if transcript is not None:
            transcript = _text(transcript, "transcript", 20000)
        csat = payload.get("csat")
        if csat is not None:
            csat = _number(csat, "csat", 1, 5)
        with self.store.lock:
            call = self._get("calls", call_id, "call")
            if call["status"] not in ("ringing", "in_progress"):
                raise ConflictError(
                    f"call is {call['status']}; only ringing/in_progress "
                    "calls can complete")
            call["outcome"] = outcome
            call["duration_sec"] = duration if outcome == "connected" \
                else min(duration, 120)
            call["transcript"] = transcript
            call["analysis"] = analyse_transcript(transcript) \
                if transcript else None
            call["csat"] = csat
            call["status"] = "completed" if outcome == "connected" \
                else "failed" if outcome == "failed" else "completed"
            call["completed_at"] = _now()
            recording = None
            if outcome in ("connected", "voicemail"):
                rid = self._next_id("recording", "rec")
                recording = {
                    "id": rid,
                    "call_id": call["id"],
                    "duration_sec": call["duration_sec"],
                    "format": "simulated-metadata-only (no audio exists)",
                    "storage_uri": f"demo://recordings/{rid}",
                    "has_transcript": bool(transcript),
                    "consent_recorded": bool(
                        self.store.data["contacts"]
                        .get(call["contact_id"], {}).get("consent")),
                    "retention_days": 90,
                    "created_at": _now(),
                }
                self.store.data["recordings"][rid] = recording
            self.store.save()
            result = deepcopy(call)
            result["recording"] = deepcopy(recording)
            return result

    def simulate_call(self, call_id):
        """Run a queued/ringing call to completion deterministically.

        The outcome is derived from a hash of the call id so demos and
        tests are reproducible. This is a simulation, not a phone call.
        """
        with self.store.lock:
            call = self._get("calls", call_id, "call")
            if call["status"] == "queued":
                campaign = self.store.data["campaigns"][call["campaign_id"]]
                skill = campaign.get("required_skill")
                candidates = [
                    a for a in self.store.data["agents"].values()
                    if a["status"] == "available"
                    and self._active_calls(a["id"]) < a["capacity"]
                    and (not skill or skill in a["skills"])]
                if not candidates:
                    raise ConflictError(
                        "call could not be routed to an available agent")
                candidates.sort(key=lambda a: (self._active_calls(a["id"]),
                                               a["id"]))
                call["agent_id"] = candidates[0]["id"]
                call["status"] = "ringing"
                self.store.save()
            if call["status"] == "ringing":
                self.start_call(call_id)
            elif call["status"] != "in_progress":
                raise ConflictError(
                    f"call is {call['status']} and cannot be simulated")
            digest = hashlib.sha256(call_id.encode()).digest()
            outcome, duration, transcript = _SIM_TEMPLATES[
                digest[0] % len(_SIM_TEMPLATES)]
            return self.complete_call(call_id, {
                "outcome": outcome, "duration_sec": duration,
                "transcript": transcript or None})

    def list_calls(self, status=None, campaign_id=None):
        with self.store.lock:
            calls = list(self.store.data["calls"].values())
            if status is not None:
                calls = [c for c in calls if c["status"] == status]
            if campaign_id is not None:
                calls = [c for c in calls if c["campaign_id"] == campaign_id]
            calls.sort(key=lambda c: c["id"])
            return deepcopy(calls)

    def get_call(self, call_id):
        with self.store.lock:
            return deepcopy(self._get("calls", call_id, "call"))

    def list_recordings(self):
        with self.store.lock:
            return deepcopy(list(self.store.data["recordings"].values()))

    # -- analytics --------------------------------------------------------
    def analytics(self):
        with self.store.lock:
            calls = list(self.store.data["calls"].values())
            attempted = [c for c in calls if c["outcome"] is not None]
            connected = [c for c in attempted if c["outcome"] == "connected"]
            analysed = [c for c in calls if c["analysis"]]
            csat_values = [c["csat"] for c in calls if c["csat"] is not None]
            # CSAT proxy: sentiment mapped to 1-5 when no explicit CSAT.
            proxy_values = [3 + 2 * c["analysis"]["sentiment_score"]
                            for c in analysed]
            by_status, by_outcome, sentiment_mix, intent_mix = {}, {}, {}, {}
            for c in calls:
                by_status[c["status"]] = by_status.get(c["status"], 0) + 1
            for c in attempted:
                by_outcome[c["outcome"]] = by_outcome.get(c["outcome"], 0) + 1
            for c in analysed:
                s = c["analysis"]["sentiment"]
                i = c["analysis"]["intent"]
                sentiment_mix[s] = sentiment_mix.get(s, 0) + 1
                intent_mix[i] = intent_mix.get(i, 0) + 1
            per_campaign = {}
            for camp in self.store.data["campaigns"].values():
                cc = [c for c in calls if c["campaign_id"] == camp["id"]]
                att = [c for c in cc if c["outcome"] is not None]
                con = [c for c in att if c["outcome"] == "connected"]
                per_campaign[camp["id"]] = {
                    "name": camp["name"], "direction": camp["direction"],
                    "calls": len(cc),
                    "connect_rate": round(len(con) / len(att), 4) if att else 0.0,
                    "blocked_compliance": sum(
                        1 for c in cc if c["status"] == "blocked_compliance"),
                }
            return {
                "campaigns": len(self.store.data["campaigns"]),
                "agents": len(self.store.data["agents"]),
                "contacts": len(self.store.data["contacts"]),
                "dnd_numbers": len(self.store.data["dnd"]),
                "calls": len(calls),
                "calls_by_status": by_status,
                "outcomes": by_outcome,
                "connect_rate": round(len(connected) / len(attempted), 4)
                if attempted else 0.0,
                "avg_handle_time_sec": round(
                    sum(c["duration_sec"] or 0 for c in connected)
                    / len(connected), 1) if connected else 0.0,
                "avg_qa_score": round(
                    sum(c["analysis"]["qa_score"] for c in analysed)
                    / len(analysed), 1) if analysed else None,
                "sentiment_mix": sentiment_mix,
                "intent_mix": intent_mix,
                "csat_avg": round(sum(csat_values) / len(csat_values), 2)
                if csat_values else None,
                "csat_proxy": round(sum(proxy_values) / len(proxy_values), 2)
                if proxy_values else None,
                "csat_proxy_note": "sentiment mapped to 1-5; a proxy, "
                                   "not surveyed CSAT",
                "recordings": len(self.store.data["recordings"]),
                "queued": by_status.get("queued", 0),
                "blocked_compliance": by_status.get("blocked_compliance", 0),
                "per_campaign": per_campaign,
                "simulated": True,
            }
