"""Read the saved calibration. The one source of the calibrated threshold."""

import json

from ..config import Settings


class CalibrationUnavailable(RuntimeError):
    pass


def load_calibration(settings: Settings) -> dict:
    """The saved summary, only if it was made with the configured embedding model."""
    try:
        data = json.loads(settings.calibration_path.read_text(encoding="utf-8"))
        made_with = (data["embedding_model"], data["embedding_revision"])
        float(data["threshold"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CalibrationUnavailable(
            "no readable calibration; run scripts/calibrate.py"
        ) from exc
    if made_with != (settings.embedding_model, settings.embedding_revision):
        raise CalibrationUnavailable(
            "calibration was made with a different embedding model; re-run it"
        )
    return data


def calibrated_threshold(settings: Settings) -> float:
    return float(load_calibration(settings)["threshold"])
