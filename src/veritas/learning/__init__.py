"""The learning plane: distillation of reusable knowledge from runs.

Off the verdict path by construction — see `distill.py`'s module docstring.
"""

from .distill import DistillReport, distill, distill_paths, render_report

__all__ = ["DistillReport", "distill", "distill_paths", "render_report"]
