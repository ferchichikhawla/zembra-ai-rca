"""
Test complet du pipeline A à Z avec vérifications à chaque étape
"""
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent
from agents.query_builder_agent import QueryBuilderAgent
from agents.retrieval_agent import RetrievalAgent
from zembraRagAgent.rag_agent import RAGAgent
from agents.code_locator_agent import CodeLocatorAgent
from agents.reasoning_agent import ReasoningAgent

# Lire l'alerte
alert_path = Path(__file__).parent.parent / "alert.txt"
raw_alert = alert_path.read_text(encoding="utf-8").strip()

print("=" * 80)
print("  TEST PIPELINE COMPLET A à Z")
print("=" * 80)

# ══════════════════════════════════════════════════════════════════════════════
# ÉTAPE 1 : CLASSIFIER AGENT
# ══════════════════════════════════════════════════════════════════════════════
print("\n[1/6] CLASSIFIER AGENT")
print("─" * 80)

classifier = ClassifierAgent()
classification = classifier.classify(raw_alert)

print(f"✓ Exception      : {classification.get('exception')}")
print(f"✓ Classifier     : {classification.get('classifier')}")
print(f"✓ Service Target : {classification.get('service_target')}")
print(f"✓ Confidence     : {classification.get('confidence')}")

# Vérifications
assert classification.get('classifier') == 'Parser Error', "❌ Classifier devrait être 'Parser Error'"
assert 'Glassdoor' in classification.get('service_target', ''), "❌ Service target devrait contenir 'Glassdoor'"
print("✅ Classifier Agent : OK")

# ══════════════════════════════════════════════════════════════════════════════
# ÉTAPE 2 : QUERY BUILDER AGENT
# ══════════════════════════════════════════════════════════════════════════════
print("\n[2/6] QUERY BUILDER AGENT")
print("─" * 80)

query_builder = QueryBuilderAgent()
queries = query_builder.build_queries(classification, raw_alert=raw_alert)

print(f"✓ Queries générées : {len(queries) if isinstance(queries, list) else 'N/A'}")
if isinstance(queries, list):
    for i, q in enumerate(queries[:3], 1):
        print(f"  [{i}] {q[:80]}...")
elif isinstance(queries, dict) and 'queries' in queries:
    for i, q in enumerate(queries['queries'][:3], 1):
        print(f"  [{i}] {q[:80]}...")

print("✅ Query Builder Agent : OK")

# ══════════════════════════════════════════════════════════════════════════════
# ÉTAPE 3a : RETRIEVAL AGENT (Web Search)
# ══════════════════════════════════════════════════════════════════════════════
print("\n[3a/6] RETRIEVAL AGENT (Web Search)")
print("─" * 80)

retriever = RetrievalAgent()
web_context = retriever.run(classification, queries)

print(f"✓ Evidence count : {web_context.get('evidence_count', 0)}")
print(f"✓ Sources used   : {len(web_context.get('sources_used', []))}")
print(f"✓ Context length : {len(web_context.get('full_context', ''))} chars")

print("✅ Retrieval Agent : OK")

# ══════════════════════════════════════════════════════════════════════════════
# ÉTAPE 3b : RAG AGENT
# ══════════════════════════════════════════════════════════════════════════════
print("\n[3b/6] RAG AGENT")
print("─" * 80)

rag_agent = RAGAgent()
rag_result = rag_agent.retrieve(classification, raw_alert)

print(f"✓ Network     : {rag_result.get('network')}")
print(f"✓ Mode        : {rag_result.get('mode')}")
print(f"✓ Chunk count : {rag_result.get('chunk_count')}")

signals = rag_result.get('signals', {})
if signals:
    print(f"✓ Signals     :")
    print(f"  - Table     : {signals.get('sql_table')}")
    print(f"  - Column    : {signals.get('null_column')}")
    print(f"  - JSON      : {signals.get('json_fields')}")
    print(f"  - Methods   : {signals.get('methods')}")

# Vérifications
assert rag_result.get('network') == 'glassdoor', "❌ Network devrait être 'glassdoor'"
assert rag_result.get('chunk_count', 0) > 0, "❌ Devrait avoir au moins 1 chunk"
assert signals.get('null_column') == 'name', "❌ null_column devrait être 'name'"
print("✅ RAG Agent : OK")

# ══════════════════════════════════════════════════════════════════════════════
# ÉTAPE 4 : CODE LOCATOR AGENT
# ══════════════════════════════════════════════════════════════════════════════
print("\n[4/6] CODE LOCATOR AGENT")
print("─" * 80)

