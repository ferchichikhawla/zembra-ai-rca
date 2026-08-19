import sys
import json
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent
from agents.query_builder_agent import QueryBuilderAgent
from agents.retrieval_agent import RetrievalAgent
from agents.reasoning_agent import ReasoningAgent

# Lire l'alerte depuis le répertoire parent
alert_path = Path(__file__).parent.parent / "alert.txt"
alert = alert_path.read_text(encoding="utf-8").strip()

# Étape 1 : Classification
print("=== ÉTAPE 1 : CLASSIFICATION ===")
classifier = ClassifierAgent()
classification = classifier.classify(alert)
print(f"  exception : {classification.get('exception')}")
print(f"  classifier: {classification.get('classifier')}")
print(f"  service   : {classification.get('service_target')}")

# Étape 2 : Query Builder
print("\n=== ÉTAPE 2 : QUERY BUILDER ===")
query_builder = QueryBuilderAgent()
queries_result = query_builder.build_queries(classification, raw_alert=alert)
queries = queries_result.get("queries", [])
for i, q in enumerate(queries, 1):
    print(f"  {i}. {q}")

# Étape 3 : Retrieval
print("\n=== ÉTAPE 3 : RETRIEVAL ===")
retriever = RetrievalAgent()
context = retriever.run(classification, queries_result)
print(f"  Sources   : {len(context.get('sources_used', []))}")
print(f"  Chunks    : {context.get('evidence_count', 0)}")
for url in context.get("sources_used", []):
    print(f"    - {url}")

# Étape 4 : Reasoning
print("\n=== ÉTAPE 4 : REASONING (RCA) ===")
reasoner = ReasoningAgent()
rca = reasoner.reason(classification, context)

print(f"\n  ROOT CAUSE :\n  {rca.get('root_cause')}")

print(f"\n  ANALYSE TECHNIQUE :\n  {rca.get('technical_analysis', '')[:300]}...")

print(f"\n  ACTIONS PRATIQUES ({len(rca.get('practical_actions', []))}) :")
for act in rca.get("practical_actions", []):
    print(f"    $ {act.get('command')}")
    print(f"      → {act.get('explanation')}")

print(f"\n  ROADMAP ({len(rca.get('prioritized_roadmap', []))}) :")
for step in rca.get("prioritized_roadmap", []):
    print(f"    {step.get('step')} : {step.get('action')}")

emergency = rca.get("emergency_actions", [])
if emergency:
    print(f"\n  ACTIONS D'URGENCE ({len(emergency)}) :")
    for emg in emergency:
        print(f"    ⚠ {emg.get('command')}")
        print(f"      risque : {emg.get('risk')}")
