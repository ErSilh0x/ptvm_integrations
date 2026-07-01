#!/usr/bin/python3
#
# run_all.py
# ----------
# Main orchestrator for the ptvm_integrations toolkit extension.
#
# It runs the individual maintenance/integration modules (clean_duplicates.py,
# clean_assets.py) as isolated subprocesses, one after
# another, and prints a summary at the end.
#
# Why subprocesses instead of `import`?
#   The existing modules execute their work at import time (no main() guard),
#   each builds its own PT VM connection, and they are already run today as
#   standalone `python3 <module>.py` processes (Docker/cron). Running them as
#   subprocesses keeps that contract, isolates failures (one module crashing
#   does not abort the rest), and means adding a future module is a one-line
#   change to the MODULES registry below.
#
# Add a future module:
#   Append a Module(...) entry to MODULES. That's it.
#
# Usage:
#   python3 run_all.py                 # run all enabled modules, in order
#   python3 run_all.py --list          # list registered modules and exit
#   python3 run_all.py --only clean_duplicates
#   python3 run_all.py --skip clean_assets
#   python3 run_all.py --dry-run       # show what would run, run nothing
#   python3 run_all.py --stop-on-error # abort on first failure
#   python3 run_all.py --timeout 1800  # per-module timeout in seconds

import argparse
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import log_file
import notifier

# Project root (this file's directory). Subprocesses run with this as their
# working directory so .env discovery and relative paths behave exactly as
# they do when a module is launched directly.
BASE_DIR = Path(__file__).resolve().parent


@dataclass
class Module:
    """A single runnable integration step."""
    name: str          # short id used by --only / --skip
    script: str        # filename relative to BASE_DIR
    description: str    # one-line human description
    enabled: bool = True  # registered but skipped by default when False


# --- Module registry -----------------------------------------------------
# Order matters: modules run top-to-bottom. Dedup before stale-cleanup keeps
# the inventory tidy first. Register future modules here (see INTEGRATION_IDEAS.md).
MODULES = [
    Module(
        name="clean_duplicates",
        script="clean_duplicates.py",
        description="Remove duplicate assets (keep newest by UpdateTime).",
    ),
    Module(
        name="clean_assets",
        script="clean_assets.py",
        description="Remove stale assets that no longer exist in Active Directory group.",
    ),
    Module(
        name="export_failed_auth",
        script="export_failed_auth.py",
        description="Export assets with failed authentication from last scan jobs to .xlsx and e-mail it.",
    ),
]


def _log(text: str) -> None:
    """Print to console and append to the run-wide log file."""
    print(text)
    log_file.write(text=text)


def select_modules(args) -> list[Module]:
    """Resolve the registry down to the modules that should actually run."""
    selected = []
    for m in MODULES:
        if args.only and m.name not in args.only: # if module name is not an only argument
            continue
        if args.skip and m.name in args.skip:
            continue
        # --only forces a module to run even if it is disabled by default;
        # otherwise respect the enabled flag.
        if not m.enabled and not (args.only and m.name in args.only):
            continue
        selected.append(m)
    return selected


def run_module(module: Module, timeout: int) -> dict:
    """
    Run one module as a subprocess and return a result record.

    stdout/stderr are streamed straight through to this process so the child's
    own logging (console + its logs/ files) keeps working unchanged.
    """
    script_path = BASE_DIR / module.script
    started = time.monotonic() # Better for measuring durations

    if not script_path.exists():
        _log(f"[ERROR] {module.name}: script not found: {script_path}")
        return {"module": module, "status": "missing", "rc": None, "seconds": 0.0}

    _log(f"\n[INFO] ===== START {module.name} ({module.script}) {datetime.now()} =====")
    try:
        completed = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=str(BASE_DIR),
            timeout=timeout,
        )
        rc = completed.returncode
        status = "ok" if rc == 0 else "failed"
    except subprocess.TimeoutExpired:
        _log(f"[ERROR] {module.name}: timed out after {timeout}s")
        status, rc = "timeout", None
    except Exception:
        # Defensive: a failure to even launch the child must not crash the run.
        _log(f"[ERROR] {module.name}: failed to launch (see log)")
        status, rc = "error", None

    seconds = time.monotonic() - started
    _log(f"[INFO] ===== END   {module.name} status={status} rc={rc} "
         f"took={seconds:.1f}s =====")
    return {"module": module, "status": status, "rc": rc, "seconds": seconds}


