"""
Alert Manager - Store and retrieve alerts from database.
"""
import json
from datetime import datetime, timedelta
from typing import List, Optional, Dict
from sqlalchemy import desc, func, create_engine
from sqlalchemy.orm import sessionmaker

from .models import RawAlert, Alert, AlertStats, get_session, init_db


class AlertManager:
    """Manage alerts in database for dashboard."""

    def __init__(self, db_url: str):
        self.db_url = db_url
        init_db(db_url)
        self.engine = create_engine(
            db_url,
            pool_pre_ping=True,      # ping connection before use (detects stale connections)
            pool_recycle=1800,       # recycle connections every 30 min (below MySQL wait_timeout)
            pool_size=5,
            max_overflow=10,
        )
        self.SessionFactory = sessionmaker(bind=self.engine)
        # Keep a long-lived session only for READ queries (dashboard, etc.).
        # All WRITE operations use short-lived sessions via _new_session().
        self.session = self.SessionFactory()

    def _new_session(self):
        """Return a fresh session.  Caller is responsible for close()."""
        return self.SessionFactory()

    def _ensure_session(self):
        """Ensure the shared read session is active; reconnect if stale."""
        try:
            from sqlalchemy import text
            self.session.execute(text("SELECT 1"))
        except Exception:
            try:
                self.session.rollback()
            except Exception:
                pass
            self.session = self.SessionFactory()

    # ------------------------------------------------------------------
    # Save RAW alerts (BEFORE cleaning)
    # ------------------------------------------------------------------

    def save_raw_alert(
        self,
        message: str,
        network: str = None,
        service: str = None,
        server_time: datetime = None,
        type_erreur: str = None,
        source_file: str = None,
        exception_code: str = None,
        http_code: int = 0,
        exception_type: str = "Error",
        severity: str = None,
        alert_source: str = "unknown",
    ) -> RawAlert:
        """
        Save a raw alert BEFORE cleaning.

        Uses a dedicated short-lived session so the returned RawAlert.id
        is always valid and never tied to a stale shared session.

        Returns:
            RawAlert object (detached from session, id is set)
        """
        # Parse server_time
        db_server_time = None
        if server_time is not None:
            if hasattr(server_time, "date"):
                db_server_time = server_time
            elif isinstance(server_time, str) and server_time.strip():
                try:
                    db_server_time = datetime.strptime(server_time.strip(), "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    try:
                        db_server_time = datetime.strptime(server_time.strip(), "%Y-%m-%d")
                    except ValueError:
                        pass

        target_date = db_server_time.date() if db_server_time else datetime.utcnow().date()

        session = self._new_session()
        try:
            # Check for an identical alert on the same date / network
            existing = session.query(RawAlert).filter(
                RawAlert.network == network,
                RawAlert.exception_type == (exception_type or "Error"),
                func.date(RawAlert.server_time) == target_date
            ).first()

            if existing:
                existing.occurence_count += 1
                existing.updated_at = datetime.utcnow()
                # Backfill missing/empty fields (use explicit 'is None' — not falsy —
                # because exception_code="0" and http_code=0 are valid non-empty values).
                if existing.exception_code is None and exception_code is not None:
                    existing.exception_code = exception_code
                if (existing.http_code is None or existing.http_code == 0) and http_code:
                    existing.http_code = http_code
                if (existing.source_file is None or existing.source_file == "Unknown") and source_file:
                    existing.source_file = source_file
                if existing.severity is None and severity:
                    existing.severity = severity
                session.commit()
                # refresh() reloads all columns into __dict__ while the session is
                # still open; expunge() then detaches safely (no lazy-load needed).
                session.refresh(existing)
                session.expunge(existing)
                return existing

            alert = RawAlert(
                message=message,
                network=network,
                service=service,
                server_time=db_server_time,
                type_erreur=type_erreur,
                source_file=source_file,
                exception_code=exception_code,
                http_code=http_code or 0,
                exception_type=exception_type or "Error",
                severity=severity,
                alert_source=alert_source,
                status="new",
                occurence_count=1,
            )
            session.add(alert)
            session.commit()
            session.refresh(alert)
            session.expunge(alert)
            return alert
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update_raw_alert_label(self, raw_alert_id: int, label: str, status: str = "classified"):
        """Update the type_erreur field and status after classification or moderation.

        Uses a dedicated short-lived session so it never conflicts with
        the session used in save_raw_alert (fixes StaleDataError).
        """
        session = self._new_session()
        try:
            alert = session.query(RawAlert).filter_by(id=raw_alert_id).first()
            if alert:
                alert.type_erreur = label
                alert.status = status
                alert.updated_at = datetime.utcnow()
                session.commit()
            return alert
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Save classified alerts (AFTER cleaning)
    # ------------------------------------------------------------------

    def save_alert(
        self,
        raw_message: str,
        label: str,
        confidence: float,
        source: str,
        cleaned_message: str = "",
        exception: str = "",
        alert_source: str = "unknown",
        top3: List[Dict] = None,
        reason: str = "",
        root_cause: str = "",
        solution: str = "",
        code_fix: str = "",
        raw_alert_id: int = None,
    ) -> Alert:
        """
        Save a classified alert to database.
        
        Returns:
            Alert object
        """
        self._ensure_session()
        alert = Alert(
            raw_alert_id=raw_alert_id,
            raw_message=raw_message,
            cleaned_message=cleaned_message,
            exception=exception,
            label=label,
            confidence=confidence,
            source=source,
            alert_source=alert_source,
            top3=json.dumps(top3) if top3 else None,
            reason=reason,
            root_cause=root_cause,
            solution=solution,
            code_fix=code_fix,
            status="new",
        )
        
        self.session.add(alert)
        self.session.commit()
        
        return alert

    def update_alert(
        self,
        alert_id: int,
        status: str = None,
        root_cause: str = None,
        solution: str = None,
        code_fix: str = None,
        reviewed_by: str = None,
        notes: str = None,
    ) -> Optional[Alert]:
        """Update an existing alert."""
        alert = self.session.query(Alert).filter_by(id=alert_id).first()
        
        if not alert:
            return None
        
        if status:
            alert.status = status
            if status == "resolved":
                alert.resolved_at = datetime.utcnow()
        
        if root_cause:
            alert.root_cause = root_cause
        if solution:
            alert.solution = solution
        if code_fix:
            alert.code_fix = code_fix
        if reviewed_by:
            alert.reviewed_by = reviewed_by
        if notes:
            alert.notes = notes
        
        alert.updated_at = datetime.utcnow()
        self.session.commit()
        
        return alert

    # ------------------------------------------------------------------
    # Query RAW alerts
    # ------------------------------------------------------------------

    def get_raw_alerts(
        self,
        status: str = None,
        network: str = None,
        type_erreur: str = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[RawAlert]:
        """Get raw alerts with optional filters."""
        query = self.session.query(RawAlert)
        
        if status:
            query = query.filter(RawAlert.status == status)
        if network:
            query = query.filter(RawAlert.network == network)
        if type_erreur:
            query = query.filter(RawAlert.type_erreur == type_erreur)
        
        return query.order_by(desc(RawAlert.created_at)).limit(limit).offset(offset).all()

    def get_raw_alert_by_id(self, alert_id: int) -> Optional[RawAlert]:
        """Get a single raw alert by ID."""
        return self.session.query(RawAlert).filter_by(id=alert_id).first()

    # ------------------------------------------------------------------
    # Query classified alerts
    # ------------------------------------------------------------------

    def get_alerts(
        self,
        status: str = None,
        label: str = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Alert]:
        """Get alerts with optional filters."""
        query = self.session.query(Alert)
        
        if status:
            query = query.filter(Alert.status == status)
        if label:
            query = query.filter(Alert.label == label)
        
        return query.order_by(desc(Alert.created_at)).limit(limit).offset(offset).all()

    def get_alert_by_id(self, alert_id: int) -> Optional[Alert]:
        """Get a single alert by ID."""
        return self.session.query(Alert).filter_by(id=alert_id).first()

    def get_recent_alerts(self, hours: int = 24, limit: int = 100) -> List[Alert]:
        """Get alerts from the last X hours."""
        since = datetime.utcnow() - timedelta(hours=hours)
        return (
            self.session.query(Alert)
            .filter(Alert.created_at >= since)
            .order_by(desc(Alert.created_at))
            .limit(limit)
            .all()
        )

    # ------------------------------------------------------------------
    # Statistics for dashboard
    # ------------------------------------------------------------------

    def get_label_counts(self, days: int = 7) -> Dict[str, int]:
        """Get count of alerts per label."""
        since = datetime.utcnow() - timedelta(days=days)
        
        results = (
            self.session.query(
                Alert.label,
                func.count(Alert.id).label("count")
            )
            .filter(Alert.created_at >= since)
            .group_by(Alert.label)
            .all()
        )
        
        return {r.label: r.count for r in results}

    def get_network_counts(self, days: int = 7) -> Dict[str, int]:
        """Get count of alerts per network."""
        since = datetime.utcnow() - timedelta(days=days)
        
        results = (
            self.session.query(
                RawAlert.network,
                func.count(RawAlert.id).label("count")
            )
            .filter(RawAlert.created_at >= since)
            .filter(RawAlert.network.isnot(None))
            .group_by(RawAlert.network)
            .all()
        )
        
        return {r.network: r.count for r in results}

    def get_status_counts(self) -> Dict[str, int]:
        """Get count of alerts per status."""
        results = (
            self.session.query(
                Alert.status,
                func.count(Alert.id).label("count")
            )
            .group_by(Alert.status)
            .all()
        )
        
        return {r.status: r.count for r in results}

    def get_daily_counts(self, days: int = 7) -> Dict[str, int]:
        """Get count of alerts per day."""
        since = datetime.utcnow() - timedelta(days=days)
        
        results = (
            self.session.query(
                func.date(Alert.created_at).label("date"),
                func.count(Alert.id).label("count")
            )
            .filter(Alert.created_at >= since)
            .group_by(func.date(Alert.created_at))
            .all()
        )
        
        return {str(r.date): r.count for r in results}

    def get_avg_confidence_by_label(self) -> Dict[str, float]:
        """Get average confidence per label."""
        results = (
            self.session.query(
                Alert.label,
                func.avg(Alert.confidence).label("avg_conf")
            )
            .group_by(Alert.label)
            .all()
        )
        
        return {r.label: round(r.avg_conf, 2) for r in results}

    def get_dashboard_stats(self) -> Dict:
        """Get all stats for dashboard."""
        return {
            "total_alerts": self.session.query(Alert).count(),
            "total_raw_alerts": self.session.query(RawAlert).count(),
            "new_alerts": self.session.query(Alert).filter(Alert.status == "new").count(),
            "resolved_alerts": self.session.query(Alert).filter(Alert.status == "resolved").count(),
            "label_counts": self.get_label_counts(),
            "network_counts": self.get_network_counts(),
            "status_counts": self.get_status_counts(),
            "daily_counts": self.get_daily_counts(),
            "avg_confidence": self.get_avg_confidence_by_label(),
        }

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close(self):
        """Close database session."""
        self.session.close()
