import json
import os
import sys
import time
from pathlib import Path

# Force UTF-8 output on Windows (avoids UnicodeEncodeError with cp1252 terminals)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import pika

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent))

from core.predictor import Predictor
from core.dataset_manager import DatasetManager
from db.alert_manager import AlertManager
from utils.agent_cleaning import process_alert as _clean_and_parse
from utils.config import get_config


def _load_env():
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        os.environ.setdefault(k.strip(), v.strip())
        except Exception:
            pass


_load_env()

# Configuration
config = get_config()
RABBITMQ_URL = os.environ.get("RABBITMQ_URL", "amqp://admin:admin@localhost:5672")
DB_URL = config.build_db_url()

# Initialize components
print("Loading model...")
predictor = Predictor(model_path=config.model_path)
alert_manager = AlertManager(db_url=DB_URL)
dm = DatasetManager(
    dataset_path=config.dataset_path,
    pending_path=config.pending_path,
    confidence_threshold_autosave=config.confidence_threshold_autosave,
)
print(f" Model loaded: {config.model_path}")
print(f"Database: {DB_URL}")
print(f"Alert parser: utils.agent_cleaning")


def process_alert(message: str, alert_source: str = "rabbitmq"):
    """
    Process a single alert:
    1. Parse and extract fields
    2. Save to raw_alerts (BEFORE cleaning)
    3. Classify
    4. Update raw_alerts with label
    5. Save to alerts (AFTER classification)
    """
    print(f"\n{'='*60}")
    print(f"PROCESSING ALERT")
    print(f"{'='*60}")
    
    # ------------------------------------------------------------------
    # STEP 1: Parse raw message with agent_cleaning (LLM-first pipeline)
    # ------------------------------------------------------------------
    parsed = _clean_and_parse(message)

    print(f"\n[1/4] Parsed fields (agent_cleaning):")
    print(f"  Network        : {parsed.get('network', '[EMPTY]')}")
    print(f"  Message        : {parsed.get('message', '[EMPTY]')[:80]}...")
    print(f"  Raw exists     : {bool(parsed.get('raw_message'))}")
    print(f"  Parsed keys    : {list(parsed.keys())}")
    print(f"  Server Time    : {parsed.get('server_time')}")
    print(f"  Source File    : {parsed.get('file', '')}")
    print(f"  Exception Code : {parsed.get('exception_code', '0')}")
    print(f"  HTTP Code      : {parsed.get('http_code', '0')}")
    print(f"  Exception Type : {parsed.get('exception', 'Error')}")
    print(f"  Severity       : {parsed.get('severity', 'major')}")

    # STEP 2: Classify with SBERT
    result = predictor.predict(message)

    label = result["label"]
    confidence = result["confidence"]
    source = result["source"]
    # Use the exception from the predictor result (from agent_cleaning)
    exception_from_predictor = result.get("exception", "")

    # Merge: prefer predictor exception (more accurate), fallback to parsed
    final_exception_type = exception_from_predictor or parsed.get("exception") or "Error"

    print(f"\n[2/4] Classification:")
    print(f"  Label          : {label}")
    print(f"  Confidence     : {confidence}%")
    print(f"  Source         : {source}")
    print(f"  Exception      : {final_exception_type}")

    is_auto_save = (confidence >= 70 and source == "sbert")

    if is_auto_save:
        # STEP 3: Save to raw_alerts (duplicate → increments occurence_count)
        # Use raw_message (original complete message) for database storage
        network_value = parsed.get('network', '') or parsed.get('network') or ''
        if not network_value:
            print(f"  WARNING: Network is empty! Parsed keys: {list(parsed.keys())}")
        
        raw_alert = alert_manager.save_raw_alert(
            message=parsed.get('raw_message', message),
            network=network_value if network_value else None,
            service=parsed.get('service'),
            server_time=parsed.get("server_time"),
            source_file=parsed.get('file', ''),
            exception_code=parsed.get('exception_code', '0'),
            http_code=int(parsed.get('http_code') or 0),
            exception_type=final_exception_type,
            severity=parsed.get('severity', 'major'),
            alert_source=alert_source,
        )
        alert_manager.update_raw_alert_label(raw_alert.id, label, status="classified")
        print(f"\n[3/4] Saved to raw_alerts (ID: {raw_alert.id}, occurrences: {raw_alert.occurence_count}, status: classified)")

        # STEP 4: Decision based on confidence/precision
        print(f"\n[4/4] Decision based on confidence ({confidence}%):")
        print("  HIGH CONFIDENCE (>= 70%): Auto-classified and saved.")
        print("\n[OK] Alert processed successfully (auto-classified)")
        return raw_alert

    # Low/Medium confidence -> only save to pending file (not in raw_alerts MySQL)
    print(f"\n[3/4] Skipped raw_alerts database insertion (will save after manual review)")

    # STEP 4: Decision based on confidence/precision
    print(f"\n[4/4] Decision based on confidence ({confidence}%):")
    if confidence >= 70:
        print(f" HIGH CONFIDENCE (>= 70%) but source is '{source}': Saved to pending.")
    elif 40 <= confidence < 70:
        print("   MEDIUM CONFIDENCE (40-70%): Saved to pending.")
    else:
        print(" LOW CONFIDENCE (< 40%): Saved to pending.")

    saved = dm.save_to_pending(
        message=message,
        exception=final_exception_type,
        label=label,
        confidence=confidence,
        source=source,
        raw_alert_id=None,
    )

    status = "ok" if saved else "error"
    print(f"  Saved to pending_review ({status})")
    print("\n[OK] Alert processed successfully")

    return None


