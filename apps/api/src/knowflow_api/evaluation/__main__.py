"""Command line: ``python -m knowflow_api.evaluation --out evaluation-report``.

Uses the configured database and AI provider and writes ``<out>.md`` and ``<out>.json``.
With ``--min-recall`` the exit code is 1 when quality drops, which makes it usable in CI.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from knowflow_api.ai.base import ProviderError
from knowflow_api.ai.service import build_ai_service
from knowflow_api.core.config import ConfigError, load_settings
from knowflow_api.core.logging import configure_logging
from knowflow_api.db.session import create_db_engine
from knowflow_api.evaluation.report import to_markdown
from knowflow_api.evaluation.runner import EvaluationError, Evaluator
from knowflow_api.jobs.queue import PermanentJobError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m knowflow_api.evaluation")
    parser.add_argument("--out", type=Path, default=Path("evaluation-report"), help="path without extension")
    parser.add_argument("--judge", action="store_true", help="also ask the model to grade answers (real AI)")
    parser.add_argument("--min-recall", type=float, default=None, help="fail below this Recall@K")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    configure_logging("WARNING", settings.effective_log_format)
    engine = create_db_engine(settings)
    try:
        result = Evaluator(settings, engine, build_ai_service(settings, engine), judge=args.judge).run()
    except (EvaluationError, ProviderError, PermanentJobError) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()

    markdown = args.out.with_suffix(".md")
    markdown.write_text(to_markdown(result), encoding="utf-8")
    args.out.with_suffix(".json").write_text(
        json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps({**result.deterministic, **result.model_based}, indent=2))
    print(f"Report: {markdown}")
    if args.min_recall is not None and result.deterministic["recall_at_k"] < args.min_recall:
        print("Recall@K is below the required minimum", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
