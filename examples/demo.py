"""Run the call centre over labelled DEMO (fictional, simulated) data.
Usage: python examples/demo.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voice_call_centre import CallCentreService
from voice_call_centre.demo_data import seed_demo

svc = CallCentreService()
out = seed_demo(svc)
print(f"Campaigns: {', '.join(out['campaigns'])}")
print(f"Enqueued: {out['calls_enqueued']}  simulated: "
      f"{out['calls_simulated']}  compliance-blocked: "
      f"{out['blocked_compliance']}")
print(json.dumps(out["analytics"], indent=2))
