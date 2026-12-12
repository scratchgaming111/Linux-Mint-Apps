"""Storage threshold policy evaluation for USB drives."""

from __future__ import annotations

from dataclasses import dataclass

from .config import AppSettings

BYTES_PER_GB = 1_000_000_000
BYTES_PER_GIB = 1024 ** 3


@dataclass(frozen=True)
class ThresholdEvaluation:
    """Result of checking a drive's capacity against the configured threshold."""

    allowed: bool
    threshold_gb: int
    drive_size_bytes: int
    drive_size_gb: float
    drive_size_gib: float
    strict_smaller_than: bool
    headline: str
    message: str


def format_capacity(size_bytes: int) -> str:
    """Format byte size with decimal GB (drive label units) and GiB."""
    if size_bytes <= 0:
        return "0 B"
    gb = size_bytes / BYTES_PER_GB
    gib = size_bytes / BYTES_PER_GIB
    if gb >= 1000:
        tb = gb / 1000.0
        return f"{tb:.2f} TB ({gb:.0f} GB / {gib:.1f} GiB)"
    if gb >= 1:
        return f"{gb:.1f} GB ({gib:.1f} GiB)"
    mb = size_bytes / 1_000_000
    return f"{mb:.1f} MB"


def evaluate_drive_threshold(
    size_bytes: int,
    settings: AppSettings,
    drive_name: str = "Selected drive",
) -> ThresholdEvaluation:
    """Evaluate whether a drive is within the configured USB storage threshold."""
    clean = settings.sanitized()
    threshold_gb = clean.storage_threshold_gb
    threshold_bytes = threshold_gb * BYTES_PER_GB
    size_gb = size_bytes / BYTES_PER_GB
    size_gib = size_bytes / BYTES_PER_GIB

    if clean.strict_smaller_than:
        exceeded = size_bytes >= threshold_bytes
        comparator_text = f"smaller than {threshold_gb} GB"
    else:
        exceeded = size_bytes > threshold_bytes
        comparator_text = f"{threshold_gb} GB or smaller"

    if exceeded:
        headline = f"Large Storage Warning — Exceeds {threshold_gb} GB Threshold"
        message = (
            f"{drive_name} has {size_gb:.1f} GB ({size_gib:.1f} GiB) of storage, "
            f"which exceeds your {threshold_gb} GB flash threshold. "
            f"This drive has large storage and cannot be used — it must be "
            f"{comparator_text} (or adjust the threshold in Settings)."
        )
        return ThresholdEvaluation(
            allowed=False,
            threshold_gb=threshold_gb,
            drive_size_bytes=size_bytes,
            drive_size_gb=size_gb,
            drive_size_gib=size_gib,
            strict_smaller_than=clean.strict_smaller_than,
            headline=headline,
            message=message,
        )

    return ThresholdEvaluation(
        allowed=True,
        threshold_gb=threshold_gb,
        drive_size_bytes=size_bytes,
        drive_size_gb=size_gb,
        drive_size_gib=size_gib,
        strict_smaller_than=clean.strict_smaller_than,
        headline=f"Within {threshold_gb} GB Threshold",
        message=(
            f"{drive_name} ({size_gb:.1f} GB / {size_gib:.1f} GiB) is within your "
            f"{threshold_gb} GB flash threshold."
        ),
    )
