#!/usr/bin/env python3
"""Paper VM one-shot install — run from extracted zip (Desktop OK)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"C:\StrategyTrader")
REPO = ROOT / "Strategy_Trader"
PAPER = ROOT / "Trading" / "paper"
PAYLOAD = Path(__file__).resolve().parent / "payload"
AWS_PATH = r'set "PATH=C:\Program Files\Amazon\AWSCLIV2;%PATH%"'


def log(msg: str) -> None:
    print(msg, flush=True)


def fail(msg: str) -> None:
    log(f"\nFAIL: {msg}")
    log("See HANDOFF.txt in this folder.")
    sys.exit(1)


def find_aws() -> Path | None:
    candidates = [
        Path(r"C:\Program Files\Amazon\AWSCLIV2\aws.exe"),
        Path(r"C:\Program Files (x86)\Amazon\AWSCLIV2\aws.exe"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    for root in (Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)")):
        if not root.is_dir():
            continue
        for hit in root.glob("**/aws.exe"):
            if "AWSCLIV2" in str(hit) or "Amazon" in str(hit):
                return hit
    found = shutil.which("aws")
    return Path(found) if found else None


def install_aws_cli_msi() -> Path | None:
    """Silent AWS CLI v2 install when winget is missing (common on EC2 Windows)."""
    import urllib.request

    msi = Path(os.environ.get("TEMP", r"C:\Windows\Temp")) / "AWSCLIV2.msi"
    url = "https://awscli.amazonaws.com/AWSCLIV2.msi"
    log("Downloading AWS CLI v2...")
    try:
        urllib.request.urlretrieve(url, msi)
    except OSError as exc:
        log(f"AWS CLI download failed: {exc}")
        return None
    log("Installing AWS CLI v2 (silent, ~1 min)...")
    rc = subprocess.call(["msiexec.exe", "/i", str(msi), "/qn", "/norestart"])
    if rc not in (0, 3010):
        log(f"msiexec exit code: {rc}")
    return find_aws()


def ensure_aws() -> None:
    exe = find_aws()
    if exe:
        os.environ["PATH"] = f"{exe.parent};{os.environ.get('PATH', '')}"
        log(f"[OK] AWS CLI: {exe}")
        return

    winget = shutil.which("winget")
    if winget:
        log("Installing AWS CLI (winget)...")
        subprocess.run(
            [
                winget, "install", "-e", "--id", "Amazon.AWSCLI", "--force",
                "--accept-package-agreements", "--accept-source-agreements",
            ],
            check=False,
        )
        exe = find_aws()
        if exe:
            os.environ["PATH"] = f"{exe.parent};{os.environ.get('PATH', '')}"
            log(f"[OK] AWS CLI: {exe}")
            return

    exe = install_aws_cli_msi()
    if exe:
        os.environ["PATH"] = f"{exe.parent};{os.environ.get('PATH', '')}"
        log(f"[OK] AWS CLI: {exe}")
        return

    fail(
        "AWS CLI install failed. Check internet on VM, then run INSTALL.bat again."
    )


def ensure_python() -> None:
    if sys.executable:
        return
    fail("Python not found. Install Python 3.11 on VM first.")


def copy_tree(src: Path, dst: Path) -> None:
    if not src.is_dir():
        fail(f"Missing payload: {src}")
    if dst.exists() and not dst.is_dir():
        fail(f"Blocked: {dst} exists but is not a folder — rename or remove it first")
    dst.mkdir(parents=True, exist_ok=True)
    for root, _dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        target_dir = dst / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in files:
            shutil.copy2(Path(root) / name, target_dir / name)
    log(f"[OK] {dst}")


def ensure_runtime_files() -> None:
    """Fail install if manifest modules did not land in Strategy_Trader."""
    manifest = Path(__file__).resolve().parent / "RUNTIME_MANIFEST.txt"
    if not manifest.is_file():
        return
    missing = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        rel = line.strip().replace("/", "\\")
        if not rel or rel.startswith("#"):
            continue
        if not (REPO / rel).is_file():
            missing.append(rel)
    if missing:
        fail(f"Runtime incomplete (missing in {REPO}): {', '.join(missing[:8])}")


def _load_cmd_sets(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.lower().startswith("set ") and "=" in line:
            k, _, v = line[4:].partition("=")
            os.environ[k.strip().strip('"')] = v.strip().strip('"')


def load_env() -> None:
    vm_env = REPO / "vm_env.cmd"
    if not vm_env.is_file():
        fail(f"Missing {vm_env}")
    _load_cmd_sets(vm_env)
    _load_cmd_sets(PAPER / "aws_credentials.cmd")
    os.environ.setdefault("TRADING_SETTINGS_DIR", str(PAPER))
    os.environ.setdefault("TRADING_ROOT", str(PAPER.parent))
    os.environ["AWS_PAGER"] = ""
    os.environ["PAGER"] = ""


def main() -> int:
    log("\n=== STRATEGY TRADER VM INSTALL ===\n")
    if not PAYLOAD.is_dir():
        fail("payload folder missing — bad zip extract")

    ensure_python()
    REPO.mkdir(parents=True, exist_ok=True)
    PAPER.mkdir(parents=True, exist_ok=True)

    log("Copying files to C:\\StrategyTrader\\ ...")
    copy_tree(PAYLOAD / "Strategy_Trader", REPO)
    copy_tree(PAYLOAD / "Trading" / "paper", PAPER)
    ensure_runtime_files()

    vm_env = PAYLOAD / "vm_env.cmd"
    if vm_env.is_file():
        shutil.copy2(vm_env, REPO / "vm_env.cmd")
        log(f"[OK] {REPO / 'vm_env.cmd'}")

    ensure_aws()
    text = (REPO / "vm_env.cmd").read_text(encoding="utf-8")
    if "Amazon\\AWSCLIV2" not in text:
        lines = text.splitlines()
        out = []
        ins = False
        for line in lines:
            out.append(line)
            if not ins and line.strip().lower().startswith("@echo"):
                out.append(AWS_PATH)
                ins = True
        if not ins:
            out.insert(0, AWS_PATH)
        (REPO / "vm_env.cmd").write_text("\r\n".join(out) + "\r\n", encoding="utf-8")

    load_env()
    req = REPO / "requirements.txt"
    if req.is_file():
        log("Installing Python packages...")
        if subprocess.call([sys.executable, "-m", "pip", "install", "-r", str(req), "-q"]) != 0:
            fail("pip install failed — check internet")

    exe = find_aws()
    if exe and subprocess.call(
        [str(exe), "sts", "get-caller-identity"],
        cwd=str(REPO),
        env=os.environ,
    ) != 0:
        fail("AWS keys failed — rebuild zip on Local PC (BUILD_VM_COMPLETE.cmd)")

    verify = Path(__file__).resolve().parent / "vm_verify_keys.py"
    if verify.is_file():
        sys.path.insert(0, str(verify.parent))
        if subprocess.call([sys.executable, str(verify)], cwd=str(REPO), env=os.environ) != 0:
            fail("Key verify failed")

    log("\n[OK] VM keys + AWS verified (session_review skipped — dashboard on S3 only)")

    if "--schedule" in sys.argv:
        ps1 = Path(__file__).parent / "install_trader_schedule.ps1"
        if ps1.is_file():
            subprocess.call(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(ps1), "-ProjectRoot", str(REPO)],
            )

    log("\n=== VM INSTALL OK ===")
    log("Stop paper on Local PC before Start_trader.cmd paper here.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
