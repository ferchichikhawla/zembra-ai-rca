"""
Test du Code Locator Agent — localisation précise du bug
"""
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent
from zembraRagAgent.rag_agent import RAGAgent
from agents.code_locator_agent import CodeLocatorAgent

# ── Étape 1 : Lire l'alerte ───────────────────────────────────────────────────
raw_alert = open(Path(__file__).parent.parent / "alert.txt", encoding="utf-8").read().strip()

print("=" * 80)
print("  ALERTE")
print("=" * 80)
print(raw_alert[:400])

# ── Étape 2 : Classifier ──────────────────────────────────────────────────────
print("\n" + "=" * 80)
print("  CLASSIFICATION")
print("=" * 80)

classifier = ClassifierAgent()
alert_data = classifier.classify(raw_alert)

print(f"Exception : {alert_data.get('exception')}")
print(f"Catégorie : {alert_data.get('classifier')}")
print(f"Service   : {alert_data.get('service_target')}")
print(f"Reasoning : {alert_data.get('reasoning')}")

# ── Étape 3 : RAG Agent ───────────────────────────────────────────────────────
print("\n" + "=" * 80)
print("  RAG AGENT — CHUNKS SÉLECTIONNÉS")
print("=" * 80)

rag_agent = RAGAgent()
rag_result = rag_agent.retrieve(alert_data, raw_alert)

print(f"Réseau   : {rag_result['network']}")
print(f"Mode     : {rag_result['mode']}")
print(f"Chunks   : {rag_result['chunk_count']}")

signals = rag_result.get('signals', {})
if signals.get('sql_table'):
    print(f"\nSignaux extraits :")
    print(f"  table      : {signals.get('sql_table')}")
    print(f"  null_col   : {signals.get('null_column')}")
    print(f"  json_fields: {signals.get('json_fields')}")
    print(f"  méthodes   : {signals.get('methods')}")

# ── Étape 4 : Code Locator Agent ──────────────────────────────────────────────
print("\n" + "=" * 80)
print("  CODE LOCATOR — LOCALISATION PRÉCISE DU BUG")
print("=" * 80)

locator = CodeLocatorAgent()
location = locator.locate(alert_data, rag_result, raw_alert)

# Afficher le résultat
if location.get("bug_message") and "Unable to locate" not in location["bug_message"]:
    print("\n🎯 BUG LOCALISÉ !")
    print("─" * 80)
    print(location["bug_message"])
    
    if location.get("explanation"):
        print(f"\n💡 EXPLICATION")
        print("─" * 80)
        print(location["explanation"])
    
    if location.get("fix"):
        print(f"\n🔧 FIX SUGGÉRÉ")
        print("─" * 80)
        print(location["fix"])

else:
    print("\n❌ Bug location non trouvée")
    print(f"Raison : {location.get('explanation', 'Unknown')}")

print("\n" + "=" * 80)
print("  RÉSUMÉ")
print("=" * 80)
print(f"✓ Classification : {alert_data.get('classifier')}")
print(f"✓ RAG Chunks     : {rag_result['chunk_count']} chunks analysés")
print(f"✓ Bug Location   : {'Trouvé' if location.get('bug_message') and 'Unable' not in location['bug_message'] else 'Non trouvé'}")

if location.get("bug_message") and "Unable" not in location["bug_message"]:
    print(f"\n🎯 {location['bug_message']}")
