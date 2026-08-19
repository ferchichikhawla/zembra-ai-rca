import sys
import json
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Charger les variables d'environnement
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent
from agents.query_builder_agent import QueryBuilderAgent
from agents.retrieval_agent import RetrievalAgent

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

print(f"\n  Sources trouvées ({len(context.get('sources_used', []))}) :")
for url in context.get("sources_used", []):
    print(f"    - {url}")

print(f"\n  Evidence chunks : {context.get('evidence_count', 0)}")
print(f"  Queries lancées : {context.get('query_count', 0)}")

# Afficher les scores détaillés de chaque chunk
print("\n=== SCORES PAR CHUNK ===")
for i, chunk in enumerate(context.get("chunks", []), 1):
    print(f"\n  #{i} [{chunk.source_type}]")
    print(f"       final   : {chunk.score:.3f}  |  bm25={chunk.bm25_score:.3f}  cosine={chunk.cosine_score:.3f}  heuristic={chunk.heuristic:.3f}")
    print(f"       url     : {chunk.url}")
    print(f"       texte   : {chunk.text[:100]}...")

print("\n=== APERÇU DU CONTEXTE (500 chars) ===")
print(context.get("full_context", "")[:500])
