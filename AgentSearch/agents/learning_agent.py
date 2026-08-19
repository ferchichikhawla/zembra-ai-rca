import json
import os
from datetime import datetime, timezone
from pathlib import Path

try:
    import pymongo
except ImportError:
    pymongo = None

class LearningAgent:
    """
    MongoDB-backed memory for validated RCA cases.
    """

    def __init__(self, legacy_json_path="data/knowledge_base.json"):
        self.legacy_json_path = Path(legacy_json_path)
        self.client = None
        self.db = None
        self.collection = None
        
        if pymongo:
            mongo_uri = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")
            try:
                self.client = pymongo.MongoClient(
                    mongo_uri, 
                    tls=True, 
                    tlsAllowInvalidCertificates=True,
                    serverSelectionTimeoutMS=2000
                )
                # Verify connection immediately
                self.client.admin.command('ping')
                self.db = self.client["sre_agents"]
                self.collection = self.db["approved_cases"]
                self._migrate_legacy_json_once()
            except Exception as e:
                print(f"[Learning] Erreur connexion MongoDB (fallback local/offline): {e}")
                self.client = None
                self.db = None
                self.collection = None

    def learn(self, report, feedback=None):
        """Save a confirmed report in MongoDB."""
        if self.collection is None:
            print("[Learning] MongoDB indisponible pour la sauvegarde.")
            return

        try:
            feedback = feedback or {}
            alert = report.get("alert", {})
            rca = report.get("rca", {})
            training_input = {
                "exception":       alert.get("exception"),
                "message":         alert.get("message"),
                "file":            alert.get("file"),
                "line":            alert.get("line"),
                "classifier":      alert.get("classifier"),
                "service_target":  alert.get("service_target"),
                "extracted_signals": alert.get("extracted_signals", {}),
                "pipeline_type":   report.get("pipeline_type"),
                "context_sources": report.get("context_sources", {}),
                "queries_used":    report.get("queries_used", []),
            }
            expected_output = {
                "root_cause_likely":   rca.get("root_cause_likely", {}),
                "alternative_causes":  rca.get("alternative_causes",
                                        rca.get("alternative_hypotheses", [])),
                "investigation":       rca.get("investigation", {}),
                "practical_actions":   rca.get("practical_actions", []),
                "dangerous_actions":   rca.get("dangerous_actions", []),
            }

            doc = {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "approved": bool(feedback.get("approved")),
                "note": str(feedback.get("note", "")),
                "feedback": feedback,
                "exception": training_input.get("exception"),
                "message": training_input.get("message"),
                "classifier": training_input.get("classifier"),
                "service_target": training_input.get("service_target"),
                "pipeline_type": training_input.get("pipeline_type"),
                "training_input": training_input,
                "expected_output": expected_output,
                "report": report,
            }
            self.collection.insert_one(doc)
            print(f"[Learning] Incident sauvegardé dans MongoDB (approved_cases)")
        except Exception as e:
            print(f"[Learning] Erreur sauvegarde MongoDB: {e}")

    def get_approved_cases(self):
        if self.collection is None:
            return []
        try:
            docs = self.collection.find({"approved": True}).sort("_id", 1)
            cases = []
            for doc in docs:
                cases.append({
                    "id": str(doc["_id"]),
                    "timestamp": doc.get("created_at"),
                    "approved": doc.get("approved"),
                    "feedback": doc.get("feedback", {}),
                    "training_input": doc.get("training_input", {}),
                    "expected_output": doc.get("expected_output", {}),
                })
            return cases
        except Exception as e:
            print(f"[Learning] Erreur récupération MongoDB: {e}")
            return []

    def _migrate_legacy_json_once(self):
        if self.collection is None:
            return
        if not self.legacy_json_path.exists() or self.legacy_json_path.stat().st_size == 0:
            return

        try:
            # Check if migration already done
            mig_col = self.db["migrations"]
            if mig_col.find_one({"name": "legacy_knowledge_base_json_v1"}):
                return

            legacy = json.loads(self.legacy_json_path.read_text(encoding="utf-8"))
            if not isinstance(legacy, list):
                return

            docs = []
            for case in legacy:
                if not isinstance(case, dict):
                    continue
                training_input = case.get("training_input", {})
                expected_output = case.get("expected_output", {})
                feedback = case.get("feedback", {})
                
                docs.append({
                    "created_at": case.get("timestamp") or datetime.now(timezone.utc).isoformat(),
                    "approved": bool(case.get("approved")),
                    "note": str(feedback.get("note", "")),
                    "feedback": feedback,
                    "exception": training_input.get("exception"),
                    "message": training_input.get("message"),
                    "classifier": training_input.get("classifier"),
                    "service_target": training_input.get("service_target"),
                    "pipeline_type": training_input.get("pipeline_type"),
                    "training_input": training_input,
                    "expected_output": expected_output,
                    "report": case,
                })
            
            if docs:
                self.collection.insert_many(docs)
                mig_col.insert_one({
                    "name": "legacy_knowledge_base_json_v1",
                    "applied_at": datetime.now(timezone.utc).isoformat()
                })
                print(f"[Learning] Migration MongoDB: {len(docs)} ancien(s) cas JSON importé(s).")
        except Exception:
            pass
