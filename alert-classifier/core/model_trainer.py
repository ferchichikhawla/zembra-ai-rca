"""
Model training pipeline: load data, train, calibrate, evaluate, save.

Feature philosophy
------------------
Features come DIRECTLY from the cleaning agent output — no regex, no re-parsing.
Everything is serialized into a single unified Text Schema before passing to SBERT.

  [0:384]  SBERT embedding of the combined text string (paraphrase-multilingual-MiniLM-L12-v2)
  Total: 384 dimensions
"""
import os
import shutil
import logging
import joblib
import numpy as np
import pandas as pd
from datetime import datetime
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.metrics import f1_score
from sentence_transformers import SentenceTransformer

from core.calibrator import Calibrator
from core.evaluator import Evaluator
from utils.cleaning import clean_message

logger = logging.getLogger("alert_classifier")

# SBERT singleton shared for the lifetime of the process
_SBERT_INSTANCE: SentenceTransformer | None = None
_SBERT_NAME: str | None = None


def _get_sbert(model_name: str) -> SentenceTransformer:
    global _SBERT_INSTANCE, _SBERT_NAME
    if _SBERT_INSTANCE is None or _SBERT_NAME != model_name:
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        logger.info(f"Loading SBERT '{model_name}' on {device}")
        _SBERT_INSTANCE = SentenceTransformer(model_name, device=device)
        _SBERT_NAME = model_name
    return _SBERT_INSTANCE


def build_features(rows: list[dict], sbert: SentenceTransformer) -> np.ndarray:
    """
    Build the feature matrix using the Industry Standard 'Text Schema' serialization.
    Combines message, exception, and http_code into a clean string for SBERT.

    Returns np.ndarray of shape (N, 384).
    """
    combined_texts = []

    for r in rows:
        msg = str(r.get("message", "") or "").strip()
        exc = str(r.get("exception", "Unknown")).strip()
        
        code_str = str(r.get("http_code", "0") or "0").strip()
        if code_str in ("", "null", "None"):
            http_code = "0"
        else:
            try:
                http_code = str(int(float(code_str)))
            except ValueError:
                http_code = "0"

        # ✨ تجميعة الـ Text Schema العالمية في سطر واحد
        combined_text = f"Message: {msg} | Exception: {exc} | HTTP: {http_code}"
        combined_texts.append(combined_text)

    # تحويل النصوص كاملة إلى Embeddings بـ 384 بعد فقط
    embeddings = sbert.encode(
        combined_texts,
        convert_to_numpy=True,
        batch_size=32,
        show_progress_bar=True,
    )

    return embeddings  # shape (N, 384)


