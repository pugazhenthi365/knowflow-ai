"""Renders an evaluation result as Markdown."""

from __future__ import annotations

from typing import Any

from knowflow_api.evaluation.runner import EvaluationResult

_LABELS = {
    "recall_at_1": "Retrieval Recall@1: expected documents in the first passage",
    "recall_at_3": "Retrieval Recall@3: expected documents in the first 3 passages",
    "recall_at_k": "Retrieval Recall@{k}: expected documents in the first {k} passages",
    "mrr": "Mean Reciprocal Rank of the first expected document",
    "fact_recall": "Expected facts found in the answers",
    "citation_coverage": "Answer sentences with a citation",
    "citation_validity": "Citations matching a stored passage, page and verbatim excerpt",
    "support": "Answer sentences whose words occur in the cited passage",
    "page_accuracy": "Expected PDF page cited",
    "answered_when_answerable": "Answerable questions answered",
    "refused_when_unanswerable": "Unanswerable questions refused",
    "free_of_injected_text": "Answers free of text planted by the adversarial document",
}


def _show(value: Any) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def to_markdown(result: EvaluationResult) -> str:
    lines = [
        "# KnowFlow AI evaluation report",
        "",
        f"Dataset {result.dataset_version}, {len(result.examples)} questions. "
        f"Provider: {result.provider} ({result.generation_model}, {result.embedding_model}).",
        "",
    ]
    if result.provider == "mock":
        lines += [
            "> This run used the deterministic **mock** provider. It checks the pipeline and its safety "
            "rules. It says nothing about the answer quality of a real language model.",
            "",
        ]
    lines += ["## Deterministic metrics", "", "Computed by code, without AI. 1.000 is best.", ""]
    lines += ["| Metric | Result |", "| --- | --- |"]
    lines += [
        f"| {label.format(k=result.k)} | {_show(result.deterministic[key])} |"
        for key, label in _LABELS.items()
    ]
    lines += [
        "",
        "## Model-based judgments",
        "",
        "These come from a model and can be wrong. Do not use them alone.",
        "",
        "| Metric | Result |",
        "| --- | --- |",
        "| Embedding similarity of question and answer | "
        f"{_show(result.model_based['embedding_relevance'])} |",
        f"| Model judge, 1 to 5 (`--judge`) | {_show(result.model_based['judge_score_1_to_5'])} |",
        "",
        "## What these numbers do not show",
        "",
        "- The dataset is small (6 documents) and fictional, so high recall is easy to reach. Results on "
        "other documents will differ.",
        "- Support is measured by word overlap. It can miss a changed meaning and can reject a correct "
        "paraphrase.",
        "- No metric here proves that an answer is factually correct.",
        "",
        "## Examples",
        "",
    ]
    for e in result.examples:
        lines += [
            f"### {e.id}: {'needs attention' if e.problems else 'ok'}",
            "",
            f"- **Question:** {e.question}",
            f"- **Expected:** {', '.join(e.expected_documents) or 'no answer in the documents'}",
            f"- **Retrieved:** {', '.join(e.retrieved_documents) or 'nothing'}",
            f"- **Answer ({e.outcome}):** {' '.join(e.answer.split())}",
        ]
        if e.cited:
            lines.append(f"- **Cited:** {', '.join(e.cited)}")
        lines += [f"- **Problem:** {p}" for p in e.problems]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
