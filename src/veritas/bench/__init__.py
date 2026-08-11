"""ClaimBench: the seeded-fault benchmark. `veritas bench` is the entry point."""

from .harness import BenchResult, json_report, markdown_report, run_bench
from .seeded import CLASSES, generate_corpus, generate_doc

__all__ = [
    "CLASSES",
    "BenchResult",
    "generate_corpus",
    "generate_doc",
    "json_report",
    "markdown_report",
    "run_bench",
]
