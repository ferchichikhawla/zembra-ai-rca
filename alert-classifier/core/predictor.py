"""
Prediction pipeline with 3-level confidence policy.

Flow:
  confidence >= 70%   →  Auto-Save (dataset + dedup)
  confidence 40-70%   →  validate_Humaine (pending review)
  confidence < 40%    →  Groq LLM fallback → validate_Humaine

Feature philosophy
------------------
Features come DIRECTLY from the cleaning agent output — no regex, no re-parsing:
  [0:384]  SBERT embedding of the cleaned message
  [384]    http_code  normalised (code / 600, capped at 1.0)
  [385]    has_exception  (1.0 if a meaningful exception name is present)
"""
import logging
import numpy as np
import joblib
from typing import List, Optional

from core.model_trainer import build_features, _get_sbert
from utils.agent_cleaning import process_alert

logger = logging.getLogger("alert_classifier")

THRESHOLD_AUTO_SAVE = 70.0
THRESHOLD_GROQ      = 40.0


class Predictor:
    """Generates predictions with 3-level confidence policy."""

    def __init__(
        self,
        model_path: str = "models/sbert_classifier.joblib",
        use_groq_fallback: bool = True,
    ):
        data = joblib.load(model_path)
        self.clf        = data["clf"]
        sbert_name      = data.get("sbert_model", "paraphrase-multilingual-MiniLM-L12-v2")
        self.sbert      = _get_sbert(sbert_name)
        logger.info(f"Predictor loaded model from {model_path} (SBERT: {sbert_name})")

        self.groq = None
        if use_groq_fallback:
            try:
                from fallback.groq_classifier import GroqClassifier
                self.groq = GroqClassifier()
                if self.groq.enabled:
                    logger.info("Groq fallback enabled (confidence < 40%)")
            except Exception as e:
                logger.warning(f"Groq fallback not available: {e}")

    # ------------------------------------------------------------------
    def predict(self, message: str, parsed: Optional[dict] = None, debug: bool = False) -> dict:
        """
        Predict the alert label with the 3-level confidence policy.

        Parameters
        ----------
        message : raw alert text (used only if `parsed` is None)
        parsed  : pre-computed dict from process_alert()
                  (keys: 'message', 'exception', 'http_code')
        debug   : if True, include feature values in the returned dict

        Returns
        -------
        dict with keys: label, confidence, source, reason, top3,
                        exception, cleaned, parsed, features (debug only)
        """
        # Step 1 — get structured fields from the cleaning agent
        if parsed is None:
            parsed = process_alert(message)

        cleaned   = str(parsed.get("message",   "") or "").strip() or message
        exception = str(parsed.get("exception", "") or "").strip()
        http_code = str(parsed.get("http_code", "") or "").strip()

        # Step 2 — build feature row (same function as training, no regex)
        row = {
            "message":   cleaned,
            "exception": exception,
            "http_code": http_code,
        }
        X = build_features([row], self.sbert)          # shape (1, 386)

        probs   = self.clf.predict_proba(X)[0]
        classes = self.clf.classes_

        top_idx    = np.argsort(probs)[::-1]
        label      = classes[top_idx[0]]
        confidence = round(float(probs[top_idx[0]]) * 100, 1)
        top3       = [
            {"label": classes[i], "confidence": round(float(probs[i]) * 100, 1)}
            for i in top_idx[:3]
        ]

        source = "sbert"
        reason = ""

        # Step 3 — confidence policy
        if confidence >= THRESHOLD_AUTO_SAVE:
            logger.info(f"Confidence {confidence}% >= 70% → Auto-Save")

        elif confidence >= THRESHOLD_GROQ:
            logger.info(f"Confidence {confidence}% in [40-70%] → Human validation")

        else:
            logger.info(f"Confidence {confidence}% < 40% → Groq fallback")
            if self.groq and self.groq.enabled:
                groq_result = self.groq.classify(
                    message=cleaned,
                    exception=exception,
                    sbert_prediction={"label": label, "confidence": confidence, "top3": top3},
                )
                if groq_result:
                    label      = groq_result["label"]
                    confidence = groq_result["confidence"]
                    source     = "groq"
                    reason     = groq_result.get("reason", "")
                    logger.info(f"Groq result: {label} ({confidence}%) — {reason}")
                else:
                    logger.warning("Groq failed — keeping SBERT prediction")

        # Debug: expose feature values
        debug_features = {}
        if debug:
            feat_names = ["http_code_norm", "has_exception"]
            sbert_feats = {f"sbert_{i}": float(X[0, i]) for i in range(384) if X[0, i] != 0}
            extra_feats = {feat_names[i]: float(X[0, 384 + i]) for i in range(2)}
            debug_features = {**sbert_feats, **extra_feats}

        return {
            "label":      label,
            "confidence": confidence,
            "source":     source,
            "reason":     reason,
            "top3":       top3,
            "exception":  exception,
            "http_code":  http_code,
            "cleaned":    cleaned,
            "parsed":     parsed,
            "features":   debug_features,
        }

    def predict_batch(self, messages: List[str]) -> List[dict]:
        """Batch prediction."""
        return [self.predict(m) for m in messages]
