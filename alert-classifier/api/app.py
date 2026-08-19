"""
FastAPI application for alert classification service.
"""
import sys
import asyncio
import os
import io
import subprocess
from pathlib import Path

# ── Load .env FIRST — before any model/DB imports ───────────────────────────
_env_path = Path(__file__).parent.parent / ".env"
if _env_path.exists():
    with open(_env_path, encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
import logging
import json
import time

from core.predictor import Predictor
from utils.config import get_config
from db.models import RawAlert, Administrator
from db.alert_manager import AlertManager

# Setup
config = get_config()
logger = logging.getLogger("api")

# ── SSE broadcast queue ──────────────────────────────────────────────────────
# Each connected SSE client gets its own asyncio.Queue entry.
_sse_clients: list[asyncio.Queue] = []


async def _broadcast_new_alert(alert_data: dict):
    """Push a new-alert event to all connected SSE clients."""
    payload = json.dumps({"type": "new_alert", "data": alert_data})
    dead = []
    for q in _sse_clients:
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            dead.append(q)
    for q in dead:
        _sse_clients.remove(q)


def notify_new_alert(alert_data: dict):
    """
    Thread-safe bridge called from the worker (sync context).
    Uses the running event loop if available, otherwise no-ops gracefully.
    """
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.run_coroutine_threadsafe(_broadcast_new_alert(alert_data), loop)
    except RuntimeError:
        pass  # No event loop — API not running, ignore

# Initialize predictor
predictor = Predictor(model_path=config.model_path)

# Initialize DB connection
alert_manager = None
try:
    alert_manager = AlertManager(db_url=config.build_db_url())
    logger.info("FastAPI connected to raw alerts MySQL database successfully.")
except Exception as e:
    logger.error(f"FastAPI failed to connect to database: {e}")

# FastAPI app
app = FastAPI(
    title="Alert Classifier API",
    description="Classification d'alertes avec SBERT + Groq fallback",
    version="1.0.0",
)

# Enable CORS for frontend requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Models
class AlertRequest(BaseModel):
    message: str
    
    class Config:
        json_schema_extra = {
            "example": {
                "message": "Major outage on Facebook: Unable to fetch data: cURL error 28: timeout"
            }
        }


class AlertResponse(BaseModel):
    label: str
    confidence: float
    source: str
    reason: Optional[str] = ""
    top3: List[dict]
    exception: str
    cleaned: str
class RegisterRequest(BaseModel):
    username: str
    password: str


class LoginRequest(BaseModel):
    username: str
    password: str


class GoogleLoginRequest(BaseModel):
    email: str
    name: Optional[str] = None


# Routes
@app.get("/")
async def root():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "Alert Classifier API",
        "version": "1.0.0",
        "model": config.sbert_model,
    }


@app.post("/api/auth/register")
def register_admin(req: RegisterRequest):
    if not req.username or not req.password:
        raise HTTPException(status_code=400, detail="Username and password are required")
    
    if not alert_manager:
        raise HTTPException(status_code=500, detail="Database connection is not initialized")
        
    session = alert_manager.SessionFactory()
    try:
        existing = session.query(Administrator).filter(Administrator.username == req.username).first()
        if existing:
            raise HTTPException(status_code=400, detail="Administrator already exists")
        
        new_admin = Administrator(
            username=req.username,
            password=req.password,
            created_at=datetime.utcnow()
        )
        session.add(new_admin)
        session.commit()
        return {"status": "success", "message": "Administrator registered successfully", "username": req.username}
    except HTTPException:
        raise
    except Exception as e:
        session.rollback()
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    finally:
        session.close()


