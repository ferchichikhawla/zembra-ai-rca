"""
Unified prediction script for alert classification.

New concept (JSON-first):
  Raw alert  →  process_alert()  →  JSON {message, exception, http_code}
  JSON fields passed directly to Predictor — no regex extraction needed.

3-level confidence policy:
  >= 70% (SBERT)  →  Auto-Save (dataset + raw_alerts)
  40% - 70%       →  validate_Humaine → pending_review
  < 40% (SBERT)   →  Groq LLM fallback → validate_Humaine → pending_review

Usage:
  python predict.py "alert message text"   # Direct message
  python predict.py --file path/to/file.txt  # File with messages
  python predict.py                          # Interactive mode
"""
import sys
import os

# Load .env manually (no dotenv dependency)
_env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())

from core.predictor import Predictor
from core.dataset_manager import DatasetManager
from utils.config import get_config

config = get_config()

# Initialize components
predictor = Predictor(
    model_path=config.model_path
)
dm = DatasetManager(
    dataset_path=config.dataset_path,
    pending_path=config.pending_path,
    confidence_threshold_autosave=config.confidence_threshold_autosave,
)

# DB optional — for duplicate occurrence counting
_alert_manager = None
try:
    from db.alert_manager import AlertManager
    _alert_manager = AlertManager(db_url=config.build_db_url())
except Exception:
    pass  # DB not available, that's fine

print(f"[OK] Model loaded: {config.model_path}")

def _get_all_labels():
    return sorted(predictor.clf.classes_)


def _save_to_raw_alerts(parsed_json: dict, label: str, status: str = "classified"):
    """
    Save/increment occurrence in raw_alerts DB.
    Uses the structured JSON from process_alert() directly — no re-parsing needed.
    """
    if not _alert_manager:
        return None
    try:
        raw_alert = _alert_manager.save_raw_alert(
            message=parsed_json.get("raw_message", ""),
            network=parsed_json.get("network", ""),
            service=parsed_json.get("service"),
            server_time=parsed_json.get("server_time", ""),
            source_file=parsed_json.get("file", ""),  # Changed from "source_file" to "file"
            exception_code=parsed_json.get("exception_code", 0),
            http_code=int(parsed_json.get("http_code", 0) or 0),
            exception_type=parsed_json.get("exception", "Error"),
            severity=parsed_json.get("severity", "unknown"),
            alert_source="predict",
        )
        _alert_manager.update_raw_alert_label(raw_alert.id, label, status=status)
        if raw_alert.occurence_count > 1:
            print(f"  [#] raw_alerts occurrence #{raw_alert.occurence_count} (ID: {raw_alert.id})")
        else:
            print(f"  [OK] Saved to raw_alerts (ID: {raw_alert.id}, http: {parsed_json.get('http_code', 0)}, status: {status})")
        return raw_alert
    except Exception as e:
        print(f"  [ERR] Error saving to raw_alerts: {e}")
        return None


