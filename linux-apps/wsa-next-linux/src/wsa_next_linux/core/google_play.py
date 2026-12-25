"""Google Play device certification & registration helpers (matching upstream)."""

from __future__ import annotations

from .. import GOOGLE_UNCERTIFIED_URL
from ..backends.adb_device import AdbBackend
from ..bridges.registration import digest_gsf_id
from ..config import Settings, save_settings
from ..desktop_integration import copy_to_clipboard, open_url


def register_google_play(
    settings: Settings,
    *,
    android_id: str | None = None,
    open_browser: bool = True,
) -> tuple[bool, str]:
    """Read GSF ID (if not given), copy to clipboard, open Google's uncertified page."""
    gsf_id = (android_id or "").strip()
    if not gsf_id:
        adb = AdbBackend(target=settings.adb_target)
        gsf_id = adb.read_gsf_android_id() or ""
    if not gsf_id or not gsf_id.isdigit():
        return (
            False,
            "Could not read GSF android_id yet. Make sure Android is booted and root ADB is enabled, "
            "or pass --id <digits>.",
        )

    copied = copy_to_clipboard(gsf_id)
    opened = open_url(GOOGLE_UNCERTIFIED_URL) if open_browser else False

    digest = digest_gsf_id(gsf_id)
    if digest not in settings.registered_gsf_digests:
        settings.registered_gsf_digests.append(digest)
        save_settings(settings)

    parts = [f"GSF ID: {gsf_id}"]
    parts.append("copied to clipboard" if copied else "clipboard tool unavailable (copy manually)")
    if open_browser:
        parts.append(f"opened {GOOGLE_UNCERTIFIED_URL}" if opened else f"open {GOOGLE_UNCERTIFIED_URL}")
    return True, " — ".join(parts)


def refresh_google_play_check(settings: Settings) -> tuple[bool, str]:
    """Clear Play services cached verdict files and trigger checkin (mirrors refresh-google-play)."""
    adb = AdbBackend(target=settings.adb_target)
    status = adb.status()
    if not status.running:
        return False, "No running ADB device connected."

    cmds = [
        "rm -f /data/data/com.google.android.gms/shared_prefs/uncertified_status.xml",
        "rm -f /data/data/com.google.android.gms/files/checkin*",
        "am broadcast -a android.server.checkin.CHECKIN",
    ]
    outputs: list[str] = []
    ok = True
    for cmd in cmds:
        proc = adb.run("shell", cmd, timeout=10.0)
        if proc.returncode != 0:
            ok = False
        if proc.stdout.strip():
            outputs.append(proc.stdout.strip())
    return ok, "\n".join(outputs) or "Triggered Google Play check-in refresh."
