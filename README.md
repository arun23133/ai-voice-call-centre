# AI Voice Call Centre

An AI voice call-centre platform in **pure Python (stdlib only, zero dependencies)**:
inbound/outbound **campaigns**, a priority **call queue** with skill/capacity **agent
routing**, **compliance gates** (do-not-call list, consent, calling hours) checked before
any attempt, a **call lifecycle**, **transcript analysis** (sentiment, intent, QA scoring),
recording metadata, and **analytics** (connect rate, average handle time, CSAT proxy) —
with a REST API, a vanilla-JS web demo UI and a CLI.

> **Honest scope:** there is **no telephony** here — no SIP/PSTN trunk, no real phone
> calls, no TTS/ASR and no audio. Calls are *simulated records* labelled
> `simulated: true`; transcripts are text supplied by the caller (or fixed demo
> templates). Demo data is fictional and labelled as such. This is a reference
> implementation of call-centre platform patterns, not a dialler you can point at
> real customers.

## The problem

Running outbound/inbound voice campaigns at scale is mostly *platform* problems, not
voice-model problems:

1. **Compliance first** — calling someone on a do-not-call list, without consent, or
   outside permitted hours is a regulatory and trust failure. The gate must run before
   the attempt, and blocked attempts must be recorded, not silently dropped.
2. **Routing** — calls should go to an available agent (AI or human) who has the
   campaign's required skill and spare capacity, highest priority first.
3. **Quality at scale** — you cannot listen to every call; transcript sentiment, intent
   and QA checklist scoring (greeting, empathy, disclosure, resolution, closing) triage
   which calls a human should review.
4. **Honest metrics** — connect rate, AHT and a clearly-labelled CSAT *proxy* (sentiment
   mapped to 1–5 when no survey score exists), never dressed up as surveyed CSAT.

That is exactly what this platform implements, in a small, readable, fully tested codebase.
(It is deliberately distinct from a conversational voice-agent/dialogue system: this is
the campaign/queue/compliance/QA layer around calls.)

## Features

| Area | What is implemented |
|---|---|
| Campaigns | Inbound/outbound, script, required skill, calling-hours window, max attempts per contact, priority, pause/resume |
| Agents | AI or human, skills, languages, concurrency capacity, availability status, live active-call count |
| Contacts | Phone validation, consent flag, tags, duplicate-phone conflict |
| Compliance | DND list (add/remove), outbound consent check, calling-hours check, campaign-active check — blocked attempts recorded with reasons |
| Queue & routing | Priority queue (priority, then FIFO); routing honours required skill + per-agent capacity + availability |
| Call lifecycle | `queued → ringing → in_progress → completed/failed`, plus `blocked_compliance`; deterministic `simulate` (hash-seeded outcome from fixed templates, labelled simulated) |
| Transcript analysis | Lexicon sentiment (−1…1), keyword intent (billing/complaint/purchase/support/appointment/cancellation/general), 6-point QA checklist score, profanity/disclosure/talk-ratio flags |
| Recordings | Metadata records only (duration, `demo://` URI, consent flag, retention) — explicitly "no audio exists" |
| Analytics | Connect rate, AHT, avg QA, sentiment/intent mix, explicit CSAT avg + labelled CSAT proxy, per-campaign stats |
| API | REST JSON API on stdlib `http.server` (threaded), typed errors, 256 KiB body cap, security headers (CSP, nosniff, frame-deny) |
| Web demo UI | Stats cards, transcript analyser, route-next button, campaigns, recent calls — all user data HTML-escaped |
| CLI | `demo`, `serve`, `analytics`, `campaigns`, `calls`, `agents`, `route`, `simulate`, `analyse`, `enqueue` |
| Persistence | Thread-safe JSON store with atomic replace; in-memory mode for tests |
| Validation | Strict types everywhere: booleans rejected as numbers, NaN/infinity rejected, length/range caps |

## How a call flows

```
enqueue ──► compliance gate ──► blocked_compliance (recorded, with reasons)
                │ allowed
                ▼
             queued ──► route_next (skill + capacity + priority) ──► ringing
                ──► start ──► in_progress ──► complete(outcome, duration,
                      transcript, csat) ──► analysis + recording metadata
```

## Architecture

```
voice_call_centre/
  service.py    CallCentreService — campaigns, agents, contacts, compliance,
                queue/routing, lifecycle, recordings, analytics
  analysis.py   deterministic lexicon sentiment / keyword intent / QA scoring
  store.py      thread-safe atomic JSON persistence
  server.py     REST API + static web UI (stdlib http.server)
  cli.py        argparse CLI
  config.py     env-based config with validation
  errors.py     typed errors (422 / 404 / 409)
  demo_data.py  labelled fictional seed: 3 campaigns, 3 agents, 8 contacts,
                6 simulated calls, 2 compliance-blocked
  web/index.html vanilla-JS demo dashboard (no build step)
tests/          50 unittest tests (compliance, routing, lifecycle, analysis, API)
examples/       runnable demo + sample transcript
```