def callback(ch, method, properties, body):
    """RabbitMQ message callback."""
    try:
        data = json.loads(body)
        text = data.get("text", data.get("message", ""))
        ts = data.get("ts", "")
        
        print(f"\n{'#'*60}")
        print(f"NEW ALERT (ts: {ts})")
        print(f"{'#'*60}")
        print(f"Raw message: {text[:200]}{'...' if len(text) > 200 else ''}")
        
        # Process alert
        process_alert(text, alert_source="rabbitmq")
        
        # En cas de succès, on confirme la réception du message
        ch.basic_ack(delivery_tag=method.delivery_tag)
        print("  [OK] Message acknowledged (ACK)")
        
    except json.JSONDecodeError as e:
        print(f" JSON decode error: {e}")
        # Si le JSON est corrompu, on fait ACK pour le supprimer de la file (inutile de retenter)
        ch.basic_ack(delivery_tag=method.delivery_tag)
        print("  [WARN] Malformed JSON message discarded (ACK)")
    except Exception as e:
        print(f" Processing error: {e}")
        import traceback
        traceback.print_exc()
        # En cas d'erreur de traitement (BD, ML, etc.), on rejette le message et on le remet dans la file
        ch.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
        print("  [ERROR] Message returned to queue (NACK + requeue)")


def run_forever() -> None:
    """
    Robust loop: heartbeat + auto-reconnect.
    """
    while True:
        try:
            params = pika.URLParameters(RABBITMQ_URL)
            params.heartbeat = int(os.environ.get("RABBITMQ_HEARTBEAT", "300"))
            params.blocked_connection_timeout = float(os.environ.get("RABBITMQ_BLOCKED_TIMEOUT", "120"))

            conn = pika.BlockingConnection(params)
            ch = conn.channel()
            ch.queue_declare(queue="alerts", durable=True)
            ch.basic_qos(prefetch_count=1)
            """auto Ack """
            ch.basic_consume(queue="alerts", on_message_callback=callback)

            print("\n" + "="*60)
            print("WORKER STARTED - Waiting for alerts...")
            print("="*60)
            ch.start_consuming()
            
        except pika.exceptions.AMQPHeartbeatTimeout as e:
            print(f"RabbitMQ heartbeat timeout: {e} — reconnecting in 3s")
            time.sleep(3)
        except pika.exceptions.AMQPConnectionError as e:
            print(f"RabbitMQ connection error: {e} — reconnecting in 3s")
            time.sleep(3)
        except KeyboardInterrupt:
            print("Stopping worker.")
            return
        except Exception as e:
            print(f"Worker error: {e} — reconnecting in 3s")
            time.sleep(3)


if __name__ == "__main__":
    run_forever()
