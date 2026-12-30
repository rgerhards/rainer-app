"""Lower only the historical tail of the one-shot analysis process."""
import logging
import os


def lower_priority():
    # systemd's priority on the Docker CLI does not propagate through docker exec.
    try:
        os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
    except (AttributeError, OSError):
        try:
            os.nice(19)
        except (AttributeError, OSError):
            logging.getLogger(__name__).warning("Historical analysis running at regular priority")
