"""A local relay between an agent application and its roleplayer."""

from .relay import Relay, RelayError, Stopped, WaitTimeout

__all__ = ["Relay", "RelayError", "Stopped", "WaitTimeout"]
__version__ = "0.2.0"