def print_summary(results: list[dict]) -> None:
    """Print an aligned summary table of all module outcomes."""
    _log("\n[INFO] ===== SUMMARY =====")
    if not results:
        _log("[INFO] No modules ran.")
        return
    width = max(len(r["module"].name) for r in results)
    for r in results:
        _log(f"  {r['module'].name:<{width}}  {r['status']:<8}  "
             f"rc={r['rc']!s:<5}  {r['seconds']:.1f}s")


def build_email_summary(results: list[dict], started: datetime, ended: datetime) -> str:
    """Compose the plain-text body for the end-of-run notification e-mail."""
    failures = [r for r in results if r["status"] != "ok"]
    ok = len(results) - len(failures)
    width = max((len(r["module"].name) for r in results), default=0)

    lines = [
        "Maxpatrol VM Integrations run (run_all.py)",
        "",
        f"Started:  {started:%Y-%m-%d %H:%M:%S}",
        f"Finished: {ended:%Y-%m-%d %H:%M:%S}",
        f"Modules:  {len(results)} (ok={ok}, problems={len(failures)})",
        "",
        "Per-module results:",
    ]
    for r in results:
        lines.append(f"  {r['module'].name:<{width}}  {r['status']:<8}  "
                     f"rc={r['rc']!s:<5}  {r['seconds']:.1f}s")
    if failures:
        lines += ["", "Problem modules: "
                  + ", ".join(r["module"].name for r in failures)]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run ptvm_integrations maintenance modules in sequence.")
    parser.add_argument("--list", action="store_true",
                        help="List registered modules and exit.")
    parser.add_argument("--only", nargs="+", metavar="NAME",
                        help="Run only these module(s) by name.")
    parser.add_argument("--skip", nargs="+", metavar="NAME",
                        help="Skip these module(s) by name.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show what would run without executing anything.")
    parser.add_argument("--stop-on-error", action="store_true",
                        help="Abort the run on the first failing module "
                             "(default: continue with the rest).")
    parser.add_argument("--timeout", type=int, default=3600,
                        help="Per-module timeout in seconds (default: 3600).")
    parser.add_argument("--no-email", action="store_true",
                        help="Do not send the consolidated e-mail summary at "
                             "the end of the run.")
    args = parser.parse_args()

    if args.list:
        print("Registered modules:")
        for m in MODULES:
            flag = "enabled" if m.enabled else "disabled"
            print(f"  {m.name:<18} [{flag:^8}] {m.script:<22} {m.description}")
        return 0

    selected = select_modules(args)
    if not selected:
        _log("[WARN] No modules selected to run.")
        return 0

    run_started = datetime.now()
    _log(f"[INFO] Maxpatrol VM Integrations Orchestrator Start {run_started} "
         f"(modules: {', '.join(m.name for m in selected)})")

    if args.dry_run:
        for m in selected:
            print(f"[DRY-RUN] would run: {m.name} -> {m.script}")
        return 0

    results = []
    for module in selected:
        result = run_module(module, timeout=args.timeout)
        results.append(result)
        if result["status"] != "ok" and args.stop_on_error:
            _log(f"[ERROR] Stopping: {module.name} failed and --stop-on-error is set.")
            break

    print_summary(results)
    run_ended = datetime.now()
    _log(f"[INFO] Maxpatrol VM Integrations Orchestrator End {run_ended}")

    # Exit non-zero if any module did not finish cleanly (useful for cron/CI).
    failures = [r for r in results if r["status"] != "ok"] # return list of r if status not ok in results

    # Consolidated run notification (best-effort: a mail error never changes
    # the orchestrator's exit code).
    if results and not args.no_email:
        ok = len(results) - len(failures)
        overall = "OK" if not failures else f"{len(failures)} FAILED"
        notifier.safe_notify(
            subject=f"Maxpatrol VM Integrations: {overall} ({ok}/{len(results)} ok)",
            body=build_email_summary(results, run_started, run_ended),
        )

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
