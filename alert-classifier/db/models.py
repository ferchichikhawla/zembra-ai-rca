"""
Database models for alert storage.
"""
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

Base = declarative_base()


class RawAlert(Base):
    """
    Raw alert table - stores alerts BEFORE cleaning.
    This is the first table where alerts are saved when received by worker.
    """
    __tablename__ = "raw_alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Extracted fields from raw message
    network = Column(String(255))           # Site web scrappé (ex: JustDial, Yell, App Store)
    service = Column(String(255))           # Composant interne (ex: Redis, Proxy, RateLimiter)
    server_time = Column(DateTime)          # Date/heure extraite du message
    type_erreur = Column(String(100))       # Type d'erreur (label classifié)
    source_file = Column(String(255))       # Fichier source extrait
    exception_code = Column(String(50))     # Code PHP interne (ex: 0, 23000)
    http_code = Column(Integer, default=0)  # Code HTTP du serveur cible (ex: 502, 404, 429)
    exception_type = Column(String(255))    # Type d'exception (défaut: "Error")
    severity = Column(String(20))           # major, minor, reminder
    
    # Original message BEFORE cleaning
    message = Column(Text, nullable=False)
    
    # Metadata
    alert_source = Column(String(100))      # rabbitmq, excel, api, etc.
    status = Column(String(50), default="new")  # new, classified, reviewed, resolved
    occurence_count = Column(Integer, default=1) # Compteur d'alertes identiques
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Alert(Base):
    """Alert table for dashboard - stores alerts AFTER classification."""
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Link to raw alert
    raw_alert_id = Column(Integer)          # Reference to raw_alerts.id
    
    # Raw alert data (copy for quick access)
    raw_message = Column(Text, nullable=False)
    cleaned_message = Column(Text)
    exception = Column(String(255))
    
    # Classification results
    label = Column(String(100), nullable=False)
    confidence = Column(Float)
    source = Column(String(50))  # sbert, groq, rule
    
    # Metadata
    alert_source = Column(String(100))  # rabbitmq, excel, api, etc.
    status = Column(String(50), default="new")  # new, reviewed, resolved
    
    # Root cause analysis (optional)
    root_cause = Column(Text)
    solution = Column(Text)
    code_fix = Column(Text)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)
    
    # Additional fields
    top3 = Column(Text)  # JSON string of top 3 predictions
    reason = Column(Text)  # Groq reason if used
    reviewed_by = Column(String(100))
    notes = Column(Text)


class AlertStats(Base):
    """Aggregated statistics for dashboard."""
    __tablename__ = "alert_stats"

    id = Column(Integer, primary_key=True)
    date = Column(DateTime, nullable=False)
    label = Column(String(100), nullable=False)
    count = Column(Integer, default=0)
    avg_confidence = Column(Float)
    

class Administrator(Base):
    """
    Administrator model for dashboard users.
    """
    __tablename__ = "administrators"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(255), unique=True, nullable=False)
    password = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


# Database setup
def init_db(db_url: str):
    """Initialize database."""
    engine = create_engine(db_url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def get_session(db_url: str):
    """Get database session."""
    engine = create_engine(db_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine)
    return Session()
