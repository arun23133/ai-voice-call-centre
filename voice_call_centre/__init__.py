"""AI voice call-centre platform (stdlib only, simulated calls)."""
from .analysis import analyse_transcript
from .service import CallCentreService

__version__ = "1.0.0"
__all__ = ["CallCentreService", "analyse_transcript", "__version__"]