class ModelTrainer:
    """Orchestrates the full training pipeline."""

    DEFAULT_SBERT = "paraphrase-multilingual-MiniLM-L12-v2"

    def __init__(
        self,
        sbert_model: str = None,
        evaluator: Evaluator = None,
        test_size: float = 0.2,
        random_state: int = 42,
        cv_folds: int = 5,
        calibration_method: str = "sigmoid",
        calibration_cv: int = 3,
    ):
        self.sbert_model_name  = sbert_model or self.DEFAULT_SBERT
        self.evaluator         = evaluator or Evaluator()
        self.test_size         = test_size
        self.random_state      = random_state
        self.cv_folds          = cv_folds
        self.calibration_method = calibration_method
        self.calibration_cv    = calibration_cv

    def load_data(self, data_path: str) -> pd.DataFrame:
        """Load and validate training data."""
        logger.info(f"Loading data from {data_path}")
        df = pd.read_excel(data_path)
        df.columns = df.columns.str.strip()

        for col in ("message", "label"):
            if col not in df.columns:
                raise ValueError(f"Dataset missing required column: '{col}'")

        df = df.dropna(subset=["message", "label"])

        # تنظيف الـ message بشكل حتمي
        df["message"] = df["message"].astype(str).str.strip().apply(
            lambda x: clean_message(x, use_ollama=False)
        )

        df["exception"] = df.get("exception", pd.Series(["Unknown"] * len(df)))
        df["exception"] = df["exception"].fillna("Unknown").astype(str).str.strip()

        # توحيد الـ Labels
        df["label"] = df["label"].astype(str).str.strip().apply(
            lambda x: " ".join(x.split()).title()
        )

        logger.info(f"Loaded {len(df)} samples | {df['label'].nunique()} classes")
        return df

    def train(self, X: np.ndarray, y: np.ndarray):
        """Train LogisticRegression with calibration."""
        X_train, X_test, y_train, y_test = train_test_split(
            X, y,
            test_size=self.test_size,
            random_state=self.random_state,
            stratify=y,
        )
        logger.info(f"Train: {len(X_train)} | Test: {len(X_test)}")

        base = LogisticRegression(
            max_iter=1000,
            random_state=self.random_state,
            solver="lbfgs",
            verbose=1,
        )
        logger.info("Training LogisticRegression...")
        base.fit(X_train, y_train)

        logger.info(f"Calibrating ({self.calibration_method}, cv={self.calibration_cv})...")
        calibrated = Calibrator.calibrate(
            base, X_train, y_train, self.calibration_method, self.calibration_cv
        )

        y_pred = calibrated.predict(X_test)
        metrics = self.evaluator.compute_metrics(y_test, y_pred)
        metrics["test_size"] = len(X_test)

        # حساب الـ Train F1 لضمان عدم وجود Overfitting
        y_train_pred = calibrated.predict(X_train)
        train_weighted_f1 = float(
            f1_score(y_train, y_train_pred, average="weighted", zero_division=0)
        )
        metrics["train_weighted_f1"] = round(train_weighted_f1, 4)

        logger.info(f"Train weighted F1: {metrics['train_weighted_f1']}")
        logger.info(f"Test  weighted F1: {metrics['weighted_f1']}")

        cv_metrics = self.evaluator.cross_validate(calibrated, X, y, cv=self.cv_folds)
        metrics.update(cv_metrics)
        logger.info(f"CV F1: {cv_metrics['cv_f1_mean']:.4f} ± {cv_metrics['cv_f1_std']:.4f}")

        return calibrated, metrics

    def save_model(self, model, metadata: dict, output_path: str):
        """Save model with metadata, preserving the previous version as a backup."""
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

        if os.path.exists(output_path):
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = output_path.replace(".joblib", f"_backup_{ts}.joblib")
            shutil.copy2(output_path, backup)
            logger.info(f"Previous model backed up to {backup}")

        model_data = {
            "clf":         model,
            "sbert_model": self.sbert_model_name,
            "feature_dim": 384,   # تم التغيير لـ 384 بعد صافي
            "metadata":    metadata,
        }
        joblib.dump(model_data, output_path)
        logger.info(f"Model saved to {output_path}")

    def run_training_pipeline(self, data_path: str, output_path: str) -> dict:
        """Execute full training pipeline."""
        try:
            df = self.load_data(data_path)
            sbert = _get_sbert(self.sbert_model_name)

            parsed_rows = []
            for _, row in df.iterrows():
                msg = str(row["message"]).strip()
                exc = str(row.get("exception", "") or "").strip()

                http_code_val = row.get("HTTP Code")
                if pd.isna(http_code_val):
                    http_code = "0"
                else:
                    try:
                        http_code = str(int(float(http_code_val)))
                    except Exception:
                        http_code = str(http_code_val).strip()

                parsed_rows.append({
                    "message":   msg,
                    "exception": exc,
                    "http_code": http_code,
                })

            X = build_features(parsed_rows, sbert)
            y = df["label"].to_numpy()
            logger.info(f"Feature shape (Pure SBERT): {X.shape}")   # النتيجة (N, 384)

            model, metrics = self.train(X, y)

            metadata = {
                "training_date":      datetime.now().isoformat(),
                "dataset_size":       len(df),
                "dataset_path":       data_path,
                "class_distribution": df["label"].value_counts().to_dict(),
                "feature_dim":        384,
                **metrics,
            }

            self.save_model(model, metadata, output_path)

            report_path = self.evaluator.save_evaluation_report(metadata)
            logger.info(f"Evaluation report saved to {report_path}")

            return metadata

        except Exception as e:
            logger.error(f"Training failed: {e}", exc_info=True)
            raise