#!/usr/bin/env python3
"""One-shot Paper VM bootstrap — runs from C:\\StrategyTrader\\Setup only."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

OPS = Path(__file__).resolve().parent
sys.path.insert(0, str(OPS))
from vm_paths import DEPLOY_ZIP, INBOUND, KEYS_ZIP, PAPER, REPO, SETUP  # noqa: E402

AWS_PATH_LINE = r'set "PATH=C:\Program Files\Amazon\AWSCLIV2;%PATH%"'
AWS_CANDIDATES = [
    Path(r"C:\Program Files\Amazon\AWSCLIV2\aws.exe"),
    Path(r"C:\Program Files (x86)\Amazon\AWSCLIV2\aws.exe"),
]
VM_ENV = REPO / "vm_env.cmd"


def log(msg: str) -> None:
    print(msg, flush=True)


def fail(msg: str) -> None:
    log(f"\nFAIL: {msg}")
    sys.exit(1)


def find_aws() -> Path | None:
    for path in AWS_CANDIDATES:
        if path.is_file():
            return path
    for root in (Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)")):
        if root.is_dir():
            for hit in root.rglob("aws.exe"):
                if "Amazon" in str(hit):
                    return hit
    return None


def ensure_aws_cli() -> Path:
    exe = find_aws()
    if exe:
        os.environ["PATH"] = f"{exe.parent};{os.environ.get('PATH', '')}"
        return exe
    log("Installing AWS CLI...")
    subprocess.run(
        [
            "winget", "install", "-e", "--id", "Amazon.AWSCLI", "--force",
            "--accept-package-agreements", "--accept-source-agreements",
        ],
        check=False,
    )
    exe = find_aws()
    if not exe:
        fail("AWS CLI missing. Sign out of RDP, sign in, run again.")
    os.environ["PATH"] = f"{exe.parent};{os.environ.get('PATH', '')}"
    return exe


def patch_vm_env() -> None:
    if not VM_ENV.is_file():
        fail(f"Missing {VM_ENV} — drop VM_KEY_BUNDLE.zip in inbound and re-run.")
    text = VM_ENV.read_text(encoding="utf-8")
    if "Amazon\\AWSCLIV2" in text:
        return
    lines = text.splitlines()
    out: list[str] = []
    inserted = False
    for line in lines:
        out.append(line)
        if not inserted and line.strip().lower().startswith("@echo"):
            out.append(AWS_PATH_LINE)
            inserted = True
    if not inserted:
        out.insert(0, AWS_PATH_LINE)
    VM_ENV.write_text("\r\n".join(out) + "\r\n", encoding="utf-8")
    log(f"[OK] Patched {VM_ENV}")


def load_vm_env() -> None:
    for line in VM_ENV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.lower().startswith("set ") and "=" in line:
            key, _, val = line[4:].partition("=")
            os.environ[key.strip().strip('"')] = val.strip().strip('"')
    os.environ.setdefault("TRADING_SETTINGS_DIR", str(PAPER))
    os.environ.setdefault("TRADING_ROOT", str(PAPER.parent))


def extract_zip(zip_path: Path, dest: Path) -> None:
    log(f"Extracting {zip_path.name} -> {dest}")
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(dest)


def seed_keys_if_needed() -> None:
    if (PAPER / "settings.enc").is_file():
        log("[OK] Secrets already in Trading\\paper")
        return
    if not KEYS_ZIP.is_file():
        fail(f"Missing secrets. Copy VM_KEY_BUNDLE.zip to {KEYS_ZIP}")
    with tempfile.TemporaryDirectory(dir=INBOUND) as tmp:
        bundle = Path(tmp)
        extract_zip(KEYS_ZIP, bundle)
        rc = subprocess.call([sys.executable, str(OPS / "seed_vm_keys.py"), str(bundle)])
        if rc != 0:
            fail("Key seed failed")


def deploy_code_if_needed() -> None:
    if (REPO / "config_loader.py").is_file():
        log("[OK] Trader code present")
        return
    if not DEPLOY_ZIP.is_file():
        fail(f"Missing trader code. Copy StrategyTrader-vm-deploy.zip to {DEPLOY_ZIP}")
    extract_zip(DEPLOY_ZIP, REPO)
    if not (REPO / "config_loader.py").is_file():
        fail("Deploy zip did not contain config_loader.py")


def run_cmd(args: list[str]) -> int:
    log(f"\n> {' '.join(args)}")
    return subprocess.call(args, cwd=str(REPO))


def install_schedule() -> None:
    ps1 = OPS / "install_trader_schedule.ps1"
    if not ps1.is_file():
        log("[WARN] install_trader_schedule.ps1 missing")
        return
    subprocess.call(
        [
            "powershell", "-ExecutionPolicy", "Bypass", "-File",
            str(ps1), "-ProjectRoot", str(REPO),
        ],
    )


def main() -> int:
    log("\n=== VM FINISH SETUP ===")
    log(f"Trading: {REPO}")
    log(f"Ops:     {SETUP}")
    log(f"Inbound: {INBOUND}\n")

    for d in (INBOUND, SETUP, PAPER, REPO):
        d.mkdir(parents=True, exist_ok=True)

    seed_keys_if_needed()
    deploy_code_if_needed()
    ensure_aws_cli()
    patch_vm_env()
    load_vm_env()

    req = REPO / "requirements.txt"
    if req.is_file():
        run_cmd([sys.executable, "-m", "pip", "install", "-r", str(req), "-q"])

    exe = find_aws()
    if exe and subprocess.call([str(exe), "sts", "get-caller-identity"], cwd=str(REPO)) != 0:
        fail("AWS identity check failed")

    if run_cmd([sys.executable, str(OPS / "vm_verify_keys.py")]) != 0:
        fail("Key verify failed")

    if (REPO / "session_review.py").is_file():
        if run_cmd([sys.executable, "session_review.py"]) != 0:
            fail("session_review failed")

    if "--schedule" in sys.argv:
        install_schedule()

    log("\n=== PAPER VM READY ===")
    log("Stop paper on Local PC, then: Start_trader.cmd paper")
    if "--schedule" not in sys.argv:
        log("Optional: VM_FINISH_SETUP.bat --schedule")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
