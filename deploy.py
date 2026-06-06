"""
deploy.py — Strategy Trader S3 + CloudFront deployment helper.

Three-phase deploy with version enforcement:

    PHASE 1: PRE-DEPLOYMENT
        - Syntax-check inline JavaScript in .html files (node --check)
        - Read local version (HTML banner, must be complete)
        - Fetch remote version via CloudFront
        - Compare versions; refuse unversioned local; refuse downgrade (unless --force)
        - Report MD5/ETag drift, headers, x-cache state

    PHASE 2: DEPLOY
        - Upload to S3 with correct content-type and cache-control
        - Create CloudFront invalidation for the changed paths

    PHASE 3: POST-DEPLOYMENT VERIFICATION
        - Poll invalidation status until Completed (2s interval, 60s timeout)
        - HTTP GET the live URL through CloudFront
        - Confirm served MD5 matches what we just uploaded
        - Confirm served version stamp matches local version

Subcommands:
    status      Run PHASE 1 only (no upload, no changes).
    dashboard   Full flow for dashboard only.
    index       Full flow for index only.
    data        Full flow for data.json (unversioned, MD5-only).
    both        Full flow for dashboard + index (single combined invalidation).
    all         Full flow for dashboard + index + data (single combined invalidation).

Flags:
    --force     Allow downgrade / same-version / unversioned-remote deploys.
    --dry-run   Print what would happen, change nothing.

Exit codes:
    0  success
    1  verification failed
    2  AWS CLI error
    3  local file missing, unversioned banner, or JS syntax error
    4  refused (downgrade / same version without --force)
"""

from __future__ import annotations

__version__ = "1.2.1"
__updated__ = "2026-05-21"
# v1.2.1: Dashboard PRE — HTML contract checks + dashboard_account_tests.py
#         (May21 fills, activity log SELL_SHORT, P/L not cash-flow) before upload.
# v1.2.0: PRE gate for .html — extract inline <script> blocks and run
#         `node --check` before any upload. Aborts deploy on syntax errors.
# v1.1.0: Two-step deploy routing by file extension.
#         Step 1: read file extension.
#         Step 2: .html  → versioned flow (banner enforcement + semver)
#                 other  → unversioned flow (MD5-only)
#         No flag in Asset dict needed — extension is the source of truth.
#         New asset `data` registered for data.json (.json → unversioned).
#         New subcommands: `data` and `all`.
# v1.0.1: Read the Strategy Trader banner (File:/Version:/Date:) directly.
#         No HTML <meta> tag required. Same enforcement, native format.

import argparse
import hashlib
import os
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BUCKET = "sweetstrategytrader.com"
DISTRIBUTION_ID = "E3MSB6WGBDJAAD"
SITE_BASE_URL = "https://sweetstrategytrader.com"

PROJECT_ROOT = Path(r"C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader")

# Invalidation polling (your measured experience: 10-20s typical)
INVALIDATION_POLL_INTERVAL_S = 2
INVALIDATION_TIMEOUT_S = 60

# Post-verify HTTP retries (edge propagation isn't always instant)
VERIFY_RETRIES = 3
VERIFY_BACKOFF_S = 3


@dataclass(frozen=True)
class Asset:
    name: str
    local_path: Path
    s3_key: str
    cf_path: str           # for CloudFront invalidation
    live_url: str          # for POST verification
    content_type: str = "text/html"
    cache_control: str = "max-age=60"
    # Versioned vs unversioned is auto-detected by parse_banner() on the
    # local file content. Files with a complete File:/Version:/Date: banner
    # (HTML, Python modules) go through banner-enforced flow. Files without
    # (data.json, CSVs, anything runtime-generated) use MD5-only flow.


