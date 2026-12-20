"""MERIDIAN -- a deadline parser that proves the instant, or refuses to guess."""

from .parser import MeridianError, Options, Result, parse

__all__ = ["MeridianError", "Options", "Result", "parse"]
__version__ = "1.0.0"
