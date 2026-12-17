import json
import logging
from datetime import datetime , timezone

from app.core.config import settings


class JsonFormatter(logging.Formatter):
    def format(self,record):
        log = {
            "time": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage()
        }

        # Include any extra data attached to the log record
        data = getattr(record, "data", None)
        if data:
            log.update(data)

        # Include exception information if present
        if record.exc_info:
            log["error"] = self.formatException(record.exc_info)

        return json.dumps(log,default=str)


def setup_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(settings.log_level)