ASSETS: dict[str, Asset] = {
    "dashboard": Asset(
        name="dashboard",
        local_path=PROJECT_ROOT / "Dashboard" / "strategy_trader_dashboard.html",
        s3_key="dashboard.html",
        cf_path="/dashboard.html",
        live_url=f"{SITE_BASE_URL}/dashboard.html",
    ),
    "paper-framework-audit": Asset(
        name="paper-framework-audit",
        local_path=PROJECT_ROOT / "Dashboard" / "paper_framework_audit.json",
        s3_key="paper-framework-audit.json",
        cf_path="/paper-framework-audit.json",
        live_url=f"{SITE_BASE_URL}/paper-framework-audit.json",
        content_type="application/json",
        cache_control="no-cache",
    ),
    "live-dashboard": Asset(
        name="live-dashboard",
        local_path=PROJECT_ROOT / "Dashboard" / "live-dashboard.html",
        s3_key="live-dashboard.html",
        cf_path="/live-dashboard.html",
        live_url=f"{SITE_BASE_URL}/live-dashboard.html",
    ),
    "live-data": Asset(
        name="live-data",
        local_path=PROJECT_ROOT / "Dashboard" / "live-data.json",
        s3_key="live-data.json",
        cf_path="/live-data.json",
        live_url=f"{SITE_BASE_URL}/live-data.json",
        content_type="application/json",
        cache_control="no-cache",
    ),
    "schwab-live-dashboard": Asset(
        name="schwab-live-dashboard",
        local_path=PROJECT_ROOT / "Dashboard" / "schwab-live-dashboard.html",
        s3_key="schwab-live-dashboard.html",
        cf_path="/schwab-live-dashboard.html",
        live_url=f"{SITE_BASE_URL}/schwab-live-dashboard.html",
    ),
    "schwab-live-data": Asset(
        name="schwab-live-data",
        local_path=PROJECT_ROOT / "Dashboard" / "schwab-live-data.json",
        s3_key="schwab-live-data.json",
        cf_path="/schwab-live-data.json",
        live_url=f"{SITE_BASE_URL}/schwab-live-data.json",
        content_type="application/json",
        cache_control="no-cache",
    ),
    "index": Asset(
        name="index",
        local_path=PROJECT_ROOT / "Web" / "index.html",
        s3_key="index.html",
        cf_path="/index.html",
        live_url=f"{SITE_BASE_URL}/index.html",
    ),
    "data": Asset(
        name="data",
        # data.json is normally written to S3 by Alpaca_Trader.py every 30s
        # via boto3. This entry exists for MANUAL resets — e.g. zero-state
        # baseline before paper week 2, or wiping stale data after the
        # trader stops. The trader overwrites within 30s of next startup;
        # this entry isn't called in normal operation.
        # Banner auto-detection: data.json has no banner, so deploy.py
        # automatically routes it through MD5-only flow.
        local_path=PROJECT_ROOT / "Dashboard" / "data.json",
        s3_key="data.json",
        cf_path="/data.json",
        live_url=f"{SITE_BASE_URL}/data.json",
        content_type="application/json",
        cache_control="no-cache",
    ),
    "startup-audio": Asset(
        name="startup-audio",
        local_path=PROJECT_ROOT / "Dashboard" / "audio" / "pixabayaggressive.mp3",
        s3_key="audio/pixabayaggressive.mp3",
        cf_path="/audio/pixabayaggressive.mp3",
        live_url=f"{SITE_BASE_URL}/audio/pixabayaggressive.mp3",
        content_type="audio/mpeg",
        cache_control="max-age=86400",
    ),
    "crash-audio": Asset(
        name="crash-audio",
        local_path=PROJECT_ROOT / "Dashboard" / "audio" / "submarinecrash.mp3",
        s3_key="audio/submarinecrash.mp3",
        cf_path="/audio/submarinecrash.mp3",
        live_url=f"{SITE_BASE_URL}/audio/submarinecrash.mp3",
        content_type="audio/mpeg",
        cache_control="max-age=86400",
    ),
}


# ---------------------------------------------------------------------------
# Redacting logger (project convention)
# ---------------------------------------------------------------------------

