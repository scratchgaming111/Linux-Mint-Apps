"""Face ID Login — local facial recognition authentication for Linux."""

__version__ = "1.1.1"

APP_NAME = "Face ID Login"
PKG_NAME = "face-id-login"

THRESHOLD_PRESETS = {
    "lenient": {
        "label": "Lenient (0.32)",
        "value": 0.32,
        "description": "Faster unlock in varied lighting/angles; slightly higher false-match risk.",
    },
    "recommended": {
        "label": "Recommended (0.38)",
        "value": 0.38,
        "description": "Recommended balance for daily desktop login (above OpenCV's 0.363 baseline).",
    },
    "strict": {
        "label": "Strict (0.45)",
        "value": 0.45,
        "description": "High security; requires a clear front-facing match.",
    },
}

DEFAULT_THRESHOLD = 0.38
MIN_THRESHOLD = 0.20
MAX_THRESHOLD = 0.80

DEFAULT_MIN_DISTANCE_CM = 20.0
DEFAULT_MAX_DISTANCE_CM = 85.0
MIN_DISTANCE_BOUND_CM = 10.0
MAX_DISTANCE_BOUND_CM = 250.0

DEFAULT_HFOV_DEG = 65.0
AVG_IPD_CM = 6.3
AVG_FACE_WIDTH_CM = 14.5