@app.post("/api/auth/login")
def login_admin(req: LoginRequest):
    if not alert_manager:
        raise HTTPException(status_code=500, detail="Database connection is not initialized")
        
    session = alert_manager.SessionFactory()
    try:
        admin = session.query(Administrator).filter(Administrator.username == req.username).first()
        if not admin or admin.password != req.password:
            raise HTTPException(status_code=401, detail="Invalid username/email or password")
        
        return {
            "status": "success",
            "token": f"mock-token-{admin.id}-{int(time.time())}",
            "user": {
                "username": admin.username,
                "role": "admin"
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    finally:
        session.close()


@app.post("/api/auth/google-login")
def google_login_admin(req: GoogleLoginRequest):
    if not alert_manager:
        raise HTTPException(status_code=500, detail="Database connection is not initialized")
        
    session = alert_manager.SessionFactory()
    try:
        admin = session.query(Administrator).filter(Administrator.username == req.email).first()
        if not admin:
            # Auto-register Google user as admin for seamless developer experience
            new_admin = Administrator(
                username=req.email,
                password=f"google-oauth-{int(time.time())}",
                created_at=datetime.utcnow()
            )
            session.add(new_admin)
            session.commit()
            admin = new_admin
        
        return {
            "status": "success",
            "token": f"mock-google-token-{admin.id}-{int(time.time())}",
            "user": {
                "username": admin.username,
                "name": req.name or admin.username.split('@')[0],
                "role": "admin"
            }
        }
    except Exception as e:
        session.rollback()
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    finally:
        session.close()


@app.get("/health")
async def health():
    """Detailed health check."""
    return {
        "status": "healthy",
        "model_loaded": True,
        "sbert_model": config.sbert_model,
    }


@app.post("/classify", response_model=AlertResponse)
async def classify_alert(request: AlertRequest):
    """
    Classify an alert message.
    
    Returns:
        AlertResponse with label, confidence, source, and top 3 predictions
    """
    try:
        if not request.message or len(request.message.strip()) == 0:
            raise HTTPException(status_code=400, detail="Message cannot be empty")
        
        if len(request.message) > config.max_message_length:
            raise HTTPException(
                status_code=400,
                detail=f"Message too long (max {config.max_message_length} chars)"
            )
        
        result = predictor.predict(request.message)
        return AlertResponse(**result)
    
    except Exception as e:
        logger.error(f"Classification error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/classify/batch")
async def classify_batch(messages: List[str]):
    """
    Classify multiple alert messages.
    
    Returns:
        List of AlertResponse
    """
    try:
        if not messages:
            raise HTTPException(status_code=400, detail="Messages list cannot be empty")
        
        if len(messages) > 100:
            raise HTTPException(status_code=400, detail="Maximum 100 messages per batch")
        
        results = predictor.predict_batch(messages)
        return [AlertResponse(**r) for r in results]
    
    except Exception as e:
        logger.error(f"Batch classification error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/labels")
async def get_labels():
    """Get all available labels (6 Zembra classification categories)."""
    labels = [
        "Crawl Timeout",
        "Anti-Bot Block",
        "Token Failure",
        "Target Error",
        "Parser Error",
        "Infra Failure",
    ]
    return {
        "labels": labels,
        "count": len(labels),
        "descriptions": {
            "Crawl Timeout":  "SYSTEM BUG — Timeout réseau / file d'attente saturée (cURL 28, MaxAttemptsExceededException)",
            "Anti-Bot Block": "SYSTEM BUG — Site cible bloque le scraper (403, 418, Cloudflare, Captcha)",
            "Token Failure":  "SYSTEM BUG — Jeton expiré ou pool épuisé (OutOfTokensException, NetworkTokenExpiredException)",
            "Target Error":   "SYSTEM BUG — Erreur du site cible (502, 503, 429) · NON-BUG si 404 (commerce fermé)",
            "Parser Error":   "CODE BUG  — Structure HTML/JSON changée (TypeError, Undefined array key, ReviewNetworks/)",
            "Infra Failure":  "SYSTEM BUG — Panne infra interne (ProxyServiceException, SQLSTATE HY001, Redis OOM)",
        }
    }


@app.get("/config")
async def get_config_info():
    """Get current configuration."""
    return {
        "sbert_model": config.sbert_model,
        "confidence_threshold_autosave": config.confidence_threshold_autosave,
        "tta_enabled": config.tta_enabled,
        "tta_variants": config.tta_variants,
    }


@app.get("/api/raw-alerts")
async def get_raw_alerts(
    status: Optional[str] = None,
    network: Optional[str] = None,
    type_erreur: Optional[str] = None,
    severity: Optional[str] = None,
    search: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 25,
    offset: int = 0,
):
    if not alert_manager:
        raise HTTPException(status_code=500, detail="Database connection not available")

    # Use a fresh session for every request — avoids SQLAlchemy identity cache
    # seeing stale data written by the worker in a separate session
    session = alert_manager.SessionFactory()
    try:
        from sqlalchemy import or_
        query = session.query(RawAlert)

        if status:
            query = query.filter(RawAlert.status == status)
        if network:
            query = query.filter(RawAlert.network == network)
        if type_erreur:
            query = query.filter(RawAlert.type_erreur == type_erreur)
        if severity:
            query = query.filter(RawAlert.severity == severity)
        if search:
            like = f"%{search}%"
            query = query.filter(
                or_(
                    RawAlert.network.ilike(like),
                    RawAlert.source_file.ilike(like),
                    RawAlert.exception_type.ilike(like),
                    RawAlert.message.ilike(like),
                )
            )
        if date_from:
            try:
                from datetime import datetime
                query = query.filter(RawAlert.server_time >= datetime.strptime(date_from, "%Y-%m-%d"))
            except ValueError:
                pass
        if date_to:
            try:
                from datetime import datetime, timedelta
                query = query.filter(RawAlert.server_time < datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1))
            except ValueError:
                pass

        total = query.count()
        alerts = query.order_by(RawAlert.id.desc()).offset(offset).limit(limit).all()

        items = [
            {
                "id": a.id,
                "network": a.network,
                "service": getattr(a, 'service', None),
                "server_time": a.server_time.isoformat() if a.server_time else None,
                "type_erreur": a.type_erreur,
                "source_file": a.source_file,
                "exception_code": a.exception_code,
                "http_code": a.http_code,
                "exception_type": a.exception_type,
                "severity": a.severity,
                "message": a.message,
                "alert_source": a.alert_source,
                "status": a.status,
                "occurrence": a.occurence_count,
                "created_at": a.created_at.isoformat() if a.created_at else None,
                "updated_at": a.updated_at.isoformat() if a.updated_at else None,
            }
            for a in alerts
        ]
        return {"items": items, "total": total}
    except Exception as e:
        logger.error(f"Error fetching raw alerts: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        session.close()


@app.get("/api/raw-alerts/stats")
async def get_raw_alerts_stats():
    if not alert_manager:
        raise HTTPException(status_code=500, detail="Database connection not available")

    session = alert_manager.SessionFactory()
    try:
        from sqlalchemy import func

        severity_rows = session.query(
            RawAlert.severity, func.count(RawAlert.id)
        ).group_by(RawAlert.severity).all()

        status_rows = session.query(
            RawAlert.status, func.count(RawAlert.id)
        ).group_by(RawAlert.status).all()

        network_rows = session.query(
            RawAlert.network, func.count(RawAlert.id)
        ).filter(RawAlert.network.isnot(None)).group_by(RawAlert.network).all()

        severity_map = {str(s or "unknown"): c for s, c in severity_rows}

        return {
            "total":    session.query(RawAlert).count(),
            "major":    severity_map.get("major", 0),
            "minor":    severity_map.get("minor", 0),
            "reminder": severity_map.get("reminder", 0),
            "severity": severity_map,
            "status":   {str(st or "new"): c for st, c in status_rows},
            "networks": {str(n): c for n, c in network_rows},
        }
    except Exception as e:
        logger.error(f"Error fetching stats: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        session.close()


@app.get("/api/analytics")
async def get_analytics():
    """
    Aggregated analytics endpoint answering 7 operational questions:
    1. Which networks require immediate action? (major alerts, high occurrence)
    2. Why are scrapers failing? (failure causes by type)
    3. Which networks are becoming unstable? (recurring failures across types)
    4. Which scrapers need maintenance? (Parser Error networks = code bugs)
    5. Which websites strengthened anti-bot protections? (Anti-Bot Block networks)
    6. What issues are recurring? (high occurrence_count alerts)
    7. (bonus) Latest alerts for default table view
    """
    if not alert_manager:
        raise HTTPException(status_code=500, detail="Database connection not available")

    session = alert_manager.SessionFactory()
    try:
        from sqlalchemy import func, desc

        # Q1 — Networks requiring immediate action
        # Logic: networks with major alerts, sorted by most recent failure first
        # This shows which scrapers are actively broken RIGHT NOW
        immediate_rows = session.query(
            RawAlert.network,
            func.count(RawAlert.id).label("total"),
            func.sum(RawAlert.occurence_count).label("occurrences"),
            func.max(RawAlert.created_at).label("last_failure"),
        ).filter(
            RawAlert.network.isnot(None),
            RawAlert.severity == "major",
        ).group_by(RawAlert.network).order_by(desc("last_failure")).all()

        # Get dominant failure type per network (most frequent type_erreur)
        dominant_type_rows = session.query(
            RawAlert.network,
            RawAlert.type_erreur,
            func.count(RawAlert.id).label("cnt"),
        ).filter(
            RawAlert.network.isnot(None),
            RawAlert.severity == "major",
            RawAlert.type_erreur.isnot(None),
        ).group_by(RawAlert.network, RawAlert.type_erreur).all()

        # Build map: network → dominant type_erreur
        from collections import defaultdict
        net_type_counts = defaultdict(list)
        for row in dominant_type_rows:
            net_type_counts[row.network].append((row.type_erreur, row.cnt))
        dominant_type = {
            net: max(types, key=lambda x: x[1])[0]
            for net, types in net_type_counts.items()
        }

        from datetime import datetime

        def _time_ago(dt):
            if not dt:
                return "—"
            now = datetime.utcnow()
            diff = int((now - dt).total_seconds())
            if diff < 60:
                return "just now"
            if diff < 3600:
                m = diff // 60
                return f"{m} min ago"
            if diff < 86400:
                h = diff // 3600
                return f"{h}h ago"
            d = diff // 86400
            return f"{d}d ago"

        immediate_action = [
            {
                "network": r.network,
                "total": r.total,
                "occurrences": int(r.occurrences or 0),
                "main_issue": dominant_type.get(r.network, "—"),
                "last_failure": _time_ago(r.last_failure),
                "last_failure_raw": r.last_failure.isoformat() if r.last_failure else None,
            }
            for r in immediate_rows
        ]

        # Q2 — Why are scrapers failing? (failure type distribution)
        failure_cause_rows = session.query(
            RawAlert.type_erreur,
            func.count(RawAlert.id).label("count"),
            func.sum(RawAlert.occurence_count).label("occurrences"),
        ).filter(
            RawAlert.type_erreur.isnot(None),
        ).group_by(RawAlert.type_erreur).order_by(desc("count")).all()

        failure_causes = [
            {"type": r.type_erreur, "count": r.count, "occurrences": int(r.occurrences or 0)}
            for r in failure_cause_rows
        ]

        # Q3 — Which networks are becoming unstable? (multiple failure types)
        unstable_rows = session.query(
            RawAlert.network,
            func.count(func.distinct(RawAlert.type_erreur)).label("type_variety"),
            func.count(RawAlert.id).label("total"),
            func.sum(RawAlert.occurence_count).label("occurrences"),
        ).filter(
            RawAlert.network.isnot(None),
        ).group_by(RawAlert.network).having(
            func.count(func.distinct(RawAlert.type_erreur)) >= 2
        ).order_by(desc("type_variety"), desc("total")).limit(10).all()

        unstable_networks = [
            {
                "network": r.network,
                "type_variety": r.type_variety,
                "total": r.total,
                "occurrences": int(r.occurrences or 0),
            }
            for r in unstable_rows
        ]

        # Q4 — Scrapers needing maintenance (Parser Error = code bug)
        # Prioritize by visitor count from network_stats
        maintenance_rows = session.query(
            RawAlert.network,
            func.count(RawAlert.id).label("count"),
            func.sum(RawAlert.occurence_count).label("occurrences"),
            func.max(RawAlert.exception_type).label("exception_type"),
            func.max(RawAlert.created_at).label("last_failure")
        ).filter(
            RawAlert.type_erreur == "Parser Error",
            RawAlert.network.isnot(None),
        ).group_by(RawAlert.network).all()

        # Get visitor counts from network_stats table
        visitor_map = {}
        try:
            from sqlalchemy import text
            visitor_query = text("""
                SELECT network_name, active_review_jobs_count, total_number_of_users 
                FROM network_stats
            """)
            visitor_result = session.execute(visitor_query).fetchall()
            # Build map with lowercase keys for case-insensitive matching
            visitor_map = {
                str(row[0]).lower(): {
                    "jobs": int(row[1]) if row[1] else 0, 
                    "users": int(row[2]) if row[2] else 0,
                    "original_name": str(row[0])
                } 
                for row in visitor_result
            }
            logger.info(f"Loaded visitor data for {len(visitor_map)} networks")
        except Exception as e:
            logger.warning(f"Could not fetch network_stats: {e}")

        needs_maintenance = []
        for r in maintenance_rows:
            # Use lowercase for matching
            network_key = r.network.lower() if r.network else ""
            network_info = visitor_map.get(network_key, {"jobs": 0, "users": 0})
            needs_maintenance.append({
                "network": r.network,
                "count": r.count,
                "occurrences": int(r.occurrences or 0),
                "exception_type": r.exception_type or "—",
                "visitor_count": network_info["users"],
                "active_jobs": network_info["jobs"],
                "last_failure": _time_ago(r.last_failure),
                "priority_score": network_info["users"] * 10 + r.count  # Priority = visitors * 10 + alert count
            })
        
        # Sort by priority (highest first)
        needs_maintenance.sort(key=lambda x: x["priority_score"], reverse=True)
        needs_maintenance = needs_maintenance[:15]  # Top 15 only

        # Q5 — Anti-bot strengthened (Anti-Bot Block networks)
        antibot_rows = session.query(
            RawAlert.network,
            func.count(RawAlert.id).label("count"),
            func.sum(RawAlert.occurence_count).label("occurrences"),
            func.max(RawAlert.http_code).label("http_code"),
        ).filter(
            RawAlert.type_erreur == "Anti-Bot Block",
            RawAlert.network.isnot(None),
        ).group_by(RawAlert.network).order_by(desc("occurrences")).limit(10).all()

        antibot_networks = [
            {
                "network": r.network,
                "count": r.count,
                "occurrences": int(r.occurrences or 0),
                "http_code": r.http_code or 0,
            }
            for r in antibot_rows
        ]

        # Q6 — Recurring issues (high occurrence_count individual alerts)
        recurring_rows = session.query(RawAlert).filter(
            RawAlert.occurence_count > 1,
        ).order_by(desc(RawAlert.occurence_count)).limit(15).all()

        recurring_issues = [
            {
                "id": r.id,
                "network": r.network or "—",
                "type_erreur": r.type_erreur or "—",
                "occurrence": r.occurence_count,
                "severity": r.severity or "—",
                "exception_type": r.exception_type or "—",
                "server_time": r.server_time.isoformat() if r.server_time else None,
            }
            for r in recurring_rows
        ]

        # Summary totals
        total_alerts = session.query(func.count(RawAlert.id)).scalar() or 0
        total_networks = session.query(func.count(func.distinct(RawAlert.network))).scalar() or 0
        total_major = session.query(func.count(RawAlert.id)).filter(RawAlert.severity == "major").scalar() or 0

        return {
            "summary": {
                "total_alerts": total_alerts,
                "total_networks": total_networks,
                "total_major": total_major,
            },
            "immediate_action": immediate_action,
            "failure_causes": failure_causes,
            "unstable_networks": unstable_networks,
            "needs_maintenance": needs_maintenance,
            "antibot_networks": antibot_networks,
            "recurring_issues": recurring_issues,
        }

    except Exception as e:
        logger.error(f"Error fetching analytics: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        session.close()



@app.get("/api/raw-alerts/{alert_id}")
async def get_raw_alert_by_id(alert_id: int):
    if not alert_manager:
        raise HTTPException(status_code=500, detail="Database connection not available")
    session = alert_manager.SessionFactory()
    try:
        a = session.query(RawAlert).filter(RawAlert.id == alert_id).first()
        if not a:
            raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")
        return {
            "id": a.id,
            "network": a.network,
            "service": getattr(a, 'service', None),
            "server_time": a.server_time.isoformat() if a.server_time else None,
            "type_erreur": a.type_erreur,
            "source_file": a.source_file,
            "exception_code": a.exception_code,
            "http_code": a.http_code,
            "exception_type": a.exception_type,
            "severity": a.severity,
            "message": a.message,
            "alert_source": a.alert_source,
            "status": a.status,
            "occurrence": a.occurence_count,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "updated_at": a.updated_at.isoformat() if a.updated_at else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching alert {alert_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        session.close()


@app.post("/api/internal/notify")
async def internal_notify(request: Request):
    """
    Internal endpoint called by the worker after saving a new alert.
    Broadcasts the alert to all connected SSE clients.
    Not intended for external use.
    """
    try:
        alert_data = await request.json()
    except Exception:
        alert_data = {}
    await _broadcast_new_alert(alert_data)
    return {"ok": True, "clients": len(_sse_clients)}


@app.post("/api/rca-report/pdf")
async def generate_rca_report_pdf(request: AlertRequest):
    """
    Generate an RCA report and return it as a downloadable PDF file.
    """
    try:
        if not request.message or len(request.message.strip()) == 0:
            raise HTTPException(status_code=400, detail="Alert message cannot be empty")
        
        import subprocess
        import tempfile
        from pathlib import Path
        from datetime import datetime
        import uuid
        
        # Check if AgentSearch exists
        agentsearch_path = Path(__file__).parent.parent.parent / "AgentSearch"
        if not agentsearch_path.exists():
            raise HTTPException(status_code=500, detail="AgentSearch system not found")
        
        orchestrator_script = agentsearch_path / "orchestrator.py"
        if not orchestrator_script.exists():
            raise HTTPException(status_code=500, detail="AgentSearch orchestrator script not found")
        
        # Create unique progress file
        progress_id = str(uuid.uuid4())
        progress_file = agentsearch_path / f"progress_{progress_id}.txt"
        
        try:
            # Clear progress file
            with open(progress_file, 'w', encoding='utf-8') as f:
                f.write("Initializing...\n")
            
            # Create alert.txt in AgentSearch directory
            alert_file = agentsearch_path / "alert.txt"
            with open(alert_file, 'w', encoding='utf-8') as f:
                f.write(request.message.strip())
            
            # Run orchestrator as external process
            original_cwd = os.getcwd()
            os.chdir(agentsearch_path)
            
            # Try to use AgentSearch's virtual environment Python if it exists
            venv_python = agentsearch_path / ".venv" / "Scripts" / "python.exe"
            if not venv_python.exists():
                venv_python = agentsearch_path / ".venv" / "bin" / "python"  # Linux/Mac
            
            python_exe = str(venv_python) if venv_python.exists() else sys.executable
            logger.info(f"Using Python: {python_exe}")
            
            # Execute orchestrator script with progress file and skip confirmation
            result = subprocess.run(
                [python_exe, "orchestrator.py", str(progress_file), "skip"],
                cwd=agentsearch_path,
                capture_output=True,
                text=True
            )
            
            if result.returncode != 0:
                logger.error(f"AgentSearch failed: {result.stderr}")
                raise HTTPException(status_code=500, detail=f"AgentSearch processing failed: {result.stderr}")
            
            # Read the generated report
            report_path = agentsearch_path / "data" / "final_rca_report.json"
            if not report_path.exists():
                raise HTTPException(status_code=500, detail="RCA report was not generated")
                
            with open(report_path, 'r', encoding='utf-8') as f:
                rca_report = json.load(f)
            
            # Generate PDF content
            pdf_content = generate_pdf_from_report(rca_report, request.message.strip())
            
            # Create filename with timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            network = rca_report.get("alert", {}).get("service_target", "Unknown")
            filename = f"RCA_Report_{network}_{timestamp}.pdf"
            
            # Return PDF as download
            return StreamingResponse(
                io.BytesIO(pdf_content),
                media_type="application/pdf",
                headers={"Content-Disposition": f"attachment; filename={filename}"}
            )
                
        finally:
            # Restore original working directory
            os.chdir(original_cwd)
            # Clean up temporary files
            try:
                if alert_file.exists():
                    os.unlink(alert_file)
                if progress_file.exists():
                    os.unlink(progress_file)
            except:
                pass
                
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"PDF RCA report generation error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate PDF report: {str(e)}")


def generate_pdf_from_report(report: dict, alert_message: str) -> bytes:
    """
    Generate a PDF document from the RCA report data.
    Uses reportlab library to create a formatted PDF.
    """
    try:
        from reportlab.lib.pagesizes import A4, letter
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib import colors
        from reportlab.lib.units import inch
        import io
        from datetime import datetime
    except ImportError:
        raise Exception("reportlab library is required for PDF generation. Install with: pip install reportlab")
    
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=72, leftMargin=72, topMargin=72, bottomMargin=18)
    
    # Build document content
    content = []
    styles = getSampleStyleSheet()
    
    # Custom styles
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=18,
        spaceAfter=30,
        textColor=colors.HexColor('#1f2937')
    )
    
    section_style = ParagraphStyle(
        'CustomSection',
        parent=styles['Heading2'],
        fontSize=14,
        spaceAfter=12,
        textColor=colors.HexColor('#374151'),
        leftIndent=0
    )
    
    body_style = ParagraphStyle(
        'CustomBody',
        parent=styles['Normal'],
        fontSize=10,
        spaceAfter=6,
        leftIndent=20
    )
    
    # Title
    content.append(Paragraph("Root Cause Analysis Report", title_style))
    content.append(Paragraph(f"Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", styles['Normal']))
    content.append(Spacer(1, 20))
    
    # Alert Information
    alert_data = report.get("alert", {})
    content.append(Paragraph("1. ALERT CLASSIFICATION", section_style))
    
    alert_table_data = [
        ['Exception:', alert_data.get('exception', '—')],
        ['Category:', alert_data.get('classifier', '—')],
        ['Service:', alert_data.get('service_target', '—')],
        ['File:', alert_data.get('file', '—')],
        ['Line:', str(alert_data.get('line', '—'))],
        ['Pipeline:', report.get('pipeline_type', 'Unknown')],
        ['Execution Time:', f"{report.get('execution_time_seconds', 0)}s"]
    ]
    
    alert_table = Table(alert_table_data, colWidths=[2*inch, 4*inch])
    alert_table.setStyle(TableStyle([
        ('ALIGN', (0,0), (-1,-1), 'LEFT'),
        ('FONTNAME', (0,0), (0,-1), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 9),
        ('ROWBACKGROUNDS', (0,0), (-1,-1), [colors.white, colors.HexColor('#f9fafb')]),
        ('GRID', (0,0), (-1,-1), 1, colors.HexColor('#e5e7eb'))
    ]))
    content.append(alert_table)
    content.append(Spacer(1, 20))
    
    # Original Alert Message
    content.append(Paragraph("2. ORIGINAL ALERT MESSAGE", section_style))
    content.append(Paragraph(f"<para fontSize=9 fontName=Courier>{alert_message}</para>", body_style))
    content.append(Spacer(1, 20))
    
    # Root Cause Analysis
    rca = report.get("rca", {})
    root_cause = rca.get("root_cause_likely", {})
    
    if root_cause:
        content.append(Paragraph("3. ROOT CAUSE ANALYSIS", section_style))
        
        content.append(Paragraph(f"<b>Bug Type:</b> {root_cause.get('bug_type', '—')}", body_style))
        
        # Observed Facts
        observed_facts = root_cause.get('observed_facts', [])
        if observed_facts:
            content.append(Paragraph("<b>Observed Facts:</b>", body_style))
            for fact in observed_facts:
                content.append(Paragraph(f"• {fact}", body_style))
        
        # Hypothesis
        hypothesis = root_cause.get('hypothesis', '')
        if hypothesis:
            content.append(Paragraph(f"<b>Hypothesis:</b> {hypothesis}", body_style))
        
        # Summary
        summary = root_cause.get('summary', '')
        if summary:
            content.append(Paragraph(f"<b>Summary:</b> {summary}", body_style))
        
        # Technical Analysis
        analysis = root_cause.get('technical_analysis', '')
        if analysis:
            content.append(Paragraph(f"<b>Technical Analysis:</b> {analysis}", body_style))
        
        content.append(Spacer(1, 20))
    
    # Investigation
    investigation = rca.get("investigation", {})
    if investigation:
        content.append(Paragraph("4. INVESTIGATION STEPS", section_style))
        
        objective = investigation.get('objective', '')
        if objective:
            content.append(Paragraph(f"<b>Objective:</b> {objective}", body_style))
        
        checks = investigation.get('checks', [])
        if checks:
            content.append(Paragraph("<b>Verification Checks:</b>", body_style))
            for i, check in enumerate(checks, 1):
                content.append(Paragraph(f"{i}. <font name=Courier>{check.get('check', '—')}</font>", body_style))
                if check.get('expected_if_confirmed'):
                    content.append(Paragraph(f"   ✓ Confirmed if: {check['expected_if_confirmed']}", body_style))
        
        content.append(Spacer(1, 20))
    
    # Practical Actions
    actions = rca.get("practical_actions", [])
    if actions:
        content.append(Paragraph("5. PRACTICAL ACTIONS", section_style))
        
        for i, action in enumerate(actions, 1):
            step = action.get('step', f'Step {i}')
            content.append(Paragraph(f"<b>{step}</b>", body_style))
            
            narrative = action.get('narrative', '') or action.get('explanation', '')
            if narrative:
                content.append(Paragraph(narrative, body_style))
            
            command = action.get('command', '')
            if command:
                content.append(Paragraph(f"Command: <font name=Courier>{command}</font>", body_style))
            
            content.append(Spacer(1, 10))
    
    # Context Sources
    context_sources = report.get("context_sources", {})
    if context_sources:
        content.append(PageBreak())
        content.append(Paragraph("6. EVIDENCE SOURCES", section_style))
        
        sources_table_data = [
            ['Web Sources:', str(context_sources.get('web_evidence', 0))],
            ['Case Memory:', str(context_sources.get('case_memory_count', 0))],
            ['RAG Chunks:', str(context_sources.get('rag_chunks', 0))],
            ['Total Evidence:', str(context_sources.get('total_evidence', 0))],
            ['Similarity Score:', f"{context_sources.get('best_score', 0.0):.3f}"]
        ]
        
        sources_table = Table(sources_table_data, colWidths=[2*inch, 2*inch])
        sources_table.setStyle(TableStyle([
            ('ALIGN', (0,0), (-1,-1), 'LEFT'),
            ('FONTNAME', (0,0), (0,-1), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('ROWBACKGROUNDS', (0,0), (-1,-1), [colors.white, colors.HexColor('#f9fafb')]),
            ('GRID', (0,0), (-1,-1), 1, colors.HexColor('#e5e7eb'))
        ]))
        content.append(sources_table)
        
        # Web sources URLs
        web_sources = context_sources.get('web_sources', [])
        if web_sources:
            content.append(Spacer(1, 15))
            content.append(Paragraph("<b>Web Sources Consulted:</b>", body_style))
            for i, url in enumerate(web_sources, 1):
                content.append(Paragraph(f"{i}. {url}", ParagraphStyle('URL', parent=body_style, fontSize=8, fontName='Courier')))
    
    # Build PDF
    doc.build(content)
    pdf_data = buffer.getvalue()
    buffer.close()
    
    return pdf_data


@app.post("/api/rca-report")
async def generate_rca_report(request: AlertRequest):
    """
    Generate an RCA (Root Cause Analysis) report using the AgentSearch orchestrator.
    
    This endpoint runs the orchestrator as a subprocess to avoid blocking the API,
    with progress tracking and automatic confirmation.
    
    Returns a JSON object with the RCA report instead of a PDF file.
    """
    try:
        if not request.message or len(request.message.strip()) == 0:
            raise HTTPException(status_code=400, detail="Alert message cannot be empty")
        
        import uuid
        from datetime import datetime
        
        # Check if AgentSearch exists
        agentsearch_path = Path(__file__).parent.parent.parent / "AgentSearch"
        if not agentsearch_path.exists():
            raise HTTPException(status_code=500, detail="AgentSearch system not found")
        
        orchestrator_script = agentsearch_path / "orchestrator.py"
        if not orchestrator_script.exists():
            raise HTTPException(status_code=500, detail="AgentSearch orchestrator script not found")
        
        # Create unique progress file
        progress_id = str(uuid.uuid4())
        progress_file = agentsearch_path / f"progress_{progress_id}.txt"
        
        try:
            # Initialize progress file
            with open(progress_file, 'w', encoding='utf-8') as f:
                f.write("Step 1/6: Starting RCA Analysis...\n")
            
            # Create alert.txt in AgentSearch directory
            alert_file = agentsearch_path / "alert.txt"
            with open(alert_file, 'w', encoding='utf-8') as f:
                f.write(request.message.strip())
            
            # Try to use AgentSearch's virtual environment Python if it exists and has required packages
            venv_python = agentsearch_path / ".venv" / "Scripts" / "python.exe"
            if not venv_python.exists():
                venv_python = agentsearch_path / ".venv" / "bin" / "python"  # Linux/Mac
            
            python_exe = sys.executable
            if venv_python.exists():
                try:
                    import subprocess as sp
                    res = sp.run(
                        [str(venv_python), "-c", "import faiss, pymongo"],
                        capture_output=True,
                        text=True,
                        timeout=5
                    )
                    if res.returncode == 0:
                        python_exe = str(venv_python)
                    else:
                        logger.warning("AgentSearch venv is missing faiss or pymongo. Falling back to active python.")
                except Exception:
                    pass
            
            logger.info(f"Using Python: {python_exe}")
            
            # Execute orchestrator script with progress file and skip confirmation
            # Pass both arguments: progress_file path and "skip" flag
            result = subprocess.run(
                [python_exe, "orchestrator.py", str(progress_file), "skip"],
                cwd=str(agentsearch_path),
                capture_output=True,
                text=True,
                timeout=600  # 10 minute timeout
            )
            
            if result.returncode != 0:
                logger.error(f"AgentSearch failed: {result.stderr}")
                raise HTTPException(
                    status_code=500, 
                    detail=f"AgentSearch processing failed: {result.stderr[:500]}"
                )
            
            # Read the generated report
            report_path = agentsearch_path / "data" / "final_rca_report.json"
            if not report_path.exists():
                raise HTTPException(status_code=500, detail="RCA report was not generated")
                
            with open(report_path, 'r', encoding='utf-8') as f:
                rca_report = json.load(f)
            
            # Return JSON report (not PDF)
            return {
                "status": "success",
                "message": "RCA report generated successfully",
                "report": rca_report,
                "execution_time": rca_report.get("execution_time_seconds", 0),
                "timestamp": datetime.now().isoformat()
            }
                
        finally:
            # Clean up temporary files
            try:
                if alert_file.exists():
                    os.unlink(alert_file)
                if progress_file.exists():
                    os.unlink(progress_file)
            except Exception as cleanup_error:
                logger.warning(f"Cleanup error: {cleanup_error}")
                
    except HTTPException:
        raise
    except subprocess.TimeoutExpired:
        logger.error("RCA report generation timed out after 10 minutes")
        raise HTTPException(status_code=504, detail="RCA analysis timed out (maximum 10 minutes)")
    except Exception as e:
        logger.error(f"RCA report generation error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate RCA report: {str(e)}")


@app.get("/api/rca-stream")
async def stream_rca_report(message: str):
    """
    Stream RCA analysis output line-by-line via Server-Sent Events (GET).
    Runs the blocking subprocess inside a background thread to prevent
    NotImplementedError on Windows when using asyncio subprocess under uvicorn.
    """
    if not message or not message.strip():
        raise HTTPException(status_code=400, detail="message query param is required")

    agentsearch_path = Path(__file__).parent.parent.parent / "AgentSearch"
    if not agentsearch_path.exists():
        raise HTTPException(status_code=500, detail="AgentSearch directory not found")

    orchestrator_script = agentsearch_path / "orchestrator.py"
    if not orchestrator_script.exists():
        raise HTTPException(status_code=500, detail="orchestrator.py not found")

    # Find a Python executable that has faiss + pymongo (needed for Case Memory / FAISS search)
    # Priority: global Python > venv Python > sys.executable
    _python_candidates = [
        r"C:\Program Files\Python312\python.exe",
        r"C:\Program Files\Python311\python.exe",
        r"C:\Program Files\Python310\python.exe",
        str(agentsearch_path / ".venv" / "Scripts" / "python.exe"),
        str(agentsearch_path / ".venv" / "bin" / "python"),
        sys.executable,
    ]
    python_exe = sys.executable  # fallback
    import subprocess as sp
    for _candidate in _python_candidates:
        if not Path(_candidate).exists():
            continue
        try:
            _res = sp.run(
                [_candidate, "-c", "import faiss, pymongo"],
                capture_output=True, text=True, timeout=5
            )
            if _res.returncode == 0:
                python_exe = _candidate
                logger.info(f"Using Python with faiss+pymongo: {python_exe}")
                break
        except Exception:
            continue
    else:
        logger.warning("No Python with faiss+pymongo found. Case Memory (similarity search) may be unavailable.")

    import queue
    import threading
    import subprocess

    q = queue.Queue()
    proc_container = [None]  # Share reference to allow cancellation

    def run_subprocess_thread():
        alert_file = agentsearch_path / "alert.txt"
        report_path = agentsearch_path / "data" / "final_rca_report.json"

        # Write alert message so orchestrator.py reads it from alert.txt
        try:
            with open(alert_file, "w", encoding="utf-8") as fh:
                fh.write(message.strip())
        except Exception as exc:
            q.put({"type": "error", "line": str(exc)})
            q.put(None)
            return

        try:
            proc = subprocess.Popen(
                [python_exe, "orchestrator.py", "none", "skip"],
                cwd=str(agentsearch_path),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
                text=True,
                encoding="utf-8",
                errors="replace"
            )
            proc_container[0] = proc

            # Read stdout line by line
            for line in iter(proc.stdout.readline, ""):
                q.put({"type": "line", "line": line.rstrip("\r\n")})
            
            proc.wait()

            # Send the final JSON report as a 'done' event
            if report_path.exists():
                try:
                    with open(report_path, "r", encoding="utf-8") as fh:
                        report_data = json.load(fh)
                    q.put({"type": "done", "report": report_data})
                except Exception as exc:
                    q.put({"type": "done", "report": None, "error": f"Failed to parse report: {str(exc)}"})
            else:
                q.put({"type": "done", "report": None, "error": "Report file not generated"})

        except Exception as exc:
            q.put({"type": "error", "line": str(exc)})
        finally:
            try:
                if alert_file.exists():
                    os.unlink(alert_file)
            except Exception:
                pass
            q.put(None)  # Sentinel to stop generator

    async def event_generator():
        # Start thread
        t = threading.Thread(target=run_subprocess_thread, daemon=True)
        t.start()

        loop = asyncio.get_running_loop()
        try:
            while True:
                # Retrieve items from thread-safe queue in executor
                item = await loop.run_in_executor(None, q.get)
                if item is None:
                    break
                yield f"data: {json.dumps(item)}\n\n"
        except asyncio.CancelledError:
            # Client disconnected - terminate orchestrator process
            proc = proc_container[0]
            if proc:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            raise
        except Exception as exc:
            import traceback
            tb = traceback.format_exc()
            logger.error(f"RCA stream error: {exc}\n{tb}")
            yield f"data: {json.dumps({'type': 'error', 'line': f'{type(exc).__name__}: {str(exc)}\n{tb}'})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/rca-confirm")
async def confirm_rca_report(request: Request):
    """
    Called by the frontend when the user clicks '✓ Confirm Report'.
    Saves the validated RCA report to MongoDB via the LearningAgent,
    exactly like answering 'y' to the terminal prompt.
    """
    try:
        body = await request.json()
        report = body.get("report")
        note   = body.get("note", "")
        if not report:
            raise HTTPException(status_code=400, detail="report field is required")

        agentsearch_path = Path(__file__).parent.parent.parent / "AgentSearch"
        if not agentsearch_path.exists():
            raise HTTPException(status_code=500, detail="AgentSearch directory not found")

        # Run the learning in a background thread to avoid blocking the event loop
        import threading
        result_container = {"ok": False, "error": None}

        def _learn_thread():
            try:
                import sys as _sys
                _sys.path.insert(0, str(agentsearch_path))
                # Load .env for MONGO_URI
                _env_path = agentsearch_path / ".env"
                if _env_path.exists():
                    import os as _os
                    with open(_env_path, encoding="utf-8") as _f:
                        for _l in _f:
                            _l = _l.strip()
                            if _l and not _l.startswith("#") and "=" in _l:
                                _k, _v = _l.split("=", 1)
                                _os.environ.setdefault(_k.strip(), _v.strip())
                from agents.learning_agent import LearningAgent
                from agents.case_memory_agent import CaseMemoryAgent
                la = LearningAgent()
                la.learn(report, feedback={"approved": True, "note": note})
                cm = CaseMemoryAgent()
                indexed = cm.rebuild()
                result_container["ok"] = True
                result_container["indexed"] = indexed
            except Exception as exc:
                import traceback
                result_container["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"

        t = threading.Thread(target=_learn_thread, daemon=True)
        t.start()
        t.join(timeout=30)

        if result_container["error"]:
            logger.error(f"RCA confirm error: {result_container['error']}")
            raise HTTPException(status_code=500, detail=result_container["error"][:500])

        return {
            "status": "success",
            "message": "Report confirmed and saved to MongoDB.",
            "indexed": result_container.get("indexed", 0),
        }

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"RCA confirm unexpected error: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))



# ── Pending Alerts Moderation Endpoints ──────────────────────────────────────

class ConfirmPendingRequest(BaseModel):
    index: int        # Row index in the pending_review Excel file
    final_label: str  # Label validated or corrected by the admin


@app.get("/api/pending-alerts")
async def get_pending_alerts():
    """
    Return pending-review alerts where validated == 0 (not yet reviewed by admin).
    Read directly from pending_review.xlsx.
    """
    import pandas as pd
    import math

    pending_path = config.pending_path
    if not os.path.exists(pending_path):
        return {"items": [], "total": 0}

    try:
        df = pd.read_excel(pending_path, engine="openpyxl")
        df.columns = df.columns.str.strip()

        # ── Only show non-validated rows (validated == 0) ──
        if "validated" in df.columns:
            df = df[df["validated"].fillna(0).astype(int) == 0].copy()

        # Replace NaN with empty string for JSON serialization
        df = df.where(pd.notna(df), other="")

        items = []
        for i, row in df.iterrows():
            confidence = row.get("confidence", 0)
            if isinstance(confidence, float) and math.isnan(confidence):
                confidence = 0.0
            confidence = float(confidence)

            # Assign tier badge based on confidence
            if confidence >= 70:
                tier = "high"
            elif confidence >= 40:
                tier = "medium"
            else:
                tier = "low"

            # raw_message = original Slack/RabbitMQ alert
            # message = SBERT-cleaned version
            raw_msg = str(row.get("raw_message", "")).strip()
            clean_msg = str(row.get("message", "")).strip()

            raw_alert_id = row.get("raw_alert_id")
            try:
                if raw_alert_id in (None, "", "nan", "NaN"):
                    raw_alert_id = None
                else:
                    raw_alert_id = int(float(raw_alert_id))
            except (ValueError, TypeError):
                raw_alert_id = None

            items.append({
                "index": int(i),
                "raw_message": raw_msg if raw_msg else clean_msg,   # original alert
                "message": clean_msg,                                 # SBERT-cleaned
                "exception": str(row.get("exception", "")),
                "label": str(row.get("label", "")),                  # SBERT predicted
                "confidence": round(confidence, 1),
                "source": str(row.get("source", "")),
                "validated": 0,
                "tier": tier,
                "raw_alert_id": raw_alert_id,
            })

        return {"items": items, "total": len(items)}
    except Exception as e:
        logger.error(f"Error reading pending alerts: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/pending-alerts/confirm")
async def confirm_pending_alert(req: ConfirmPendingRequest):
    """
    Confirm a pending alert: move it to the training dataset with the validated label.
    The row is removed from pending_review.xlsx and appended to alerts_dataset.xlsx.
    """
    import pandas as pd

    pending_path = config.pending_path
    dataset_path = config.dataset_path

    if not os.path.exists(pending_path):
        raise HTTPException(status_code=404, detail="No pending alerts file found")

    try:
        df = pd.read_excel(pending_path, engine="openpyxl")
        df.columns = df.columns.str.strip()

        if req.index >= len(df):
            raise HTTPException(status_code=404, detail=f"Alert index {req.index} not found")

        row = df.iloc[req.index]
        raw_alert_id = row.get("raw_alert_id")
        try:
            if raw_alert_id in (None, "", "nan", "NaN") or (isinstance(raw_alert_id, float) and pd.isna(raw_alert_id)):
                raw_alert_id = None
            else:
                raw_alert_id = int(float(raw_alert_id))
        except (ValueError, TypeError):
            raw_alert_id = None

        # Move to training dataset via DatasetManager
        from core.dataset_manager import DatasetManager
        dm = DatasetManager(dataset_path=dataset_path, pending_path=pending_path)

        success = dm.save_to_dataset(
            message=str(row.get("message", "")),
            exception=str(row.get("exception", "Error")),
            label=req.final_label,
            http_code=0,
        )

        if not success:
            raise HTTPException(status_code=500, detail="Failed to save to dataset")

        # Save or update in raw_alerts DB if alert_manager is available
        if alert_manager:
            try:
                if raw_alert_id:
                    alert_manager.update_raw_alert_label(raw_alert_id, req.final_label, status="classified")
                else:
                    # Save a new raw alert now that it is validated
                    raw_msg = row.get("raw_message")
                    if pd.isna(raw_msg) or not str(raw_msg).strip():
                        raw_msg = row.get("message")
                    raw_msg = str(raw_msg)

                    from utils.agent_cleaning import process_alert
                    parsed = process_alert(raw_msg)
                    exc_type = str(row.get("exception") or parsed.get("exception") or "Error")

                    raw_alert = alert_manager.save_raw_alert(
                        message=raw_msg,
                        network=parsed.get("network") or None,
                        service=parsed.get("service") or None,
                        server_time=parsed.get("server_time"),
                        source_file=parsed.get("file", ""),
                        exception_code=parsed.get("exception_code", "0"),
                        http_code=int(parsed.get("http_code") or 0),
                        exception_type=exc_type,
                        severity=parsed.get("severity", "major"),
                        alert_source="pending_review",
                    )
                    alert_manager.update_raw_alert_label(raw_alert.id, req.final_label, status="classified")
            except Exception as db_err:
                logger.warning(f"Failed to update/create raw alert in DB: {db_err}")

        # Remove confirmed row from pending
        df = df.drop(index=req.index).reset_index(drop=True)
        tmp_path = pending_path.replace(".xlsx", "_tmp.xlsx")
        df.to_excel(tmp_path, index=False, engine="openpyxl")
        os.replace(tmp_path, pending_path)

        # Count how many are left
        remaining = len(df)
        return {
            "status": "success",
            "message": f"Alert confirmed with label '{req.final_label}' and added to training dataset.",
            "remaining": remaining,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error confirming pending alert: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/pending-alerts/{index}")
async def delete_pending_alert(index: int):
    """
    Reject/delete a pending alert without adding it to the dataset.
    """
    import pandas as pd

    pending_path = config.pending_path
    if not os.path.exists(pending_path):
        raise HTTPException(status_code=404, detail="No pending alerts file found")

    try:
        df = pd.read_excel(pending_path, engine="openpyxl")
        df.columns = df.columns.str.strip()

        if index >= len(df):
            raise HTTPException(status_code=404, detail=f"Alert index {index} not found")

        row = df.iloc[index]
        raw_alert_id = row.get("raw_alert_id")
        try:
            if raw_alert_id in (None, "", "nan", "NaN") or (isinstance(raw_alert_id, float) and pd.isna(raw_alert_id)):
                raw_alert_id = None
            else:
                raw_alert_id = int(float(raw_alert_id))
        except (ValueError, TypeError):
            raw_alert_id = None

        df = df.drop(index=index).reset_index(drop=True)
        tmp_path = pending_path.replace(".xlsx", "_tmp.xlsx")
        df.to_excel(tmp_path, index=False, engine="openpyxl")
        os.replace(tmp_path, pending_path)

        # Update status in DB to "rejected" if raw_alert_id is available
        if raw_alert_id and alert_manager:
            try:
                session = alert_manager._new_session()
                try:
                    alert = session.query(RawAlert).filter_by(id=raw_alert_id).first()
                    if alert:
                        alert.status = "rejected"
                        alert.updated_at = datetime.utcnow()
                        session.commit()
                except Exception:
                    session.rollback()
                    raise
                finally:
                    session.close()
            except Exception as db_err:
                logger.warning(f"Failed to reject raw alert in DB for ID {raw_alert_id}: {db_err}")

        return {"status": "success", "message": "Alert rejected and removed.", "remaining": len(df)}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting pending alert: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# Retrain state tracker (in-memory, reset on server restart)
_retrain_status: dict = {"running": False, "last_run": None, "last_result": None}


@app.post("/api/retrain")
async def trigger_retrain(background_tasks=None):
    """
    Trigger model retraining in a background subprocess using train_new.py.
    Only one retrain can run at a time.
    """
    global _retrain_status

    if _retrain_status["running"]:
        raise HTTPException(status_code=409, detail="A retraining session is already running. Please wait.")

    train_script = Path(__file__).parent.parent / "train_new.py"
    if not train_script.exists():
        raise HTTPException(status_code=500, detail="train_new.py not found")

    import threading

    def _run_training():
        global _retrain_status
        _retrain_status["running"] = True
        _retrain_status["last_result"] = None
        try:
            result = subprocess.run(
                [sys.executable, str(train_script)],
                capture_output=True,
                text=True,
                cwd=str(Path(__file__).parent.parent),
                timeout=1800,  # 30-minute max
            )
            success = result.returncode == 0
            _retrain_status["last_result"] = {
                "success": success,
                "returncode": result.returncode,
                "stdout": result.stdout[-3000:] if result.stdout else "",
                "stderr": result.stderr[-1000:] if result.stderr else "",
                "finished_at": datetime.utcnow().isoformat(),
            }
            logger.info(f"Retraining completed: success={success}")
        except subprocess.TimeoutExpired:
            _retrain_status["last_result"] = {"success": False, "error": "Timeout after 30 minutes"}
            logger.error("Retraining timed out after 30 minutes")
        except Exception as e:
            _retrain_status["last_result"] = {"success": False, "error": str(e)}
            logger.error(f"Retraining error: {e}")
        finally:
            _retrain_status["running"] = False
            _retrain_status["last_run"] = datetime.utcnow().isoformat()

    thread = threading.Thread(target=_run_training, daemon=True)
    thread.start()

    return {
        "status": "started",
        "message": "Retraining launched in background. Use GET /api/retrain/status to monitor progress.",
    }


@app.get("/api/retrain/status")
async def get_retrain_status():
    """Return the current status of the background retraining process."""
    return {
        "running": _retrain_status["running"],
        "last_run": _retrain_status["last_run"],
        "last_result": _retrain_status["last_result"],
    }


@app.get("/api/events")
async def sse_stream():
    """
    Server-Sent Events stream.
    The frontend connects once and receives real-time push events
    whenever a new alert is saved by the worker.

    Event format:
        data: {"type": "new_alert", "data": { ...alert fields... }}
    """
    queue: asyncio.Queue = asyncio.Queue(maxsize=50)
    _sse_clients.append(queue)

    async def generator():
        # Send an initial ping so the browser knows the connection is alive
        yield "data: {\"type\": \"connected\"}\n\n"
        try:
            while True:
                try:
                    # Wait for next event with a 20s keepalive heartbeat
                    payload = await asyncio.wait_for(queue.get(), timeout=20)
                    yield f"data: {payload}\n\n"
                except asyncio.TimeoutError:
                    # Send SSE comment as heartbeat to prevent proxy timeouts
                    yield ": heartbeat\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            if queue in _sse_clients:
                _sse_clients.remove(queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # Disable nginx buffering
            "Connection": "keep-alive",
        },
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host=config.api_host,
        port=config.api_port,
        log_level=config.log_level.lower(),
    )
