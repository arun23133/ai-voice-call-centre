import json
import os
import threading
from pathlib import Path


class JsonStore:
    """Thread-safe JSON persistence with atomic replace."""

    _SHAPE = {"campaigns": dict, "agents": dict, "contacts": dict,
              "calls": dict, "recordings": dict, "dnd": dict,
              "counters": dict, "seeded_demo": bool}

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        self.data = {"campaigns": {}, "agents": {}, "contacts": {},
                     "calls": {}, "recordings": {}, "dnd": {},
                     "counters": {}, "seeded_demo": False}
        if self.path and self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(
                    f"cannot load call-centre data from {self.path}: {exc}") from exc
            if not isinstance(loaded, dict):
                raise ValueError(
                    f"call-centre data in {self.path} must be a JSON object")
            for key, kind in self._SHAPE.items():
                value = loaded.get(key, self.data[key])
                if not isinstance(value, kind):
                    raise ValueError(
                        f"call-centre data field {key!r} in {self.path} "
                        "has the wrong type")
                self.data[key] = value

    def save(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(
            f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(self.data, indent=2, sort_keys=True))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(self.path)
