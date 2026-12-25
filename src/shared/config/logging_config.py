"""
Logging configuration for the application
"""
import logging
import logging.config
import os
from pathlib import Path
from typing import Dict, Any
import json

from .settings import settings

# Libraries that report every request and file they look for. Their errors are still shown
NOISY_LOGGERS = {
    "httpx": logging.WARNING,
    "httpx2": logging.WARNING,
    "httpcore": logging.WARNING,
    "httpcore2": logging.WARNING,
    "sentence_transformers": logging.WARNING,
    "huggingface_hub": logging.ERROR,  # it warns on every start that no token is set
}

def get_logging_config(log_level: str) -> Dict[str, Any]:
    """
    Get logging configuration based on settings
    """
    base_config = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                # LOG_FORMAT is "json", "console" or a format of its own
                "format": settings.LOG_FORMAT if "%(" in settings.LOG_FORMAT else settings.LOG_CONSOLE_FORMAT,
                "datefmt": "%Y-%m-%d %H:%M:%S"
            },
            "json": {
                "format": json.dumps({
                    "timestamp": "%(asctime)s",
                    "name": "%(name)s",
                    "level": "%(levelname)s",
                    "message": "%(message)s",
                    "module": "%(module)s",
                    "function": "%(funcName)s",
                    "line": "%(lineno)d",
                    "process": "%(process)d",
                    "thread": "%(thread)d"
                }),
                "datefmt": "%Y-%m-%d %H:%M:%S"
            }
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "level": log_level.upper(),
                "formatter": "default",
                "stream": "ext://sys.stdout"
            }
        },
        "loggers": {
            "": {  # Root logger
                "handlers": ["console"],
                "level": log_level.upper(),
                "propagate": False
            },
            "uvicorn": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False
            },
            "uvicorn.access": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False
            },
            "uvicorn.error": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False
            },
            "fastapi": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False
            }
        }
    }
    
    # Add file handler if LOG_FILE is configured
    if settings.LOG_FILE:
        log_path = Path(settings.LOG_FILE)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        
        base_config["handlers"]["file"] = {
            "class": "logging.handlers.RotatingFileHandler",
            "level": log_level.upper(),
            "formatter": "default" if settings.is_development else "json",
            "filename": str(log_path),
            "maxBytes": settings.LOG_MAX_SIZE,
            "backupCount": settings.LOG_BACKUP_COUNT,
            "encoding": "utf-8"
        }
        
        # Add file handler to root logger
        base_config["loggers"][""]["handlers"].append("file")
    
    return base_config

def setup_logging(log_level: str = None):
    """
    Setup logging configuration
    """
    # Read by the model libraries when first imported, so set before the app is
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")  # it resets its own level when imported
    config = get_logging_config(log_level or settings.LOG_LEVEL)
    logging.config.dictConfig(config)
    
    # Set third-party loggers
    for name, level in NOISY_LOGGERS.items():
        logging.getLogger(name).setLevel(level)
    # logging.getLogger("openai").setLevel(logging.WARNING)
    # logging.getLogger("httpx").setLevel(logging.WARNING)
    # logging.getLogger("httpcore").setLevel(logging.WARNING)
    # logging.getLogger("uvicorn").setLevel(logging.INFO)
    # logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    # logging.getLogger("uvicorn.access").setLevel(logging.INFO)
    # logging.getLogger("fastapi").setLevel(logging.INFO)
    
    # Log startup message
    logger = logging.getLogger(__name__)
    logger.info(f"Logging configured with level: {settings.LOG_LEVEL}")
    logger.info(f"Application environment: {settings.APP_ENV}")
    
    if settings.is_development:
        logger.info("Running in development mode")
    elif settings.is_production:
        logger.info("Running in production mode")

    return config