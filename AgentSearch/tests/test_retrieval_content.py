"""
Test : Inspection du contenu récupéré par URL dans le RetrievalAgent
=====================================================================
Montre pour chaque URL Tavily :
  - titre
  - taille du raw_content
  - nombre de chunks générés
  - aperçu de chaque chunk (200 chars)
  - score final après reranking

Usage :
  python tests/test_retrieval_content.py
"""
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent
from agents.query_builder_agent import QueryBuilderAgent
from agents.retrieval_agent import RetrievalAgent
from utils.web_search_agent import WebSearchAgent

SEP  = "=" * 70
SEP2 = "-" * 70

# ── Étape 1 : Classifier ─────────────────────────────────────────────────────
alert_path = Path(__file__).parent.parent / "alert.txt"
alert = alert_path.read_text(encoding="utf-8").strip()

print(f"\n{SEP}")
print("  ÉTAPE 1 — CLASSIFICATION")
print(SEP)
classifier = ClassifierAgent()
classification = classifier.classify(alert)

# Si le LLM a échoué (timeout réseau), on injecte une classification manuelle
# basée sur le contenu connu de alert.txt pour que le test continue
if not classification.get("exception"):
    print("  [WARN] LLM indisponible — classification manuelle injectée depuis alert.txt")
    classification = {
        "exception":      "ThirdPartyAPIException",
        "message":        "Unable to fetch data from Better Business Bureau: Proxy Authentication Required",
        "file":           "/api/app/Http/Classes/APIClients/BbbAPI.php",
        "line":           82,
        "classifier":     "Infra Failure",
        "service_target": "Proxy Credentials",
        "confidence":     0.95,
        "reasoning":      "Proxy Authentication Required (407) — proxy credentials invalides ou expirés.",
        "extracted_signals": {
            "keywords":      ["php proxy 407 authentication", "laravel proxy credentials expired", "curl proxy auth required"],
            "http_codes":    ["407"],
            "sql_columns":   [],
            "service_names": [],
        },
    }

print(f"  exception  : {classification.get('exception')}")
print(f"  classifier : {classification.get('classifier')}")
print(f"  service    : {classification.get('service_target')}")

# ── Étape 2 : Queries ────────────────────────────────────────────────────────
print(f"\n{SEP}")
print("  ÉTAPE 2 — QUERIES")
print(SEP)
qb = QueryBuilderAgent()
qb_result = qb.build_queries(classification, raw_alert=alert)
queries = qb_result.get("queries", [])
for i, q in enumerate(queries, 1):
    print(f"  {i}. {q}")

# ── Étape 3 : Recherche brute Tavily (avant reranking) ───────────────────────
print(f"\n{SEP}")
print("  ÉTAPE 3 — CONTENU BRUT PAR URL (avant reranking)")
print(SEP)

web_agent = WebSearchAgent()

# Collecter tous les docs bruts groupés par URL
url_map: dict[str, list[dict]] = {}   # url → liste de chunks
query_map: dict[str, str] = {}        # url → query qui l'a trouvée

for q in queries:
    print(f"\n  [Tavily] Query: \"{q}\"")
    docs = web_agent.search(q)
    print(f"  → {len(docs)} chunks récupérés")

    for doc in docs:
        url = doc.get("url", "")
        if url not in url_map:
            url_map[url] = []
            query_map[url] = q
        url_map[url].append(doc)

# Affichage détaillé par URL
print(f"\n{SEP}")
print(f"  RÉSUMÉ : {len(url_map)} URLs uniques — {sum(len(v) for v in url_map.values())} chunks total")
print(SEP)

for i, (url, chunks) in enumerate(url_map.items(), 1):
    title = chunks[0].get("title", "(no title)")
    total_chars = sum(len(c.get("text", "")) for c in chunks)

    print(f"\n  [{i}] {url}")
    print(f"       Titre    : {title[:80]}")
    print(f"       Chunks   : {len(chunks)}  |  Chars total : {total_chars}")
    print(f"       Trouvé par query : \"{query_map[url]}\"")
    print(f"       Reliability : {chunks[0].get('reliability', '?')}")

    for j, chunk in enumerate(chunks, 1):
        text_preview = chunk.get("text", "")[:200].replace("\n", " ")
        print(f"\n       Chunk #{j} ({len(chunk.get('text',''))} chars) :")
        print(f"         {text_preview}...")

# ── Étape 4 : Reranking — scores finaux ──────────────────────────────────────
print(f"\n{SEP}")
print("  ÉTAPE 4 — SCORES APRÈS RERANKING")
print(SEP)

retriever = RetrievalAgent()
result = retriever.run(classification, qb_result)

chunks_ranked = result.get("chunks") or []
if not chunks_ranked:
    # to_dict doesn't expose chunks — use full_context preview
    print("\n  (chunks non exposés dans to_dict — aperçu du contexte assemblé)")
    print(f"\n{result.get('full_context', '')[:1000]}")
else:
    for i, chunk in enumerate(chunks_ranked, 1):
        print(f"\n  #{i} [{chunk.source_type}]  score={chunk.score:.3f}")
        print(f"       URL     : {chunk.url}")
        print(f"       BM25={chunk.bm25_score:.3f}  cosine={chunk.cosine_score:.3f}  heuristic={chunk.heuristic:.3f}")
        print(f"       Texte   : {chunk.text[:200].replace(chr(10), ' ')}...")

print(f"\n{SEP}")
print(f"  Sources finales ({len(result.get('sources_used', []))}) :")
for url in result.get("sources_used", []):
    print(f"    - {url}")
print(f"  Evidence chunks retenus : {result.get('evidence_count', 0)}")
print(SEP)
