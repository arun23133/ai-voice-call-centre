# Contributing

Stdlib-only Python project — please keep runtime dependencies at zero.

1. Fork, branch, add your feature **with tests** (compliance gates and routing rules are pure checks in `voice_call_centre/service.py`; transcript analysis lives in `analysis.py`).
2. Run `python -m unittest discover -s tests -v` — all tests must pass.
3. Keep the honest-scope labelling intact: simulated/off-chain behaviour must never be presented as real telephony, real NFTs or real tokens.
4. Never commit real customer/player data; demo data must be labelled fictional.
