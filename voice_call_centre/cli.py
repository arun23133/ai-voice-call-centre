import argparse
import json
import logging
import sys

from .analysis import analyse_transcript
from .config import Config
from .demo_data import seed_demo
from .errors import CallCentreError
from .server import serve
from .service import CallCentreService
from .store import JsonStore


def main(argv=None):
    logging.basicConfig(level=logging.INFO,
                        format="%(levelname)s %(name)s %(message)s")
    ap = argparse.ArgumentParser(
        prog="voice-call-centre",
        description="AI voice call-centre platform (simulated calls)")
    ap.add_argument("--data", help="JSON data file")
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data", default=argparse.SUPPRESS,
                        help="JSON data file")
    sub.add_parser("demo", parents=[common],
                   help="seed labelled demo campaigns and simulate calls")
    s = sub.add_parser("serve", parents=[common],
                       help="run REST API + web demo UI")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    s.add_argument("--seed-demo", action="store_true")
    sub.add_parser("analytics", parents=[common])
    sub.add_parser("campaigns", parents=[common])
    sub.add_parser("calls", parents=[common])
    sub.add_parser("agents", parents=[common])
    sub.add_parser("route", parents=[common],
                   help="route the next queued call to an agent")
    sim = sub.add_parser("simulate", parents=[common],
                         help="simulate one queued/ringing call")
    sim.add_argument("call_id")
    an = sub.add_parser("analyse", parents=[common],
                        help="analyse transcript text (sentiment/intent/QA)")
    an.add_argument("transcript")
    enq = sub.add_parser("enqueue", parents=[common],
                         help="enqueue a call from a JSON object")
    enq.add_argument("json")
    args = ap.parse_args(argv)
    try:
        cfg = Config.from_env()
        if args.cmd == "serve":
            cfg = Config(host=args.host or cfg.host,
                         port=cfg.port if args.port is None else args.port,
                         data_path=args.data or cfg.data_path)
            serve(cfg, seed=args.seed_demo)
            return 0
        svc = CallCentreService(JsonStore(args.data or cfg.data_path))
        if args.cmd == "demo":
            out = seed_demo(svc)
            if out.get("already_seeded"):
                print("Demo data already seeded in this data file; "
                      "use a fresh --data path to re-seed.")
            else:
                print(f"Demo campaigns: {', '.join(out['campaigns'])}")
                print(f"Calls enqueued: {out['calls_enqueued']}  "
                      f"simulated: {out['calls_simulated']}  "
                      f"blocked by compliance: {out['blocked_compliance']}")
            print("\nAnalytics:")
            print(json.dumps(out["analytics"], indent=2))
        elif args.cmd == "analytics":
            print(json.dumps(svc.analytics(), indent=2))
        elif args.cmd == "campaigns":
            print(json.dumps(svc.list_campaigns(), indent=2))
        elif args.cmd == "calls":
            print(json.dumps(svc.list_calls(), indent=2))
        elif args.cmd == "agents":
            print(json.dumps(svc.list_agents(), indent=2))
        elif args.cmd == "route":
            print(json.dumps(svc.route_next(), indent=2))
        elif args.cmd == "simulate":
            print(json.dumps(svc.simulate_call(args.call_id), indent=2))
        elif args.cmd == "analyse":
            print(json.dumps(analyse_transcript(args.transcript), indent=2))
        elif args.cmd == "enqueue":
            print(json.dumps(svc.enqueue_call(json.loads(args.json)),
                             indent=2))
        return 0
    except CallCentreError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except json.JSONDecodeError:
        print("error: argument is not valid JSON", file=sys.stderr)
        return 2
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