class RedactingFilter(logging.Filter):
    PATTERNS = [
        (re.compile(r"\b\d{12}\b"), "<ACCOUNT_ID>"),
        (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "<ACCESS_KEY>"),
        (re.compile(r"\barn:aws:[^\s\"']+"), "<ARN>"),
    ]

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for pat, repl in self.PATTERNS:
            msg = pat.sub(repl, msg)
        record.msg = msg
        record.args = ()
        return True


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("deploy")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s  %(levelname)-5s  %(message)s", datefmt="%H:%M:%S"))
    handler.addFilter(RedactingFilter())
    logger.addHandler(handler)
    return logger


log = setup_logger()


# ---------------------------------------------------------------------------
# Banner parsing — Strategy Trader project convention.
#
# Canonical banner (top of every project file, inside HTML comment for .html):
#     File:    dashboard.html
#     Version: 1.6.1
#     Date:    2026-05-13
#     Author:  Ken + Claude AI
#
# Some files wrap these lines in === separators with Description / Changelog
# sections below; others are minimal. We don't care about the separators —
# we match the labeled lines directly.
# ---------------------------------------------------------------------------

FILE_RE    = re.compile(r"^\s*File:\s*(.+?)\s*$",                  re.MULTILINE)
VERSION_RE = re.compile(r"^\s*Version:\s*([0-9]+\.[0-9]+\.[0-9]+)\s*$", re.MULTILINE)
DATE_RE    = re.compile(r"^\s*Date:\s*(\d{4}-\d{2}-\d{2})\s*$",    re.MULTILINE)


@dataclass(frozen=True)
class Banner:
    file: str | None
    version: str | None
    date: str | None

    @property
    def complete(self) -> bool:
        return bool(self.file and self.version and self.date)


def parse_banner(text: str) -> Banner:
    """Extract File/Version/Date from the Strategy Trader banner block."""
    f = FILE_RE.search(text)
    v = VERSION_RE.search(text)
    d = DATE_RE.search(text)
    return Banner(
        file=f.group(1) if f else None,
        version=v.group(1) if v else None,
        date=d.group(1) if d else None,
    )


def semver_tuple(v: str) -> tuple[int, int, int]:
    a, b, c = v.split(".")
    return int(a), int(b), int(c)


def compare_semver(local: str, remote: str) -> int:
    """Returns -1 if local<remote, 0 if equal, 1 if local>remote."""
    lt, rt = semver_tuple(local), semver_tuple(remote)
    return (lt > rt) - (lt < rt)


# ---------------------------------------------------------------------------
# AWS CLI helpers
# ---------------------------------------------------------------------------

def require_aws_cli() -> None:
    if shutil.which("aws") is None:
        log.error("AWS CLI not found on PATH.")
        sys.exit(2)


def run_aws(cmd: list[str], capture: bool = True) -> subprocess.CompletedProcess:
    log.debug("$ %s", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=capture, text=True)
    if result.returncode != 0:
        log.error("AWS command failed (exit %d): %s", result.returncode, " ".join(cmd))
        if result.stderr:
            log.error("stderr: %s", result.stderr.strip())
        sys.exit(2)
    return result


