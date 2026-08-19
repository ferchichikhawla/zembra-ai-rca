import sys
import json
from pathlib import Path

# Racine du projet
sys.path.insert(0, str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent
from zembraRagAgent.rag_agent import RAGAgent

# ── Étape 1 : lire l'alerte ───────────────────────────────────────────────────
raw_alert = open(Path(__file__).parent.parent / "alert.txt", encoding="utf-8").read().strip()

print("=" * 60)
print("  ALERTE")
print("=" * 60)
print(raw_alert[:300])

# ── Étape 2 : classifier ──────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("  CLASSIFICATION")
print("=" * 60)

classifier   = ClassifierAgent()
alert_data   = classifier.classify(raw_alert)

print(json.dumps(alert_data, indent=2, ensure_ascii=False))

# ── Étape 3 : RAG Agent ───────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("  RAG AGENT — CHUNKS SÉLECTIONNÉS")
print("=" * 60)

rag   = RAGAgent()
result = rag.retrieve(alert_data, raw_alert)

print(f"\nRéseau   : {result['network']}")
print(f"Mode     : {result['mode']}")
print(f"Chunks   : {result['chunk_count']}")

# Afficher signaux extraits
signals = result.get('signals', {})
if signals.get('sql_table'):
    print(f"\nSignaux extraits :")
    print(f"  table      : {signals.get('sql_table')}")
    print(f"  null_col   : {signals.get('null_column')}")
    print(f"  json_fields: {signals.get('json_fields')}")
    print(f"  méthodes   : {signals.get('methods')}")

# Afficher chaque chunk avec son code PHP
print("\n" + "=" * 60)
for chunk in result['chunks']:
    name      = chunk.get('name', chunk.get('chunk_id', ''))
    file_path = chunk.get('file_path', '')
    lines     = chunk.get('lines', '')
    sig       = chunk.get('signature', '')
    desc      = chunk.get('description', '')
    code      = chunk.get('code', '')

    print(f"\n{'─'*60}")
    print(f"  METHOD : {name}()  [L{lines}]")
    print(f"  FILE   : {file_path}")
    if sig:
        print(f"  SIG    : {sig}")
    print(f"  PURPOSE: {desc}")

    if code:
        print(f"\n  CODE PHP :")
        print("  " + "\n  ".join(code.split("\n")))
    else:
        print("  [pas de code dans le chunk]")
