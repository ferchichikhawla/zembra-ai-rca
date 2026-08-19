"""
Configuration management for alert classification system.
Loads configuration from environment variables and .env files.
"""
import os
from pathlib import Path
from typing import Any, Dict, Optional
from dataclasses import dataclass


def load_env_file(env_path: str = ".env") -> None:
    """
    Load environment variables from .env file.
    
    Args:
        env_path: Path to .env file
    """
    if not os.path.exists(env_path):
        return
    
    try:
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())
    except Exception as e:
        raise ValueError(f"Failed to load .env file: {e}")


@dataclass
class Config:
    """Configuration for alert classification system."""
    
    # Model Configuration
    sbert_model: str = "all-MiniLM-L6-v2"
    model_path: str = "models/sbert_classifier.joblib"
    dataset_path: str = "data/alerts_dataset_augmented_targeted.xlsx"
    pending_path: str = "data/pending_review.xlsx"
    
    # Training Configuration
    test_size: float = 0.2
    random_state: int = 42
    cv_folds: int = 3  # Reduced from 5 for faster training
    class_weight: str = "balanced"
    calibration_method: str = "sigmoid"
    calibration_cv: int = 2  # Reduced from 3 for faster calibration
    n_estimators: int = 100  # Reduced from 200 for faster training
    early_stopping_rounds: int = 10  # Enable early stopping
    
    # Prediction Configuration
    tta_enabled: bool = True
    tta_variants: int = 3
    confidence_threshold_autosave: float = 70.0
    confidence_threshold_groq: float = 50.0
    
    # API Configuration
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_timeout: float = 30.0
    max_message_length: int = 10000
    
    # Groq Configuration
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_temperature: float = 0.0
    
    # RabbitMQ Configuration
    rabbitmq_url: str = "amqp://admin:admin@localhost:5672"
    rabbitmq_queue: str = "alerts"
    rabbitmq_heartbeat: int = 300
    rabbitmq_blocked_timeout: int = 120
    
    # Logging Configuration
    log_level: str = "INFO"
    log_file: str = "logs/classifier.log"
    log_format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

    # Database Configuration (MySQL)
    db_url: str = ""
    db_driver: str = "mysql+pymysql"
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_name: str = "zembra_alerts"
    db_user: str = "root"
    db_password: str = ""
    
    @classmethod
    def from_env(cls, env_path: Optional[str] = None) -> "Config":
        """
        Load configuration from environment variables.
        
        Args:
            env_path: Optional path to .env file
            
        Returns:
            Config instance
        """
        # Load .env file if provided
        if env_path:
            load_env_file(env_path)
        else:
            # Try to load from default location
            default_env = Path(__file__).parent.parent / ".env"
            if default_env.exists():
                load_env_file(str(default_env))
        
        # Create config from environment variables
        config = cls(
            # Model Configuration
            sbert_model=os.getenv("SBERT_MODEL", cls.sbert_model),
            model_path=os.getenv("MODEL_PATH", cls.model_path),
            dataset_path=os.getenv("DATASET_PATH", cls.dataset_path),
            pending_path=os.getenv("PENDING_PATH", cls.pending_path),
            
            # Training Configuration
            test_size=float(os.getenv("TEST_SIZE", cls.test_size)),
            random_state=int(os.getenv("RANDOM_STATE", cls.random_state)),
            cv_folds=int(os.getenv("CV_FOLDS", cls.cv_folds)),
            class_weight=os.getenv("CLASS_WEIGHT", cls.class_weight),
            calibration_method=os.getenv("CALIBRATION_METHOD", cls.calibration_method),
            calibration_cv=int(os.getenv("CALIBRATION_CV", cls.calibration_cv)),
            n_estimators=int(os.getenv("N_ESTIMATORS", cls.n_estimators)),
            early_stopping_rounds=int(os.getenv("EARLY_STOPPING_ROUNDS", cls.early_stopping_rounds)),
            
            # Prediction Configuration
            tta_enabled=os.getenv("TTA_ENABLED", str(cls.tta_enabled)).lower() == "true",
            tta_variants=int(os.getenv("TTA_VARIANTS", cls.tta_variants)),
            confidence_threshold_autosave=float(os.getenv("CONFIDENCE_THRESHOLD_AUTOSAVE", cls.confidence_threshold_autosave)),
            confidence_threshold_groq=float(os.getenv("CONFIDENCE_THRESHOLD_GROQ", cls.confidence_threshold_groq)),
            
            # API Configuration
            api_host=os.getenv("API_HOST", cls.api_host),
            api_port=int(os.getenv("API_PORT", cls.api_port)),
            api_timeout=float(os.getenv("API_TIMEOUT", cls.api_timeout)),
            max_message_length=int(os.getenv("MAX_MESSAGE_LENGTH", cls.max_message_length)),
            
            # Groq Configuration
            groq_api_key=os.getenv("GROQ_API_KEY", cls.groq_api_key),
            groq_model=os.getenv("GROQ_MODEL", cls.groq_model),
            groq_temperature=float(os.getenv("GROQ_TEMPERATURE", cls.groq_temperature)),
            
            # RabbitMQ Configuration
            rabbitmq_url=os.getenv("RABBITMQ_URL", cls.rabbitmq_url),
            rabbitmq_queue=os.getenv("RABBITMQ_QUEUE", cls.rabbitmq_queue),
            rabbitmq_heartbeat=int(os.getenv("RABBITMQ_HEARTBEAT", cls.rabbitmq_heartbeat)),
            rabbitmq_blocked_timeout=int(os.getenv("RABBITMQ_BLOCKED_TIMEOUT", cls.rabbitmq_blocked_timeout)),
            
            # Logging Configuration
            log_level=os.getenv("LOG_LEVEL", cls.log_level),
            log_file=os.getenv("LOG_FILE", cls.log_file),
            log_format=os.getenv("LOG_FORMAT", cls.log_format),

            # Database Configuration
            db_url=os.getenv("DB_URL", cls.db_url),
            db_driver=os.getenv("DB_DRIVER", cls.db_driver),
            db_host=os.getenv("DB_HOST", cls.db_host),
            db_port=int(os.getenv("DB_PORT", cls.db_port)),
            db_name=os.getenv("DB_NAME", cls.db_name),
            db_user=os.getenv("DB_USER", cls.db_user),
            db_password=os.getenv("DB_PASSWORD", cls.db_password),
        )
        
        # Validate configuration
        config.validate()
        
        return config
    
    def validate(self) -> None:
        """
        Validate configuration values.
        
        Raises:
            ValueError: If configuration is invalid
        """
        # Validate thresholds
        if not 0 <= self.confidence_threshold_autosave <= 100:
            raise ValueError(f"confidence_threshold_autosave must be between 0 and 100, got {self.confidence_threshold_autosave}")
        
        if not 0 <= self.confidence_threshold_groq <= 100:
            raise ValueError(f"confidence_threshold_groq must be between 0 and 100, got {self.confidence_threshold_groq}")
        
        if not 0 < self.test_size < 1:
            raise ValueError(f"test_size must be between 0 and 1, got {self.test_size}")
        
        if self.cv_folds < 2:
            raise ValueError(f"cv_folds must be at least 2, got {self.cv_folds}")
        
        if self.calibration_method not in ["sigmoid", "isotonic"]:
            raise ValueError(f"calibration_method must be 'sigmoid' or 'isotonic', got {self.calibration_method}")
        
        if self.max_message_length <= 0:
            raise ValueError(f"max_message_length must be positive, got {self.max_message_length}")
        
        if self.api_timeout <= 0:
            raise ValueError(f"api_timeout must be positive, got {self.api_timeout}")

    def build_db_url(self) -> str:
        """
        Build SQLAlchemy DB URL.

        If DB_URL is set, it is returned as-is.
        """
        if self.db_url:
            return self.db_url

        auth = ""
        if self.db_user and self.db_password:
            auth = f"{self.db_user}:{self.db_password}@"
        elif self.db_user:
            auth = f"{self.db_user}@"

        return (
            f"{self.db_driver}://{auth}"
            f"{self.db_host}:{self.db_port}/{self.db_name}"
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """
        Convert configuration to dictionary.
        
        Returns:
            Configuration as dictionary
        """
        return {
            "model": {
                "sbert_model": self.sbert_model,
                "model_path": self.model_path,
            },
            "training": {
                "test_size": self.test_size,
                "random_state": self.random_state,
                "cv_folds": self.cv_folds,
                "class_weight": self.class_weight,
                "calibration": {
                    "method": self.calibration_method,
                    "cv": self.calibration_cv,
                },
            },
            "prediction": {
                "tta_enabled": self.tta_enabled,
                "tta_variants": self.tta_variants,
                "confidence_threshold_autosave": self.confidence_threshold_autosave,
                "confidence_threshold_groq": self.confidence_threshold_groq,
            },
            "data": {
                "dataset_path": self.dataset_path,
                "pending_path": self.pending_path,
            },
            "api": {
                "host": self.api_host,
                "port": self.api_port,
                "timeout": self.api_timeout,
                "max_message_length": self.max_message_length,
            },
            "groq": {
                "api_key": "***" if self.groq_api_key else "",
                "model": self.groq_model,
                "temperature": self.groq_temperature,
            },
            "rabbitmq": {
                "url": self.rabbitmq_url,
                "queue": self.rabbitmq_queue,
                "heartbeat": self.rabbitmq_heartbeat,
                "blocked_timeout": self.rabbitmq_blocked_timeout,
            },
            "logging": {
                "level": self.log_level,
                "file": self.log_file,
            },
            "database": {
                "url": self.db_url,
                "driver": self.db_driver,
                "host": self.db_host,
                "port": self.db_port,
                "name": self.db_name,
                "user": self.db_user,
                "password": "***" if self.db_password else "",
            },
        }


# Global config instance
_config: Optional[Config] = None


def get_config() -> Config:
    """
    Get global configuration instance.
    
    Returns:
        Config instance
    """
    global _config
    if _config is None:
        _config = Config.from_env()
    return _config


def set_config(config: Config) -> None:
    """
    Set global configuration instance.
    
    Args:
        config: Config instance to set
    """
    global _config
    _config = config
