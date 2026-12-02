"""Automated grading and statistical reporting for the token_eval benchmark."""

from .report import compute_breakeven, generate_report, paired_bootstrap_savings
from .scoring import grade_run, grade_trace, save_grades

__all__ = [
    "compute_breakeven",
    "generate_report",
    "grade_run",
    "grade_trace",
    "paired_bootstrap_savings",
    "save_grades",
]
