"""
Dataset management: deduplication, active learning, atomic saves.
"""
import re
import os
import logging
import pandas as pd
from pathlib import Path
from utils.cleaning import clean_message

logger = logging.getLogger("alert_classifier")


class DatasetManager:
    """Manages training data quality, deduplication, and active learning."""

    def __init__(
        self,
        dataset_path: str = "data/alerts_dataset.xlsx",
        pending_path: str = "data/pending_review.xlsx",
        confidence_threshold_autosave: float = 70.0,
    ):
        self.dataset_path = dataset_path
        self.pending_path = pending_path
        self.confidence_threshold_autosave = confidence_threshold_autosave

    # ------------------------------------------------------------------
    # Normalization
    # ------------------------------------------------------------------

    def normalize_for_dedup(self, text: str) -> str:
        """
        Normalize text for duplicate detection.
        Replaces numbers with 'N' but preserves HTTP and cURL error codes.
        """
        # IMPORTANT: Use cleaning WITHOUT any LLM to keep this fast and deterministic.
        cleaned = clean_message(text, use_ollama=False)
        # Remove the exception part for a cleaner comparison
        cleaned = re.sub(r'\s*\[EXC\]\s*\S+', '', cleaned).strip()

        # Temporarily replace error codes
        placeholders = []

        def _replace(pattern, cleaned):
            for m in list(re.finditer(pattern, cleaned)):
                ph = f"__CODE{len(placeholders)}__"
                placeholders.append(m.group(0))
                cleaned = cleaned.replace(m.group(0), ph, 1)
            return cleaned

        cleaned = _replace(r'\b[45]\d{2}\b', cleaned)
        cleaned = _replace(r'cURL error \d+', cleaned)

        # Replace remaining numbers
        cleaned = re.sub(r'\d+', 'N', cleaned)

        # Restore error codes
        for i, code in enumerate(placeholders):
            cleaned = cleaned.replace(f"__CODE{i}__", code)

        return re.sub(r'\s+', ' ', cleaned).strip().lower()

    # ------------------------------------------------------------------
    # Duplicate detection
    # ------------------------------------------------------------------

    def check_duplicate(self, message: str) -> bool:
        """Check if message exists in dataset or pending review."""
        normalized = self.normalize_for_dedup(message)

        for path in [self.dataset_path, self.pending_path]:
            if not os.path.exists(path):
                continue
            try:
                df = pd.read_excel(path)
                df.columns = df.columns.str.strip()
                if "message" not in df.columns:
                    continue
                for existing in df["message"].dropna().astype(str):
                    if self.normalize_for_dedup(existing) == normalized:
                        return True
            except Exception as e:
                logger.warning(f"Could not read {path} for dedup check: {e}")

        return False

    # ------------------------------------------------------------------
    # Save operations
    # ------------------------------------------------------------------

    def save_to_dataset(self, message: str, exception: str, label: str, http_code: int = 0) -> bool:
        """
        Atomically append a validated example to the training dataset.
        Fills all columns: message, exception, HTTP Code, label, BUG.
        """
        # Save the message exactly as retrieved by agent_cleaning (strip SBERT tags if present)
        cleaned_msg = message
        cleaned_msg = re.sub(r'\s*\[EXC\]\s*\S+', '', cleaned_msg)
        cleaned_msg = re.sub(r'\s*HTTP/\d+', '', cleaned_msg)
        cleaned_msg = cleaned_msg.strip()

        # Exception: use provided or extract from message, default to 'Error'
        if not exception or exception.strip().lower() in ('', 'none', 'error'):
            from utils.cleaning import _extract_exception
            exception = _extract_exception(message) or 'Error'

        # HTTP Code: empty string if 0 (not meaningful)
        http_code_val = http_code  # Always write numeric value (0 if absent)

        # BUG column: CODE BUG for Parser Error, SYSTEM BUG for everything else
        bug_type = 'CODE BUG' if label == 'Parser Error' else 'SYSTEM BUG'

        return self._append_row(
            self.dataset_path,
            {
                "message":    cleaned_msg,
                "exception":  exception,
                "HTTP Code":  http_code_val,
                "label":      label,
                "BUG":        bug_type,
            },
        )

    def save_to_pending(
        self,
        message: str,
        exception: str,
        label: str,
        confidence: float,
        source: str,
        raw_message: str = None,
        raw_alert_id: int = None,
    ) -> bool:
        """
        Atomically append a low-confidence prediction for human review.

        Returns:
            True if saved, False on error
        """
        if raw_message is not None:
            raw_msg = raw_message
            cleaned_msg = message
        else:
            raw_msg = message
            # Use cleaning WITH OLLAMA for dataset storage
            cleaned_msg = clean_message(message, use_ollama=True)
            cleaned_msg = re.sub(r'\s*\[EXC\]\s*\S+', '', cleaned_msg).strip()

        new_entry = {
            "message": cleaned_msg,
            "exception": exception or "Error",  # Ensure we have a value
            "label": label,
            "confidence": confidence,
            "source": source,
            "validated": 0,
            "raw_message": raw_msg,
            "raw_alert_id": raw_alert_id,
        }

        try:
            if os.path.exists(self.pending_path):
                df = pd.read_excel(self.pending_path)
                df = pd.concat([df, pd.DataFrame([new_entry])], ignore_index=True)
            else:
                df = pd.DataFrame([new_entry])

            # Atomic write via temp file with .xlsx extension
            tmp_path = self.pending_path.replace('.xlsx', '_tmp.xlsx')
            df.to_excel(tmp_path, index=False, engine='openpyxl')
            os.replace(tmp_path, self.pending_path)

            return True
        except Exception as e:
            logger.error(f"Failed to save to {self.pending_path}: {e}")
            return False

    def auto_save_prediction(
        self,
        message: str,
        exception: str,
        label: str,
        confidence: float,
        source: str,
        raw_alert_id: int = None,
    ) -> str:
        """
        Active learning: auto-save or queue for review.

        Returns:
            'saved' | 'pending' | 'duplicate' | 'error'
        """
        if self.check_duplicate(message):
            logger.info(f"Duplicate detected, skipping save: {message[:60]}")
            return "duplicate"

        if confidence >= self.confidence_threshold_autosave and source == "sbert":
            ok = self.save_to_dataset(message, exception, label)
            if ok:
                logger.info(f"Auto-saved to dataset: {label} ({confidence:.1f}%)")
                return "saved"
            return "error"
        else:
            ok = self.save_to_pending(message, exception, label, confidence, source, raw_alert_id=raw_alert_id)
            if ok:
                logger.info(f"Queued for review: {label} ({confidence:.1f}%, {source})")
                return "pending"
            return "error"

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _append_row(self, path: str, row: dict) -> bool:
        """Atomically append a row to an Excel file."""
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)

            if os.path.exists(path):
                df = pd.read_excel(path, engine='openpyxl')
                df.columns = df.columns.str.strip()
            else:
                df = pd.DataFrame(columns=list(row.keys()))

            new_row = pd.DataFrame([row])
            df = pd.concat([df, new_row], ignore_index=True)

            # Atomic write via temp file with .xlsx extension
            tmp_path = path.replace('.xlsx', '_tmp.xlsx')
            df.to_excel(tmp_path, index=False, engine='openpyxl')
            os.replace(tmp_path, path)

            return True
        except Exception as e:
            logger.error(f"Failed to save to {path}: {e}")
            return False