## Quickstart

Requires Python 3.10+. No dependencies to install.

```bash
git clone https://github.com/arun23133/ai-voice-call-centre.git && cd ai-voice-call-centre

# 1) Seed labelled demo data and simulate the queued calls
python -m voice_call_centre --data /tmp/call-centre-demo.json demo

# 2) Run the API + web demo UI
python -m voice_call_centre --data /tmp/call-centre-demo.json serve --seed-demo --port 8775
# open http://127.0.0.1:8775

# 3) Analyse a transcript from the CLI
python -m voice_call_centre analyse "Agent: Hello, this is the demo team calling from Example Co. This call may be recorded with your consent. Customer: I was charged twice on my bill and I am frustrated. Agent: I am sorry, I understand. We will refund it. Anything else? Customer: Thank you, that resolved it."

# 4) Run the tests
python -m unittest discover -s tests -v
```

Real output from step 1 (analytics trimmed):

```
Demo campaigns: Demo Outbound Sales — Festive Offer, Demo Inbound Support Queue, Demo Billing Reminders
Calls enqueued: 8  simulated: 6  compliance-blocked: 2

Analytics:
{
  "campaigns": 3, "agents": 3, "contacts": 8, "dnd_numbers": 1, "calls": 8,
  "calls_by_status": {"completed": 6, "blocked_compliance": 2},
  "outcomes": {"no_answer": 2, "voicemail": 1, "connected": 3},
  "connect_rate": 0.5, "avg_handle_time_sec": 299.3, "avg_qa_score": 83.2,
  "csat_avg": null, "csat_proxy": 4.2,
  "csat_proxy_note": "sentiment mapped to 1-5; a proxy, not surveyed CSAT",
  "recordings": 4, "simulated": true
}
```

The 2 blocked calls are the demo contact without consent and the demo DND number —
exactly the attempts a compliant platform must never dial.

## API reference

| Method | Path | Description |
|---|---|---|
| GET | `/health`, `/api/analytics` | Analytics summary |
| GET/POST | `/api/campaigns` | List / create campaigns |
| POST | `/api/campaigns/{id}/status` | Pause/resume/complete a campaign |
| GET/POST | `/api/agents`, POST `/api/agents/{id}/status` | Agents + availability |
| GET/POST | `/api/contacts` | Contacts |
| GET/POST/DELETE | `/api/dnd` | Do-not-call list |
| POST | `/api/compliance/check` | Dry-run the compliance gate |
| GET/POST | `/api/calls` | List (filter `?status=`, `?campaign_id=`) / enqueue |
| POST | `/api/calls/route` | Route next queued call to an agent |
| POST | `/api/calls/{id}/start` · `/complete` · `/simulate` | Lifecycle |
| GET | `/api/calls/{id}`, `/api/recordings` | One call / recording metadata |
| POST | `/api/analyse` | Sentiment/intent/QA for transcript text |

```bash
curl -s -X POST localhost:8775/api/analyse -H 'Content-Type: application/json' \
  -d '{"transcript":"Customer: great, thank you, that resolved my billing problem"}'
```

## Configuration

| Env var | Default | Purpose |
|---|---|---|
| `CALL_CENTRE_HOST` / `CALL_CENTRE_PORT` | `127.0.0.1` / `8775` | API bind address |
| `CALL_CENTRE_DATA` | `data/call-centre.json` | JSON persistence file |

Docker (local demo only — see Limitations): `docker build -t voice-call-centre . && docker run -p 127.0.0.1:8775:8775 voice-call-centre`

## Limitations (honest)

- **No telephony, TTS or ASR.** No call is ever placed; outcomes come from the caller
  or from deterministic demo templates. Wiring a real provider (Twilio/Exotel/SIP)
  behind `complete_call` is future work, not a hidden feature.
- **Transcript analysis is lexicon/keyword based**, not a trained model; no accuracy
  is claimed. It is a triage signal, not a QA verdict.
- **CSAT proxy is not CSAT.** It maps sentiment to 1–5 and is labelled as a proxy
  everywhere it appears; explicit survey scores are reported separately.
- **Calling hours are a single hour-of-day window** in the hour you pass in; there is
  no per-contact timezone database or holiday calendar.
- **No authentication, TLS or rate limiting.** Bind to localhost (the default); the
  Docker image binds `0.0.0.0` inside the container, so publish it as
  `-p 127.0.0.1:8775:8775` as above.
- JSON-file persistence suits demo/single-instance use, not multi-writer production.

## Roadmap

- [ ] Real telephony provider adapter (SIP/Twilio-style webhooks) behind the lifecycle
- [ ] Streaming ASR + diarisation feeding the same analysis interface
- [ ] Per-contact timezones, holiday calendars, retry scheduling with backoff
- [ ] Agent leaderboard, QA review queue with human override of scores
- [ ] Campaign A/B scripts with connect-rate significance testing

## Author

Built by **Arun Patil** — Web3/blockchain & fintech. MIT licensed; see `LICENSE` and `CONTRIBUTING.md`.