code_locator = CodeLocatorAgent()
code_location = code_locator.locate(classification, rag_result, raw_alert)

print(f"✓ Bug message   : {code_location.get('bug_message', 'N/A')[:80]}...")
print(f"✓ Explanation   : {code_location.get('explanation', 'N/A')[:80]}...")
print(f"✓ Fix suggested : {code_location.get('fix', 'N/A')[:80]}...")

# Vérifications
bug_msg = code_location.get('bug_message', '')
assert 'Unable' not in bug_msg, "❌ Code Locator n'a pas trouvé le bug"
assert 'setAttributes' in bug_msg, "❌ Bug message devrait mentionner setAttributes"
assert '??' in code_location.get('fix', ''), "❌ Fix devrait contenir l'opérateur ??"
print("✅ Code Locator Agent : OK")

# ══════════════════════════════════════════════════════════════════════════════
# ÉTAPE 5 : MERGE CONTEXTS
# ══════════════════════════════════════════════════════════════════════════════
print("\n[5/6] MERGE CONTEXTS")
print("─" * 80)

# Simuler la fusion comme dans l'orchestrator
code_location_msg = "\n".join([
    code_location["bug_message"],
    f"Explanation: {code_location.get('explanation', '')}",
    f"Fix: {code_location.get('fix', '')}"
])

context = {
    "full_context": "...",  # Simplifié pour le test
    "code_location_message": code_location_msg,
    "bug_located": bool(code_location.get("bug_message") and "Unable" not in code_location["bug_message"]),
    "rag_network": rag_result.get("network"),
    "rag_chunks": rag_result.get("chunk_count", 0),
    "web_evidence": web_context.get("evidence_count", 0),
}

print(f"✓ Bug located          : {context['bug_located']}")
print(f"✓ Code location message: {len(context['code_location_message'])} chars")
print(f"✓ RAG chunks           : {context['rag_chunks']}")
print(f"✓ Web evidence         : {context['web_evidence']}")

# Vérifications
assert context['bug_located'] == True, "❌ Bug devrait être localisé"
assert len(context['code_location_message']) > 0, "❌ Code location message ne devrait pas être vide"
print("✅ Merge Contexts : OK")

# ══════════════════════════════════════════════════════════════════════════════
# ÉTAPE 6 : REASONING AGENT
# ══════════════════════════════════════════════════════════════════════════════
print("\n[6/6] REASONING AGENT")
print("─" * 80)

alert_data = {
    **classification,
    "raw_alert": raw_alert,
}

reasoner = ReasoningAgent()
rca = reasoner.reason(alert_data, context)

print(f"✓ Root cause        : {rca.get('root_cause', 'N/A')[:80]}...")
print(f"✓ Bug type          : {rca.get('bug_type', 'N/A')}")
print(f"✓ Technical analysis: {rca.get('technical_analysis', 'N/A')[:80]}...")
print(f"✓ Practical actions : {len(rca.get('practical_actions', []))} actions")
print(f"✓ Roadmap steps     : {len(rca.get('prioritized_roadmap', []))} steps")

# Vérifications
assert rca.get('root_cause'), "❌ Root cause ne devrait pas être vide"
assert rca.get('bug_type') in ['CODE BUG', 'SYSTEM BUG'], "❌ Bug type invalide"
print("✅ Reasoning Agent : OK")

# ══════════════════════════════════════════════════════════════════════════════
# RÉSUMÉ FINAL
# ══════════════════════════════════════════════════════════════════════════════
print("\n" + "=" * 80)
print("  RÉSUMÉ DU TEST PIPELINE")
print("=" * 80)

print("\n✅ Toutes les étapes ont réussi !")
print(f"\n📊 Statistiques :")
print(f"  • Classification  : {classification.get('classifier')}")
print(f"  • RAG Chunks      : {rag_result.get('chunk_count')}")
print(f"  • Bug Localisé    : {context['bug_located']}")
print(f"  • Web Evidence    : {web_context.get('evidence_count', 0)}")
print(f"  • Bug Type        : {rca.get('bug_type')}")

print(f"\n🎯 Bug identifié :")
print(f"  {code_location.get('bug_message')}")

print(f"\n🔧 Fix suggéré :")
print(f"  {code_location.get('fix')}")

print("\n" + "=" * 80)
print("  ✅ PIPELINE COMPLET VÉRIFIÉ ET FONCTIONNEL")
print("=" * 80)
