"""
Evaluation module for classification metrics and reporting.
"""
import json
import numpy as np
from datetime import datetime
from pathlib import Path
from typing import List
from sklearn.metrics import (
    f1_score, classification_report, confusion_matrix
)
from sklearn.model_selection import cross_val_score, StratifiedKFold
from sklearn.base import BaseEstimator


class Evaluator:
    """Computes comprehensive evaluation metrics for the classifier."""

    def compute_metrics(
        self,
        y_true: np.ndarray,
        y_pred: np.ndarray,
        labels: List[str] = None,
    ) -> dict:
        """
        Compute per-class F1, weighted F1, macro F1.

        Args:
            y_true: True labels
            y_pred: Predicted labels
            labels: Optional list of label names

        Returns:
            Dict with all metrics
        """
        weighted_f1 = float(f1_score(y_true, y_pred, average="weighted", zero_division=0))
        macro_f1 = float(f1_score(y_true, y_pred, average="macro", zero_division=0))
        report = classification_report(y_true, y_pred, output_dict=True, zero_division=0)

        return {
            "weighted_f1": round(weighted_f1, 4),
            "macro_f1": round(macro_f1, 4),
            "per_class": {
                k: v for k, v in report.items()
                if k not in ("accuracy", "macro avg", "weighted avg")
            },
        }

    def generate_confusion_matrix(
        self,
        y_true: np.ndarray,
        y_pred: np.ndarray,
    ) -> np.ndarray:
        """Generate confusion matrix."""
        return confusion_matrix(y_true, y_pred)

    def identify_confused_pairs(
        self,
        cm: np.ndarray,
        labels: List[str],
        top_k: int = 5,
    ) -> List[tuple]:
        """
        Find top-k most confused label pairs.

        Returns:
            List of (true_label, predicted_label, count) sorted by count desc
        """
        pairs = []
        n = len(labels)
        for i in range(n):
            for j in range(n):
                if i != j and cm[i, j] > 0:
                    pairs.append((labels[i], labels[j], int(cm[i, j])))
        pairs.sort(key=lambda x: x[2], reverse=True)
        return pairs[:top_k]

    def cross_validate(
        self,
        model: BaseEstimator,
        X: np.ndarray,
        y: np.ndarray,
        cv: int = 5,
    ) -> dict:
        """
        Stratified k-fold cross-validation.

        Returns:
            Dict with mean and std of weighted F1
        """
        skf = StratifiedKFold(n_splits=cv, shuffle=True, random_state=42)
        scores = cross_val_score(model, X, y, cv=skf, scoring="f1_weighted", n_jobs=-1)
        return {
            "cv_f1_mean": round(float(scores.mean()), 4),
            "cv_f1_std": round(float(scores.std()), 4),
            "cv_scores": scores.tolist(),
        }

    def save_evaluation_report(self, metrics: dict, path: str = "logs/evaluation") -> str:
        """
        Save metrics to a timestamped JSON file.

        Args:
            metrics: Metrics dictionary
            path: Directory path for reports

        Returns:
            Path to saved report
        """
        Path(path).mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = f"{path}/eval_{timestamp}.json"

        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(metrics, f, indent=2, default=str)

        return report_path
