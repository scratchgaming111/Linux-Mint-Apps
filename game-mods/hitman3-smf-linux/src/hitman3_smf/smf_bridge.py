from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from .detector import Hitman3Install, WineRuntimeInfo, detect_wine_runtime


def find_smf_runtime_dir() -> Path:
    """Locate the modified Simple Mod Framework runtime directory."""
    env_dir = os.environ.get("SMF_RUNTIME_DIR")
    if env_dir and Path(env_dir).is_dir():
        return Path(env_dir).resolve()

    repo_candidate = Path(__file__).resolve().parents[2] / "smf"
    if (repo_candidate / "compiled" / "main.js").is_file():
        return repo_candidate

    system_candidate = Path("/usr/lib/hitman3-smf-linux/smf")
    if system_candidate.is_dir():
        return system_candidate

    raise FileNotFoundError(
        "Could not locate the modified Simple Mod Framework runtime directory."
    )


def find_mod_manager_binary(smf_runtime: Path) -> Path:
    """Return the built Linux Electron Mod Manager executable."""
    unpacked = smf_runtime / "Mod Manager" / "dist" / "linux-unpacked"
    if not unpacked.is_dir():
        raise FileNotFoundError(f"Mod Manager Linux build not found at {unpacked}")

    for candidate_name in ("modmanager", "Mod Manager", "mod-manager"):
        candidate = unpacked / candidate_name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate

    for item in unpacked.iterdir():
        if (
            item.is_file()
            and os.access(item, os.X_OK)
            and not item.suffix
            and "sandbox" not in item.name.lower()
        ):
            return item

    raise FileNotFoundError(f"No executable Mod Manager binary found in {unpacked}")


def _link_or_replace(link_path: Path, target: Path) -> None:
    if link_path.is_symlink():
        if link_path.resolve() == target.resolve():
            return
        link_path.unlink()
    elif link_path.exists():
        # Preserve real user directories if they are not runtime links
        if link_path.is_dir():
            shutil.rmtree(link_path)
        else:
            link_path.unlink()
    link_path.symlink_to(target)


def _ensure_default_config(smf_dir: Path, smf_runtime: Path) -> None:
    config_path = smf_dir / "config.json"
    if not config_path.is_file():
        template = smf_runtime / "For Build" / "config.json"
        if template.is_file():
            data = json.loads(template.read_text(encoding="utf-8"))
        else:
            data = {
                "runtimePath": "../Runtime",
                "retailPath": "../Retail",
                "skipIntro": False,
                "outputToSeparateDirectory": False,
                "loadOrder": [],
                "modOptions": {},
                "outputConfigToAppDataOnDeploy": True,
                "knownMods": [],
            }
        data["runtimePath"] = "../Runtime"
        data["retailPath"] = "../Retail"
        config_path.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
        return

    try:
        raw = config_path.read_text(encoding="utf-8")
        # Normalize Windows backslashes in path keys if migrated from Windows
        if "..\\\\Runtime" in raw or "..\\\\Retail" in raw:
            updated = raw.replace("..\\\\Runtime", "../Runtime").replace(
                "..\\\\Retail", "../Retail"
            )
            config_path.write_text(updated, encoding="utf-8")
    except OSError:
        pass


def provision_smf_workspace(
    install: Hitman3Install,
    wine_info: WineRuntimeInfo | None = None,
) -> Path:
    """Prepare ``<HITMAN 3>/Simple Mod Framework`` with Linux runtime links and user config."""
    if not install.is_full_install:
        raise ValueError(
            "Refusing to provision Simple Mod Framework for an incomplete HITMAN 3 install."
        )

    smf_runtime = find_smf_runtime_dir()
    smf_dir = Path(install.smf_dir)
    smf_dir.mkdir(parents=True, exist_ok=True)
    (smf_dir / "Mods").mkdir(exist_ok=True)
    (smf_dir / "Mod Manager").mkdir(exist_ok=True)

    _ensure_default_config(smf_dir, smf_runtime)

    for static_name in (
        "cleanPackageDefinition.txt",
        "cleanThumbs.dat",
        "cleanMicrosoftThumbs.dat",
    ):
        dst = smf_dir / static_name
        src_for_build = smf_runtime / "For Build" / static_name
        src_root = smf_runtime / static_name
        src = src_for_build if src_for_build.is_file() else src_root
        if not dst.is_file() and src.is_file():
            shutil.copy2(src, dst)

    runtime_links = {
        "compiled": smf_runtime / "compiled",
        "node_modules": smf_runtime / "node_modules",
        "Third-Party": smf_runtime / "Third-Party",
        "Info": smf_runtime / "docs",
        "package.json": smf_runtime / "package.json",
    }
    for name, target in runtime_links.items():
        if target.exists():
            _link_or_replace(smf_dir / name, target)

    if wine_info is None:
        wine_info = detect_wine_runtime()
    if wine_info.available:
        ensure_proton_prefix(wine_info)

    return smf_dir


