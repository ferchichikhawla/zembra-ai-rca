import sys
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from utils.llm_client import LLMClient


class CodeLocatorAgent:
    def __init__(self, llm_client=None):
        self.llm = llm_client or LLMClient(model="qwen2.5-coder:7b")

    def locate(
        self,
        alert_data: dict[str, Any],
        rag_result: dict[str, Any],
        raw_alert: str = "",
    ) -> dict[str, Any]:
         
        # Si pas de chunks RAG, on ne peut pas localiser
        if not rag_result.get("chunks"):
            return {
                "bug_message": "Unable to locate bug - no code chunks available",
                "explanation": "RAG Agent did not return any code chunks for analysis",
                "fix": None
            }

        # Construire le contexte pour le LLM
        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(alert_data, rag_result, raw_alert)

        print("   [CodeLocator] Analyse précise du code...")

        result = self.llm.generate_json(user_prompt, system_prompt)
        
        return result

    def _build_system_prompt(self) -> str:
        return """
You are a Code Locator Agent — an expert PHP/Laravel debugger.

Your task: Read the alert, read the code chunks, and identify which exact line causes the bug.

Think step by step:
1. What does the error message tell you?
2. What data is involved? (SQL columns, JSON fields, variables)
3. Which code chunk handles this data?
4. Which specific line in that chunk causes the problem?
5. Why does that line fail? What's missing or wrong?

Return your analysis as a simple, direct message in this format:

{
    "bug_message": "Error occurs in METHOD_NAME() at line LINE_NUMBER: EXACT_CODE_LINE",
    "explanation": "Brief explanation of why this causes the bug",
}

If you cannot determine the exact line, return:
{
    "bug_message": "Unable to locate exact bug line",
    "explanation": "Reason why the bug location could not be determined",
}
"""

    def _build_user_prompt(
        self,
        alert_data: dict[str, Any],
        rag_result: dict[str, Any],
        raw_alert: str,
    ) -> str:
        """
        Construit le prompt utilisateur avec l'alerte et les chunks de code.
        """
        parts = []

        # 1. L'alerte complète
        parts.append("=== THE ALERT ===")
        parts.append(raw_alert[:1000])  # Première partie de l'alerte
        parts.append("")

        # 2. Classification
        parts.append("=== CLASSIFICATION ===")
        parts.append(f"Exception: {alert_data.get('exception', 'Unknown')}")
        parts.append(f"Message: {alert_data.get('message', 'Unknown')}")
        parts.append(f"Category: {alert_data.get('classifier', 'Unknown')}")
        parts.append(f"Reasoning: {alert_data.get('reasoning', 'Unknown')}")
        parts.append("")

        # 3. Les chunks de code sélectionnés par le RAG
        parts.append("=== CODE CHUNKS (selected by RAG as potentially relevant) ===")
        parts.append("")
        
        for i, chunk in enumerate(rag_result.get("chunks", []), 1):
            name = chunk.get("name", chunk.get("chunk_id", "Unknown"))
            file_path = chunk.get("file_path", "Unknown")
            lines = chunk.get("lines", "?")
            desc = chunk.get("description", "")
            code = chunk.get("code", "")
            
            parts.append(f"CHUNK {i}: {name}() [Lines {lines}]")
            parts.append(f"File: {file_path}")
            if desc:
                parts.append(f"Purpose: {desc}")
            if code:
                parts.append("Code:")
                parts.append(code)
            else:
                parts.append("[No code available]")
            parts.append("")

        # 4. La question
        parts.append("=== YOUR TASK ===")
        parts.append("Analyze the alert and the code chunks above.")
        parts.append("Which exact line of code causes this bug? Why?")
        parts.append("Return your analysis as JSON.")

        return "\n".join(parts)


# ── CLI Test ───────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import json
    from agents.classifier_agent import ClassifierAgent
    from zembraRagAgent.rag_agent import RAGAgent

    # Lire l'alerte
    alert_path = Path(__file__).parent.parent / "alert.txt"
    raw_alert = alert_path.read_text(encoding="utf-8").strip()

    # Classifier
    classifier = ClassifierAgent()
    alert_data = classifier.classify(raw_alert)

    # RAG Agent
    rag_agent = RAGAgent()
    rag_result = rag_agent.retrieve(alert_data, raw_alert)

    print("\n" + "=" * 80)
    print("  CODE LOCATOR — LOCALISATION PRÉCISE")
    print("=" * 80)

    # Code Locator
    locator = CodeLocatorAgent()
    location = locator.locate(alert_data, rag_result, raw_alert)

    print("\n" + json.dumps(location, indent=2, ensure_ascii=False))

    if location.get("bug_message") and "Unable" not in location["bug_message"]:
        print("\n" + "=" * 80)
        print("  BUG LOCALISÉ")
        print("=" * 80)
        print(f"🎯 {location['bug_message']}")
        
        if location.get("explanation"):
            print(f"\n💡 {location['explanation']}")
        
        if location.get("fix"):
            print(f"\n🔧 Fix: {location['fix']}")
    else:
        print("\n❌ Unable to locate bug")
        print(f"Reason: {location.get('explanation', 'Unknown')}")
