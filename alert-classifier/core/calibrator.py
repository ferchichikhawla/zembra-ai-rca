"""
Probability calibration module.
Ensures confidence scores reflect true prediction accuracy.
"""
import numpy as np
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from sklearn.base import BaseEstimator
from typing import Tuple


class Calibrator:
    """Applies probability calibration to classification models."""

    @staticmethod
    def calibrate(
        base_model: BaseEstimator,
        X: np.ndarray,
        y: np.ndarray,
        method: str = "sigmoid",
        cv: int = 3,
    ) -> CalibratedClassifierCV:
        """
        Apply Platt scaling or isotonic regression calibration.

        Args:
            base_model: Trained sklearn estimator
            X: Feature matrix
            y: Target labels
            method: 'sigmoid' (Platt) or 'isotonic'
            cv: Number of cross-validation folds

        Returns:
            Fitted CalibratedClassifierCV
        """
        calibrated = CalibratedClassifierCV(base_model, method=method, cv=cv)
        calibrated.fit(X, y)
        return calibrated

    @staticmethod
    def evaluate_calibration(
        y_true: np.ndarray,
        y_proba: np.ndarray,
        n_bins: int = 10,
    ) -> dict:
        """
        Compute calibration quality metrics.

        Args:
            y_true: True binary labels (0/1)
            y_proba: Predicted probabilities for positive class
            n_bins: Number of bins for calibration curve

        Returns:
            Dict with ece (Expected Calibration Error) and curve data
        """
        fraction_of_positives, mean_predicted = calibration_curve(
            y_true, y_proba, n_bins=n_bins, strategy="uniform"
        )

        # Expected Calibration Error
        bin_sizes = np.histogram(y_proba, bins=n_bins, range=(0, 1))[0]
        total = len(y_proba)
        ece = float(
            np.sum(
                np.abs(fraction_of_positives - mean_predicted)
                * (bin_sizes[: len(fraction_of_positives)] / total)
            )
        )

        return {
            "ece": round(ece, 4),
            "fraction_of_positives": fraction_of_positives.tolist(),
            "mean_predicted_value": mean_predicted.tolist(),
        }