def confirm_and_save(raw_message: str, parsed_json: dict, result: dict):
    """
    3-level confidence policy (JSON-first concept):
      >= 70% SBERT + not duplicate  →  Auto-Save dataset
      >= 70% SBERT + duplicate      →  Skip dataset, increment raw_alerts count
      40% - 70%  (any source)       →  validate_Humaine → pending_review
      < 40% SBERT → Groq fallback   →  validate_Humaine → pending_review

    parsed_json comes directly from process_alert() — fields already extracted.
    """
    label      = result["label"]
    confidence = result["confidence"]
    source     = result["source"]
    exception  = parsed_json.get("exception", "Error")   # from JSON directly
    message    = parsed_json.get("message", raw_message)  # clean message from JSON

    is_duplicate = dm.check_duplicate(raw_message)

    is_auto_save = (confidence >= config.confidence_threshold_autosave and source == "sbert")

    # Zone 1 : >= 70% SBERT -> Auto-Save
    if is_auto_save:
        raw_alert = _save_to_raw_alerts(parsed_json, label, status="classified")
        if not is_duplicate:
            print(f"\n{'='*60}")
            print(f"  [OK] ZONE AUTO-SAVE  [{confidence}% >= {config.confidence_threshold_autosave}%]")
            print(f"{'='*60}")
            http_code = int(parsed_json.get("http_code", 0) or 0)
            dm.save_to_dataset(message, exception, label, http_code=http_code)
            print(f"  -> Saved to DATASET automatically")
        else:
            print(f"\n  [SKIP] DUPLICATE -- skipping dataset (raw_alerts updated)")
        return

    # Zone 2 : 40-70% -> validate_Humaine
    # Zone 3 : < 40% SBERT (Groq called) -> validate_Humaine
    if confidence >= 40.0:
        zone_label = "40-70% -> validate_Humaine (pending review)"
    else:
        zone_label = "< 40% -> Groq fallback -> validate_Humaine (pending review)"

    all_labels = _get_all_labels()
    print(f"\n{'='*60}")
    print(f"  [!] ZONE: {zone_label}")
    print(f"{'='*60}")
    if is_duplicate:
        print(f"  [!] DUPLICATE DETECTED")
    print(f"  Label      : {label}")
    print(f"  Confidence : {confidence}%")
    print(f"  Source     : {source}")
    print(f"  Exception  : {exception}")
    print(f"  HTTP Code  : {parsed_json.get('http_code', 'N/A')}")
    print(f"\nAvailable labels:")
    for i, lbl in enumerate(all_labels, 1):
        marker = ">>" if lbl == label else "  "
        print(f"  {marker} {i:2d}. {lbl}")
    print(f"\n  [Enter] Save '{label}'  |  [1-{len(all_labels)}] Change label  |  [s] Skip  |  [q] Quit")

    try:
        choice = input("\nYour choice: ").strip().lower()
        if choice == "":
            raw_alert = _save_to_raw_alerts(parsed_json, label, status="classified")
            raw_alert_id = raw_alert.id if raw_alert else None
            dm.save_to_pending(message, exception, label, confidence, source, raw_message=raw_message, raw_alert_id=raw_alert_id)
            print(f"  [OK] Saved to pending_review and raw_alerts DB")
        elif choice == "s":
            print("  [SKIP] Skipped")
        elif choice == "q":
            print("  [OK] Exiting...")
            sys.exit(0)
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(all_labels):
                new_label = all_labels[idx]
                print(f"  [OK] Label changed: {label} -> {new_label}")
                raw_alert = _save_to_raw_alerts(parsed_json, new_label, status="classified")
                raw_alert_id = raw_alert.id if raw_alert else None
                dm.save_to_pending(message, exception, new_label, confidence, source, raw_message=raw_message, raw_alert_id=raw_alert_id)
                print(f"  [OK] Saved to pending_review and raw_alerts DB")
            else:
                print("  [ERR] Invalid choice -- skipped")
        else:
            print("  [ERR] Invalid -- skipped")
    except KeyboardInterrupt:
        print("\n  [OK] Exiting...")
        sys.exit(0)