def s3_head(s3_key: str) -> dict | None:
    result = subprocess.run(
        ["aws", "s3api", "head-object", "--bucket", BUCKET, "--key", s3_key],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def s3_upload(asset: Asset, dry_run: bool) -> None:
    if dry_run:
        log.info("[DRY-RUN] would upload %s -> s3://%s/%s",
                 asset.local_path, BUCKET, asset.s3_key)
        return
    run_aws([
        "aws", "s3", "cp",
        str(asset.local_path),
        f"s3://{BUCKET}/{asset.s3_key}",
        "--content-type", asset.content_type,
        "--cache-control", asset.cache_control,
    ], capture=False)
    log.info("Uploaded %s -> s3://%s/%s", asset.local_path.name, BUCKET, asset.s3_key)


def cloudfront_invalidate(paths: list[str], dry_run: bool) -> str | None:
    if dry_run:
        log.info("[DRY-RUN] would invalidate %s", ",".join(paths))
        return None
    result = run_aws([
        "aws", "cloudfront", "create-invalidation",
        "--distribution-id", DISTRIBUTION_ID,
        "--paths", *paths,
    ])
    data = json.loads(result.stdout)
    inv_id = data["Invalidation"]["Id"]
    log.info("Invalidation created: %s  paths=%s", inv_id, ",".join(paths))
    return inv_id


def cloudfront_wait(inv_id: str) -> bool:
    deadline = time.time() + INVALIDATION_TIMEOUT_S
    while time.time() < deadline:
        result = run_aws([
            "aws", "cloudfront", "get-invalidation",
            "--distribution-id", DISTRIBUTION_ID,
            "--id", inv_id,
        ])
        status = json.loads(result.stdout)["Invalidation"]["Status"]
        elapsed = INVALIDATION_TIMEOUT_S - int(deadline - time.time())
        log.info("Invalidation %s status=%s (t=%ds)", inv_id, status, elapsed)
        if status == "Completed":
            return True
        time.sleep(INVALIDATION_POLL_INTERVAL_S)
    log.error("Invalidation %s did not complete within %ds", inv_id, INVALIDATION_TIMEOUT_S)
    return False


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def http_get(url: str) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read()
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, body
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b""
    except urllib.error.URLError as e:
        log.error("HTTP error fetching %s: %s", url, e)
        return 0, {}, b""


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# Inline <script> without src= — dashboard logic lives here.
_INLINE_SCRIPT_RE = re.compile(
    r"<script\b(?![^>]*\bsrc\s*=)([^>]*)>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
_SKIP_SCRIPT_TYPES = frozenset({
    "application/json",
    "application/ld+json",
    "text/template",
})


def resolve_node_executable() -> str | None:
    """node on PATH, else common installs (incl. Cursor bundled node.exe)."""
    found = shutil.which("node")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    for candidate in (
        Path(r"C:\Program Files\nodejs\node.exe"),
        Path(local) / "Programs" / "cursor" / "resources" / "app" / "resources" / "helpers" / "node.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def check_html_javascript_syntax(html_path: Path, html_text: str | None = None) -> None:
    """
    Run `node --check` on every inline <script> block in an HTML file.
    Aborts the deploy (exit 3) on the first syntax error.
    """
    node_exe = resolve_node_executable()
    if node_exe is None:
        log.error("Node.js not on PATH — cannot syntax-check %s", html_path.name)
        log.error("Install Node.js or fix PATH before deploying HTML assets.")
        sys.exit(2)

    text = html_text if html_text is not None else html_path.read_text(encoding="utf-8")
    blocks = _INLINE_SCRIPT_RE.findall(text)
    if not blocks:
        log.warning("No inline <script> in %s — JS syntax check skipped", html_path.name)
        return

    checked = 0
    for index, (attrs, js) in enumerate(blocks, start=1):
        js = js.strip()
        if not js:
            continue
        type_match = re.search(r'\btype\s*=\s*["\']([^"\']+)["\']', attrs, re.I)
        if type_match and type_match.group(1).strip().lower() in _SKIP_SCRIPT_TYPES:
            continue

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".js",
                delete=False,
                encoding="utf-8",
            ) as tmp:
                tmp.write(js)
                tmp_path = Path(tmp.name)

            result = subprocess.run(
                [node_exe, "--check", str(tmp_path)],
                capture_output=True,
                text=True,
            )
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

        if result.returncode != 0:
            log.error("JavaScript SYNTAX ERROR in %s (inline script #%d)", html_path.name, index)
            detail = (result.stderr or result.stdout or "node --check failed").strip()
            for line in detail.splitlines():
                log.error("  %s", line)
            sys.exit(3)

        checked += 1

    log.info("JS syntax: OK (%d block(s) passed node --check)", checked)


_DASHBOARD_REQUIRED_SNIPPETS = (
    "paperRealizedPlFromActivity",
    "'SELL_SHORT'",
    "Realized:",
    "gate-head live",
    "gate-live-empty",
)
_DASHBOARD_FORBIDDEN_SNIPPETS = (
    "paperSessionRealizedFromActivity",
)


def check_dashboard_html_contract(html_text: str, html_path: Path) -> None:
    """Static gates for dashboard account math + activity log (before Playwright)."""
    missing = [s for s in _DASHBOARD_REQUIRED_SNIPPETS if s not in html_text]
    if missing:
        log.error("Dashboard contract missing in %s: %s", html_path.name, ", ".join(missing))
        sys.exit(3)
    forbidden = [s for s in _DASHBOARD_FORBIDDEN_SNIPPETS if s in html_text]
    if forbidden:
        log.error("Dashboard contract violation in %s (legacy cash-flow): %s",
                  html_path.name, ", ".join(forbidden))
        sys.exit(3)
    if "tradeEvents" not in html_text or "SELL_SHORT" not in html_text:
        log.error("Dashboard activity log must include SELL_SHORT in tradeEvents.")
        sys.exit(3)
    log.info("Dashboard HTML contract: OK (P/L snapshot + SELL_SHORT in activity filter)")


def run_dashboard_account_tests() -> None:
    """Run filled-order regression tests; abort deploy on failure."""
    test_script = PROJECT_ROOT / "dashboard_account_tests.py"
    if not test_script.is_file():
        log.error("Missing %s — cannot deploy dashboard.", test_script)
        sys.exit(3)
    log.info("Running dashboard_account_tests.py (May21 orders + Playwright)...")
    result = subprocess.run(
        [sys.executable, str(test_script)],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
    )
    if result.stdout:
        for line in result.stdout.strip().splitlines():
            log.info("  %s", line)
    if result.returncode != 0:
        log.error("dashboard_account_tests.py FAILED — deploy aborted.")
        if result.stderr:
            for line in result.stderr.strip().splitlines():
                log.error("  %s", line)
        sys.exit(3)
    log.info("dashboard_account_tests.py: all scenarios passed")


# ---------------------------------------------------------------------------
# PHASE 1: PRE-DEPLOYMENT
# ---------------------------------------------------------------------------

@dataclass
class PreResult:
    asset: Asset
    local_md5: str
    local_version: str
    remote_md5: str | None
    live_md5: str | None
    live_version: str | None
    live_status: int
    needs_upload: bool


# ---------------------------------------------------------------------------
# Routing: file extension decides versioned vs unversioned flow.
# ---------------------------------------------------------------------------
#   .html  →  VERSIONED   (banner enforcement, semver, downgrade refusal)
#   .json  →  UNVERSIONED (MD5-only)
#   .csv   →  UNVERSIONED (MD5-only)
#   .txt   →  UNVERSIONED (MD5-only)
# Anything else falls back to UNVERSIONED so binary assets (images, PDFs)
# work out-of-the-box without further config.

VERSIONED_EXTENSIONS = {".html", ".htm"}


def is_versioned(asset: Asset) -> bool:
    """Return True if asset uses banner-enforced flow, False for MD5-only."""
    return asset.local_path.suffix.lower() in VERSIONED_EXTENSIONS


def phase_pre(asset: Asset, force: bool) -> PreResult:
    log.info("--- PRE: %s ---", asset.name)

    if not asset.local_path.exists():
        log.error("Local file missing: %s", asset.local_path)
        sys.exit(3)

    # ===================================================================
    # STEP 1 — File-extension routing.
    # .html  → versioned flow (banner enforcement + semver)
    # other  → unversioned flow (MD5-only)
    # ===================================================================
    if is_versioned(asset):
        return _phase_pre_versioned(asset, force)
    return _phase_pre_unversioned(asset)


def _phase_pre_versioned(asset: Asset, force: bool) -> PreResult:
    """
    Banner-enforced deploy flow for .html files.
    Enforces semver upgrade-only policy unless --force.
    Refuses deploy if banner is missing or incomplete.
    """
    local_text = asset.local_path.read_text(encoding="utf-8")
    check_html_javascript_syntax(asset.local_path, local_text)
    if asset.name == "dashboard":
        check_dashboard_html_contract(local_text, asset.local_path)
        run_dashboard_account_tests()
    banner     = parse_banner(local_text)

    if not banner.complete:
        log.error("Local %s is missing the standard Strategy Trader banner.", asset.name)
        log.error("  File:    %s", "OK" if banner.file else "MISSING")
        log.error("  Version: %s", "OK" if banner.version else "MISSING")
        log.error("  Date:    %s", "OK" if banner.date else "MISSING")
        log.error("Expected banner template at top of file:")
        log.error("  <!--")
        log.error("  File:    %s", asset.local_path.name)
        log.error("  Version: X.Y.Z")
        log.error("  Date:    YYYY-MM-DD")
        log.error("  Author:  Ken + Claude AI")
        log.error("  -->")
        sys.exit(3)

    local_version = banner.version
    local_md5     = md5_file(asset.local_path)
    log.info("Local:   File=%s  Version=%s  Date=%s",
             banner.file, banner.version, banner.date)
    log.info("         md5=%s  path=%s", local_md5[:12], asset.local_path)

    head       = s3_head(asset.s3_key)
    remote_md5 = None
    if head:
        etag       = head.get("ETag", "").strip('"')
        remote_md5 = etag if "-" not in etag else None
        log.info("S3:      etag=%s  last_modified=%s  size=%s",
                 etag, head.get("LastModified"), head.get("ContentLength"))
    else:
        log.info("S3:      object does not exist yet (first deploy)")

    status, headers, body = http_get(asset.live_url)
    live_md5     = None
    live_version = None
    if status == 200:
        live_md5 = md5_bytes(body)
        try:
            live_banner  = parse_banner(body.decode("utf-8", errors="replace"))
            live_version = live_banner.version
        except Exception:
            live_version = None
        log.info("Live:    status=200  md5=%s  Version=%s  x-cache=%s  age=%s",
                 live_md5[:12], live_version or "<none>",
                 headers.get("x-cache", "?"), headers.get("age", "?"))
    else:
        log.info("Live:    status=%s (not currently serving)", status)

    if live_version is None and status == 200 and not force:
        log.warning("Live %s has no banner version. Use --force for first versioned deploy.",
                    asset.name)
        sys.exit(4)

    if live_version is not None:
        cmp = compare_semver(local_version, live_version)
        if cmp < 0 and not force:
            log.error("REFUSING DEPLOY: local v%s is OLDER than live v%s. Use --force to downgrade.",
                      local_version, live_version)
            sys.exit(4)
        if cmp == 0:
            if local_md5 == live_md5:
                log.info("Already deployed (v%s, md5 match). Nothing to do.", local_version)
                return PreResult(asset, local_md5, local_version, remote_md5,
                                 live_md5, live_version, status, needs_upload=False)
            else:
                log.warning("Same version (v%s) but content differs. Bump Version: in banner before deploying.",
                            local_version)
                if not force:
                    sys.exit(4)
        if cmp > 0:
            log.info("Upgrade: v%s -> v%s", live_version, local_version)
    else:
        log.info("First versioned deploy: v%s", local_version)

    return PreResult(asset, local_md5, local_version, remote_md5,
                     live_md5, live_version, status, needs_upload=True)


def _phase_pre_unversioned(asset: Asset) -> PreResult:
    """
    MD5-only deploy flow for non-HTML files (data.json, CSVs, binary assets).
    Uploads when local MD5 differs from live MD5. No version enforcement,
    no downgrade refusal — caller is responsible for what they push.
    """
    local_md5 = md5_file(asset.local_path)
    log.info("Local:   File=%s  (.%s — unversioned flow)",
             asset.local_path.name, asset.local_path.suffix.lstrip(".").lower() or "no-ext")
    log.info("         md5=%s  path=%s", local_md5[:12], asset.local_path)

    head       = s3_head(asset.s3_key)
    remote_md5 = None
    if head:
        etag       = head.get("ETag", "").strip('"')
        remote_md5 = etag if "-" not in etag else None
        log.info("S3:      etag=%s  last_modified=%s  size=%s",
                 etag, head.get("LastModified"), head.get("ContentLength"))
    else:
        log.info("S3:      object does not exist yet (first deploy)")

    status, headers, body = http_get(asset.live_url)
    live_md5 = md5_bytes(body) if status == 200 else None
    if status == 200:
        log.info("Live:    status=200  md5=%s  x-cache=%s  age=%s",
                 live_md5[:12], headers.get("x-cache", "?"),
                 headers.get("age", "?"))
    else:
        log.info("Live:    status=%s (not currently serving)", status)

    if live_md5 == local_md5 and live_md5 is not None:
        log.info("Already deployed (md5 match). Nothing to do.")
        return PreResult(asset, local_md5, "n/a", remote_md5,
                         live_md5, "n/a", status, needs_upload=False)

    log.info("Content differs (or first deploy) — will upload.")
    return PreResult(asset, local_md5, "n/a", remote_md5,
                     live_md5, "n/a", status, needs_upload=True)


# ---------------------------------------------------------------------------
# PHASE 2: DEPLOY
# ---------------------------------------------------------------------------

def phase_deploy(pre_results: list[PreResult], dry_run: bool) -> str | None:
    to_upload = [r for r in pre_results if r.needs_upload]
    if not to_upload:
        log.info("--- DEPLOY: skipped (nothing to upload) ---")
        return None

    log.info("--- DEPLOY: %s ---", ", ".join(r.asset.name for r in to_upload))
    for r in to_upload:
        s3_upload(r.asset, dry_run)

    paths = [r.asset.cf_path for r in to_upload]
    return cloudfront_invalidate(paths, dry_run)


# ---------------------------------------------------------------------------
# PHASE 3: POST-DEPLOYMENT VERIFICATION
# ---------------------------------------------------------------------------

def phase_post(pre_results: list[PreResult], inv_id: str | None, dry_run: bool) -> bool:
    to_verify = [r for r in pre_results if r.needs_upload]
    if not to_verify:
        log.info("--- POST: skipped (nothing was deployed) ---")
        return True

    log.info("--- POST: verifying %s ---", ", ".join(r.asset.name for r in to_verify))

    if dry_run:
        log.info("[DRY-RUN] would poll invalidation and verify live URLs")
        return True

    if inv_id and not cloudfront_wait(inv_id):
        return False

    all_ok = True
    for r in to_verify:
        all_ok = verify_live(r) and all_ok
    return all_ok


def verify_live(pre: PreResult) -> bool:
    asset = pre.asset
    versioned = is_versioned(asset)
    for attempt in range(1, VERIFY_RETRIES + 1):
        status, headers, body = http_get(asset.live_url)
        if status != 200:
            log.warning("%s attempt %d: status=%s, retrying...",
                        asset.name, attempt, status)
            time.sleep(VERIFY_BACKOFF_S)
            continue

        live_md5 = md5_bytes(body)

        # Non-HTML files (data.json, CSV, binary): MD5-only verification
        if not versioned:
            md5_ok = (live_md5 == pre.local_md5)
            log.info("%s verify: md5_match=%s  x-cache=%s",
                     asset.name, md5_ok, headers.get("x-cache", "?"))
            if md5_ok:
                log.info("%s: VERIFIED (md5 match, unversioned)", asset.name)
                return True
            log.warning("%s attempt %d: md5 mismatch, retrying...", asset.name, attempt)
            time.sleep(VERIFY_BACKOFF_S)
            continue

        # HTML files: banner-enforced verification (MD5 + version match)
        live_banner  = parse_banner(body.decode("utf-8", errors="replace"))
        live_version = live_banner.version

        md5_ok = (live_md5 == pre.local_md5)
        ver_ok = (live_version == pre.local_version)

        log.info("%s verify: md5_match=%s  version_match=%s (live=%s expected=%s)  x-cache=%s",
                 asset.name, md5_ok, ver_ok, live_version, pre.local_version,
                 headers.get("x-cache", "?"))

        if md5_ok and ver_ok:
            log.info("%s: VERIFIED v%s", asset.name, pre.local_version)
            return True

        log.warning("%s attempt %d: mismatch, retrying...", asset.name, attempt)
        time.sleep(VERIFY_BACKOFF_S)

    log.error("%s: VERIFICATION FAILED after %d attempts", asset.name, VERIFY_RETRIES)
    return False


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def run_flow(asset_names: list[str], status_only: bool,
             force: bool, dry_run: bool) -> int:
    log.info("=" * 70)
    log.info("deploy.py v%s (updated %s)  mode=%s  force=%s  dry_run=%s",
             __version__, __updated__,
             "status" if status_only else "deploy", force, dry_run)
    log.info("bucket=%s  distribution=%s", BUCKET, DISTRIBUTION_ID)
    log.info("=" * 70)

    started = time.time()
    pre_results = [phase_pre(ASSETS[n], force) for n in asset_names]

    if status_only:
        log.info("--- STATUS ONLY: stopping after PRE ---")
        log.info("Done in %.2fs", time.time() - started)
        return 0

    inv_id = phase_deploy(pre_results, dry_run)
    ok = phase_post(pre_results, inv_id, dry_run)

    log.info("=" * 70)
    log.info("RESULT: %s in %.2fs", "SUCCESS" if ok else "FAILED",
             time.time() - started)
    log.info("=" * 70)
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="deploy.py",
                                description="Strategy Trader S3+CloudFront deploy.")
    p.add_argument("--version", action="version",
                   version=f"deploy.py {__version__} ({__updated__})")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name, help_text in [
        ("status", "PRE only: report local vs S3 vs live, no changes."),
        ("dashboard", "Full flow for paper dashboard."),
        ("live-dashboard", "Full flow for live dashboard."),
        ("live-data", "Full flow for live-data.json seed/baseline."),
        ("schwab-live-dashboard", "Full flow for Schwab live POC dashboard HTML."),
        ("schwab-live-data", "Full flow for schwab-live-data.json seed/baseline."),
        ("dashboards", "Full flow for paper + live dashboards."),
        ("index", "Full flow for index."),
        ("data", "Full flow for data.json (unversioned, MD5-only)."),
        ("startup-audio", "Full flow for startup audio."),
        ("crash-audio", "Full flow for crash alarm audio."),
        ("audio", "Full flow for all dashboard audio."),
        ("both", "Full flow for dashboard + index."),
        ("all",  "Full flow for dashboard + index + data + audio."),
    ]:
        s = sub.add_parser(name, help=help_text)
        s.add_argument("--force", action="store_true",
                       help="Allow downgrade / same-version / unversioned-remote deploys.")
        s.add_argument("--dry-run", action="store_true",
                       help="Print actions, do not upload or invalidate.")
    return p


def main() -> None:
    args = build_parser().parse_args()
    require_aws_cli()

    if args.cmd == "status":
        targets = ["dashboard", "index"]
        status_only = True
    elif args.cmd == "dashboards":
        targets = ["dashboard", "live-dashboard"]
        status_only = False
    elif args.cmd == "both":
        targets = ["dashboard", "index"]
        status_only = False
    elif args.cmd == "all":
        targets = ["dashboard", "index", "data", "startup-audio", "crash-audio"]
        status_only = False
    elif args.cmd == "audio":
        targets = ["startup-audio", "crash-audio"]
        status_only = False
    elif args.cmd == "dashboard":
        targets = ["dashboard", "paper-framework-audit"]
        status_only = False
    else:
        targets = [args.cmd]
        status_only = False

    sys.exit(run_flow(targets, status_only, args.force, args.dry_run))


if __name__ == "__main__":
    main()
