"""Labelled fictional demo seed: campaigns, agents, contacts, calls.

All names/numbers are invented demo data. Calls are simulated records;
no phone call is placed and no audio exists.
"""


def seed_demo(svc):
    with svc.store.lock:
        if svc.store.data.get("seeded_demo"):
            return {"already_seeded": True, "analytics": svc.analytics()}
        svc.store.data["seeded_demo"] = True
        svc.store.save()

    sales = svc.create_campaign({
        "name": "Demo Outbound Sales — Festive Offer",
        "direction": "outbound", "required_skill": "sales",
        "script": "Hello, this is the demo team calling from Example Co. "
                  "This call may be recorded with your consent.",
        "calling_start_hour": 9, "calling_end_hour": 21, "priority": 7})
    support = svc.create_campaign({
        "name": "Demo Inbound Support Queue",
        "direction": "inbound", "required_skill": "support",
        "calling_start_hour": 0, "calling_end_hour": 24, "priority": 9})
    billing = svc.create_campaign({
        "name": "Demo Billing Reminders",
        "direction": "outbound", "required_skill": "billing",
        "calling_start_hour": 10, "calling_end_hour": 19, "priority": 5})

    svc.create_agent({"name": "Demo AI Agent Asha", "kind": "ai",
                      "skills": ["sales", "support"],
                      "languages": ["en", "hi", "mr"], "capacity": 3})
    svc.create_agent({"name": "Demo AI Agent Vikram", "kind": "ai",
                      "skills": ["billing", "support"],
                      "languages": ["en", "hi"], "capacity": 2})
    svc.create_agent({"name": "Demo Human Agent Meera", "kind": "human",
                      "skills": ["sales", "billing", "support"],
                      "languages": ["en", "mr"], "capacity": 1})

    contacts = []
    demo_contacts = [
        ("Demo Customer One", "+91 90000 00001", True),
        ("Demo Customer Two", "+91 90000 00002", True),
        ("Demo Customer Three", "+91 90000 00003", True),
        ("Demo Customer Four", "+91 90000 00004", True),
        ("Demo Customer Five", "+91 90000 00005", True),
        ("Demo Customer Six (no consent)", "+91 90000 00006", False),
        ("Demo Customer Seven (DND)", "+91 90000 00007", True),
        ("Demo Customer Eight", "+91 90000 00008", True),
    ]
    for name, phone, consent in demo_contacts:
        contacts.append(svc.add_contact(
            {"name": name, "phone": phone, "consent": consent,
             "tags": ["demo"]}))
    svc.add_dnd("+91 90000 00007", "demo: customer opted out")

    plan = [(sales, 0), (sales, 1), (support, 2), (billing, 3),
            (sales, 4), (sales, 5), (sales, 6), (support, 7)]
    calls = [svc.enqueue_call({"campaign_id": camp["id"],
                               "contact_id": contacts[i]["id"],
                               "hour": 11})
             for camp, i in plan]

    simulated = []
    for call in calls:
        if call["status"] == "queued":
            try:
                simulated.append(svc.simulate_call(call["id"]))
            except Exception:
                # Leave unroutable demo calls queued rather than failing seed.
                pass
    return {"already_seeded": False,
            "campaigns": [sales["name"], support["name"], billing["name"]],
            "calls_enqueued": len(calls),
            "calls_simulated": len(simulated),
            "blocked_compliance": sum(
                1 for c in calls if c["status"] == "blocked_compliance"),
            "analytics": svc.analytics()}