def predict_message(raw_message: str, debug: bool = False):
    """
    Predict and display result for a single message.

    New concept:
      1. predictor.predict(raw) calls process_alert() internally → JSON {message, exception, http_code}
      2. result["parsed"] contains the structured JSON — no second call needed
      3. Display parsed JSON fields + prediction + zone routing
    """
    # process_alert() is called ONCE inside predictor.predict()
    # result["parsed"] gives us the structured JSON — no double call
    result = predictor.predict(raw_message, debug=debug)
    parsed_json = result.get("parsed", {})

    label      = result["label"]
    confidence = result["confidence"]
    source     = result["source"]
    reason     = result.get("reason", "")
    top3       = result["top3"]

    # ── Display: Parsed JSON fields ─────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"PARSED ALERT (JSON)")
    print(f"{'='*60}")
    print(f"  Message   : {parsed_json.get('message', '')[:200]}")
    print(f"  Exception : {parsed_json.get('exception', 'N/A')}")
    print(f"  HTTP Code : {parsed_json.get('http_code', 'N/A')}")
    if parsed_json.get('network'):
        print(f"  Network   : {parsed_json.get('network')}")

    # ── Display: Prediction ─────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"PREDICTION (from {source.upper()})")
    print(f"{'='*60}")
    print(f"  Label      : {label}")
    print(f"  Confidence : {confidence}%")
    if reason:
        print(f"  Reason     : {reason}")

    # ── Display: Zone routing ───────────────────────────────────────────────
    if confidence >= config.confidence_threshold_autosave and source == "sbert":
        zone = f"[OK] AUTO-SAVE  (>= {config.confidence_threshold_autosave}%)"
    elif confidence >= 40.0:
        zone = "[!] VALIDATE HUMAINE  (40-70% -> pending_review)"
    else:
        zone = "[!!] GROQ FALLBACK  (< 40% -> pending_review)"
    print(f"  Zone       : {zone}")

    print(f"\n  Top 3:")
    for i, item in enumerate(top3, 1):
        marker = ">>" if item["label"] == label else "  "
        print(f"  {marker} {i}. {item['label']}: {item['confidence']}%")

    if debug:
        features = result.get("features", {})
        print(f"\n{'─'*60}")
        print(f"  DEBUG: STRUCTURED FEATURES ({len(features)} non-zero)")
        print(f"{'─'*60}")
        for i, (name, value) in enumerate(features.items()):
            print(f"  [{i:02d}] {name:<25} : {value}")

    print(f"{'='*60}")

    # Step 3: Routing — save or send to pending_review
    confirm_and_save(raw_message, parsed_json, result)


def predict_from_file(file_path: str, debug: bool = False):
    """Predict labels for messages from a file."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read().strip()
    except Exception as e:
        print(f"[ERR] Failed to read file: {e}")
        sys.exit(1)

    import re

    # Split on alert boundaries: lines starting with Major/Minor/Reminder or *.php
    # This handles files with multiple alerts
    alert_boundary = re.compile(
        r'(?=^(?:Major outage|Minor outage|Reminder\s*::|[A-Za-z0-9_]+\.php\b))',
        re.MULTILINE | re.IGNORECASE,
    )
    parts = alert_boundary.split(content)
    messages = [p.strip() for p in parts if p.strip()]

    # Fallback: split on double newline if no boundaries found
    if not messages:
        messages = [m.strip() for m in content.split("\n\n") if m.strip()]

    if not messages:
        messages = [content]

    print(f"\nFound {len(messages)} message(s)\n")
    for i, message in enumerate(messages, 1):
        print(f"\n{'#'*60}")
        print(f"Message {i}/{len(messages)}")
        print(f"{'#'*60}")
        predict_message(message, debug=debug)


def interactive_mode():
    """Interactive prediction mode."""
    print(f"\n{'='*60}")
    print("INTERACTIVE MODE  (Ctrl+C to exit)")
    print(f"{'='*60}\n")
    try:
        while True:
            message = input("Alert: ").strip()
            if not message:
                continue
            predict_message(message)
    except KeyboardInterrupt:
        print("\n✓ Exiting...")
        sys.exit(0)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Alert Classifier Prediction")
    parser.add_argument('message', nargs='?', default=None, help="Alert message text")
    parser.add_argument('--file', type=str, help="File with one or more messages")
    parser.add_argument('--debug', action='store_true', help="Show structured feature values")
    args = parser.parse_args()

    if args.file:
        predict_from_file(args.file, args.debug)
    elif args.message:
        predict_message(args.message, args.debug)
    else:
        interactive_mode()
