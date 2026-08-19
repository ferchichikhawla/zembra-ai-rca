"""
Validation humaine des alertes en attente.
Usage: python validate_pending.py
"""
import pandas as pd
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from utils.config import get_config
from utils.agent_cleaning import process_alert
from utils.cleaning import clean_message, _extract_exception
from db.alert_manager import AlertManager

config = get_config()
PENDING_PATH = config.pending_path
DATASET_PATH = config.dataset_path
DB_URL = config.build_db_url()

def _get_exception(row, raw_message: str) -> str:
    exc = row.get("exception")
    if exc and not (isinstance(exc, float) and pd.isna(exc)) and str(exc).strip() not in ("", "nan", "error", "Error"):
        return str(exc).strip()

    # 2. [EXC] 
    cleaned = row.get("message")
    if cleaned and not (isinstance(cleaned, float) and pd.isna(cleaned)):
        tag = __import__('re').search(r'\[EXC\]\s*([A-Z]\w+)', str(cleaned))
        if tag:
            candidate = tag.group(1)
            if candidate not in ("Error", "Exception"):
                return candidate

    extracted = _extract_exception(raw_message)
    return extracted or "Error"


def _save_to_dataset(raw_message: str, row, label: str, alert_manager):
    """Save a validated pending alert to dataset and DB."""
    import re

    parsed = process_alert(raw_message)

    # --- Exception: read from pending row ---
    exception = _get_exception(row, raw_message)

    # --- HTTP Code: extract from parser ---
    http_code = int(parsed.get("http_code") or 0)

    # --- Cleaned message: use stored value or re-clean ---
    cleaned_message = row.get("message")
    if cleaned_message is None or (isinstance(cleaned_message, float) and pd.isna(cleaned_message)):
        cleaned_message = clean_message(raw_message, use_ollama=True)
    cleaned_message = str(cleaned_message)
    # Strip [EXC] tag (exception is a separate column)
    cleaned_message = re.sub(r'\s*\[EXC\]\s*\S+', '', cleaned_message).strip()

    # --- Append to dataset ---
    ds = pd.read_excel(DATASET_PATH, engine='openpyxl')

    # Build new row — match existing columns exactly
    new_entry = {}
    for col in ds.columns:
        col_lower = col.lower().strip()
        if col_lower == "message":
            new_entry[col] = cleaned_message
        elif col_lower == "exception":
            new_entry[col] = exception if exception else "Error"
        elif col_lower in ("http code", "http_code"):
            new_entry[col] = http_code
        elif col_lower == "label":
            new_entry[col] = label
        elif col_lower in ("bug", "bug classification"):
            new_entry[col] = 'CODE BUG' if label == 'Parser Error' else 'SYSTEM BUG'
        else:
            new_entry[col] = ""

    ds = pd.concat([ds, pd.DataFrame([new_entry])], ignore_index=True)
    ds.to_excel(DATASET_PATH, index=False, engine='openpyxl')
    print(f"  ✓ Saved to dataset — HTTP Code: {http_code}, Exception: {exception}")

    # --- Save to raw_alerts DB — update existing or create new ---
    if alert_manager:
        try:
            raw_alert_id = row.get("raw_alert_id")
            try:
                if raw_alert_id in (None, "", "nan", "NaN") or (isinstance(raw_alert_id, float) and pd.isna(raw_alert_id)):
                    raw_alert_id = None
                else:
                    raw_alert_id = int(float(raw_alert_id))
            except (ValueError, TypeError):
                raw_alert_id = None

            if raw_alert_id:
                alert_manager.update_raw_alert_label(raw_alert_id, label, status="classified")
                print(f"  ✓ Updated raw_alerts DB (ID: {raw_alert_id}, label: {label}, status: classified)")
            else:
                raw_alert = alert_manager.save_raw_alert(
                    message=raw_message,
                    network=parsed.get("network", ""),
                    server_time=parsed.get("server_time"),
                    source_file=parsed.get("file", ""),
                    exception_code=parsed.get("exception_code", "0"),
                    http_code=http_code,
                    exception_type=exception or "Error",
                    severity=parsed.get("severity", "major"),
                    alert_source="pending_review",
                )
                alert_manager.update_raw_alert_label(raw_alert.id, label, status="classified")
                if raw_alert.occurence_count > 1:
                    print(f"  ✓ Updated raw_alerts occurrence #{raw_alert.occurence_count} (ID: {raw_alert.id}, label: {label})")
                else:
                    print(f"  ✓ Saved to raw_alerts DB (ID: {raw_alert.id}, label: {label})")
        except Exception as e:
            print(f"  ⚠ DB save skipped: {e.__class__.__name__}: {e}")
    else:
        print(f"  ⚠ DB not connected — raw_alerts not updated")

def main():
    try:
        df = pd.read_excel(PENDING_PATH, engine='openpyxl')
    except FileNotFoundError:
        print("No pending alerts.")
        return

    # MySQL is optional — validate_pending works without DB
    alert_manager = None
    try:
        alert_manager = AlertManager(db_url=DB_URL)
        print(f"✓ DB connected: {DB_URL.split('@')[-1]}")
    except Exception as e:
        print(f"⚠ DB not available ({e.__class__.__name__}) — saving to Excel only")

    # Ensure 'validated' column exists
    if "validated" not in df.columns:
        df["validated"] = None

    # Filter for non-validated alerts (NaN, False, 0, empty string)
    pending = df[
        df["validated"].isna()
        | (df["validated"].astype(str).str.upper().isin(["FALSE", "0", ""]))
    ]
    print(f"{len(pending)} alerts to validate\n")

    approved = 0
    for idx, row in pending.iterrows():
        # Resolve raw_message
        raw_message = row.get("raw_message")
        if raw_message is None or (isinstance(raw_message, float) and pd.isna(raw_message)):
            raw_message = row.get("message")
        raw_message = str(raw_message)

        # Show exception in the prompt so the user can verify it
        exception_display = _get_exception(row, raw_message)

        print(f"{'─'*60}")
        print(f"  Message    : {raw_message[:80]}")
        print(f"  Exception  : {exception_display}")
        print(f"  Label      : {row['label']}  ({row['confidence']}%  [{row['source']}])")
        choice = input("  Approve? (y/n/label to correct): ").strip().lower()

        if choice == "y":
            df.at[idx, "validated"] = 1.0
            _save_to_dataset(raw_message, row, row["label"], alert_manager)
            approved += 1

        elif choice == "n":
            df.at[idx, "validated"] = 1.0  # rejected

        elif choice:
            # User typed a corrected label
            df.at[idx, "label"]     = choice
            df.at[idx, "validated"] = 1.0
            _save_to_dataset(raw_message, row, choice, alert_manager)
            approved += 1

    df.to_excel(PENDING_PATH, index=False, engine='openpyxl')
    if alert_manager:
        alert_manager.close()
    print(f"\n{approved} alerts added to dataset.")
    if approved > 0:
        print("Run 'python train_new.py' to retrain.")


if __name__ == "__main__":
    main()
