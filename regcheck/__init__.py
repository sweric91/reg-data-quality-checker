"""regcheck - lightweight data quality validation and audit trail toolkit
for regulatory reporting datasets.

Pure Python 3 standard library. No third-party dependencies.

Modules:
    models      data contracts, ValidationConfig, exact-decimal policy
    config      external JSON configuration profiles (--config)
    rules       declarative rule catalog and Rule-protocol implementations
    validator   dataset loading, rule orchestration, reconciliation
    report      audit report generation (Markdown + JSON) and integrity hashes
    cli         argparse command-line interface
"""

from __future__ import annotations

__version__ = "1.1.0"
__all__ = ["__version__"]
