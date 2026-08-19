import sys
import json
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent
from agents.query_builder_agent import QueryBuilderAgent

classifier    = ClassifierAgent()
query_builder = QueryBuilderAgent()

# Lire l'alerte depuis le répertoire parent
alert_path = Path(__file__).parent.parent / "alert.txt"

ALERTS = {
    "alert": alert_path.read_text(encoding="utf-8").strip(),
}

for label, alert in ALERTS.items():
    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"{'='*60}")
    classification = classifier.classify(alert)
    exc = classification.get('exception') if classification else None
    msg = classification.get('message') if classification else None
    print(f"  exception : {exc}")
    print(f"  message   : {(msg or '')[:80]}")

    result = query_builder.build_queries(classification, raw_alert=alert)
    queries = result.get("queries", [])
    print(f"\n  REQUÊTES ({len(queries)}) :")
    for i, q in enumerate(queries, 1):
        print(f"    {i}. {q}")
