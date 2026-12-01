"""Check a published code or data folder for the basics of reuse, by rule (see `checks`)."""

from dd_artefact_checks.checks import CHECKS, check_folder

__all__ = ["CHECKS", "check_folder"]
