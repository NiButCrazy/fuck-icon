"""日志初始化：文件 + 内存队列（GUI 日志子页消费）。

所有模块统一 `from app.applog import log` 使用同一 logger；
GUI 通过 log_queue 换取实时日志行，CLI 不消费队列也不受影响。
"""

import logging
import queue
from datetime import datetime

from app.config import LOG_DIR

log_queue: "queue.Queue[str]" = queue.Queue()


class QueueHandler(logging.Handler):
    def emit(self, record):
        log_queue.put(self.format(record))


def _setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"app_{datetime.now():%Y%m%d}.log"
    fmt = logging.Formatter(
        "%(asctime)s.%(msecs)03d [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logger = logging.getLogger("icon_tool")
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    qh = QueueHandler()
    qh.setFormatter(fmt)
    logger.addHandler(qh)
    return logger, log_path


log, LOG_PATH = _setup_logging()
