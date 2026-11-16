"""
evaluation/compare_classifiers.py
---------------------------------
Evaluation and Comparison between PP-DocLayout-L derived categories
and ResNet-18 page predictions on document test sets.

Computes:
  - Confusion Matrix
  - Precision, Recall, F1 per class
  - Macro-F1 and Overall Accuracy
  - Qualitative disagreement analysis
"""

import argparse
import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any

from models.resnet_classifier import ResNet18PageClassifier, find_resnet_checkpoint

logger = logging.getLogger(__name__)

CLASSES = ["text_heavy", "table_heavy", "figure_heavy", "mixed_layout"]
CLASS_MAPPING = {
    "text": "text_heavy",
    "text_heavy": "text_heavy",
    "table": "table_heavy",
    "table_heavy": "table_heavy",
    "figure": "figure_heavy",
    "figure_heavy": "figure_heavy",
    "mixed": "mixed_layout",
    "mixed_layout": "mixed_layout",
}


def normalize_class(name: str) -> str:
    return CLASS_MAPPING.get(name.lower(), "mixed_layout")


def compute_classification_metrics(y_true: list[str], y_pred: list[str]) -> dict[str, Any]:
    """Compute precision, recall, F1, and accuracy without requiring external scikit-learn."""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have same length")

    n = len(y_true)
    if n == 0:
        return {}

    correct = sum(1 for yt, yp in zip(y_true, y_pred) if yt == yp)
    accuracy = correct / n

    matrix = {c_true: {c_pred: 0 for c_pred in CLASSES} for c_true in CLASSES}
    for yt, yp in zip(y_true, y_pred):
        if yt in matrix and yp in matrix[yt]:
            matrix[yt][yp] += 1

    per_class = {}
    f1_list = []

    for c in CLASSES:
        tp = matrix[c][c]
        fp = sum(matrix[other][c] for other in CLASSES if other != c)
        fn = sum(matrix[c][other] for other in CLASSES if other != c)

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0

        per_class[c] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": sum(matrix[c].values()),
        }
        f1_list.append(f1)

    macro_f1 = sum(f1_list) / len(f1_list) if f1_list else 0.0

    return {
        "accuracy": round(accuracy, 4),
        "macro_f1": round(macro_f1, 4),
        "per_class": per_class,
        "confusion_matrix": matrix,
        "sample_count": n,
    }


def evaluate_dataset(eval_pages: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Evaluate page layout predictions against ground truth labels.
    Each page in eval_pages must have: 'ground_truth' and 'derived_category'.
    """
    y_true = [normalize_class(p["ground_truth"]) for p in eval_pages if "ground_truth" in p]
    y_pred = [normalize_class(p["derived_category"]) for p in eval_pages if "ground_truth" in p]

    metrics = compute_classification_metrics(y_true, y_pred)

    disagreements = []
    for p in eval_pages:
        gt = normalize_class(p.get("ground_truth", ""))
        pr = normalize_class(p.get("derived_category", ""))
        if gt != pr:
            disagreements.append({
                "page_id": p.get("page_id", f"page_{p.get('page_number')}"),
                "ground_truth": gt,
                "predicted": pr,
                "notes": p.get("notes", "Disagreement between layout area heuristic and ground truth."),
            })

    return {
        "metrics": metrics,
        "disagreements": disagreements,
        "disagreement_count": len(disagreements),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate and compare page layout classifiers.")
    parser.add_argument("--json", type=str, help="Path to evaluation JSON with ground truth and predictions.")
    args = parser.parse_args()

    chk = find_resnet_checkpoint()
    print(f"ResNet-18 checkpoint search: {chk or 'NOT FOUND in repository'}")

    if args.json and Path(args.json).exists():
        data = json.loads(Path(args.json).read_text(encoding="utf-8"))
        results = evaluate_dataset(data)
        print(json.dumps(results, indent=2))
    else:
        print("Run with --json <path-to-eval-dataset.json> to evaluate a dataset.")
