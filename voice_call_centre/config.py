import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    host: str = "127.0.0.1"
    port: int = 8775
    data_path: str = "data/call-centre.json"
    max_body_bytes: int = 262144

    def __post_init__(self):
        if not isinstance(self.host, str) or not self.host.strip():
            raise ValueError("host must be a non-empty string")
        if isinstance(self.port, bool) or not isinstance(self.port, int) \
                or not 0 <= self.port <= 65535:
            raise ValueError("port must be between 0 and 65535")
        if not isinstance(self.data_path, str) or not self.data_path.strip():
            raise ValueError("data_path must be a non-empty string")
        if isinstance(self.max_body_bytes, bool) \
                or not isinstance(self.max_body_bytes, int) \
                or self.max_body_bytes <= 0:
            raise ValueError("max_body_bytes must be a positive integer")

    @classmethod
    def from_env(cls):
        raw_port = os.getenv("CALL_CENTRE_PORT")
        try:
            port = int(raw_port) if raw_port is not None else 8775
        except ValueError as exc:
            raise ValueError(
                f"CALL_CENTRE_PORT must be an integer, got {raw_port!r}") from exc
        return cls(
            host=os.getenv("CALL_CENTRE_HOST", "127.0.0.1"),
            port=port,
            data_path=os.getenv("CALL_CENTRE_DATA", "data/call-centre.json"),
        )