def get_compat_prefix_dir() -> Path:
    xdg_data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return xdg_data / "hitman3-smf-linux" / "proton-compat"


def build_smf_env(smf_dir: Path, wine_info: WineRuntimeInfo | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["SMF_HOME"] = str(smf_dir)
    env["SMF_WINEPREFIX"] = str(get_compat_prefix_dir())

    if wine_info is None:
        wine_info = detect_wine_runtime()

    if wine_info.wine_bin:
        env["SMF_WINE_BIN"] = wine_info.wine_bin
    if wine_info.proton_script:
        env["SMF_PROTON_SCRIPT"] = wine_info.proton_script
    if wine_info.steam_root:
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = wine_info.steam_root

    node_bin = shutil.which("node")
    if node_bin:
        env["SMF_NODE_BIN"] = node_bin

    return env


def ensure_proton_prefix(wine_info: WineRuntimeInfo) -> Path:
    """Initialize the lightweight Proton/Wine prefix for Third-Party Windows CLI tools."""
    compat_dir = get_compat_prefix_dir()
    compat_dir.mkdir(parents=True, exist_ok=True)
    pfx_dir = compat_dir / "pfx" if wine_info.proton_script else compat_dir
    system_reg = pfx_dir / "system.reg"
    if system_reg.is_file():
        return compat_dir

    env = os.environ.copy()
    env["WINEDEBUG"] = "-all"

    if wine_info.proton_script:
        pfx_dir.mkdir(parents=True, exist_ok=True)
        env["STEAM_COMPAT_DATA_PATH"] = str(compat_dir)
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = wine_info.steam_root or str(
            Path.home() / ".steam" / "steam"
        )
        subprocess.run(
            [wine_info.proton_script, "run", "cmd.exe", "/c", "exit"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    elif wine_info.wine_bin:
        env["WINEPREFIX"] = str(pfx_dir)
        subprocess.run(
            [wine_info.wine_bin, "cmd.exe", "/c", "exit"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )

    return compat_dir


def launch_mod_manager(
    install: Hitman3Install,
    mod_files: list[str] | None = None,
    open_mods: bool = True,
    wait: bool = False,
) -> subprocess.Popen[bytes]:
    """Provision SMF if needed and launch the native Linux Mod Manager GUI."""
    wine_info = detect_wine_runtime()
    smf_dir = provision_smf_workspace(install, wine_info=wine_info)
    smf_runtime = find_smf_runtime_dir()
    binary = find_mod_manager_binary(smf_runtime)
    env = build_smf_env(smf_dir, wine_info=wine_info)

    args = [str(binary), "--no-sandbox", "--disable-gpu-sandbox"]
    if open_mods:
        args.append("--open-mods")
    for mod_file in mod_files or []:
        p = Path(mod_file).expanduser().resolve()
        if p.is_file():
            args.append(f"--install-mod={p}")

    log_dir = get_compat_prefix_dir().parent
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = (log_dir / "modmanager.log").open("ab")

    try:
        proc = subprocess.Popen(
            args,
            cwd=str(smf_dir / "Mod Manager"),
            env=env,
            stdout=log_file if not wait else None,
            stderr=subprocess.STDOUT if not wait else None,
            start_new_session=not wait,
        )
    finally:
        log_file.close()

    if wait:
        proc.wait()
    return proc


def run_deploy_cli(install: Hitman3Install) -> int:
    """Run SMF Deploy directly in the terminal for the detected installation."""
    wine_info = detect_wine_runtime()
    smf_dir = provision_smf_workspace(install, wine_info=wine_info)
    smf_runtime = find_smf_runtime_dir()
    env = build_smf_env(smf_dir, wine_info=wine_info)

    node_bin = shutil.which("node")
    if node_bin:
        cmd = [node_bin, str(smf_dir / "compiled" / "main.js"), "--doNotPause", "--colors"]
    else:
        binary = find_mod_manager_binary(smf_runtime)
        env["ELECTRON_RUN_AS_NODE"] = "1"
        cmd = [str(binary), str(smf_dir / "compiled" / "main.js"), "--doNotPause", "--colors"]

    completed = subprocess.run(cmd, cwd=str(smf_dir), env=env)
    return completed.returncode
