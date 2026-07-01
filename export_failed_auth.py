#!/usr/bin/python3
#
# export_failed_auth.py
# ---------------------
# Exports the assets whose authentication FAILED during the latest run of each
# MaxPatrol 10 VM (PT VM) scan task into an .xlsx report, then e-mails that
# report through notifier.py.
#
# Workflow:
#   1. Connect to the PT VM API (connecttoptvm.PTVM; credentials from .env).
#   2. Enumerate scan tasks (PTVM.getScanTasks).
#   3. For each task, collect the targets whose last scan job failed
#      authentication (PTVM.getScanWithFaildAuth).
#   4. Write the collected assets into a formatted .xlsx report.
#   5. E-mail the report as an attachment (notifier.notify).
#
# Configuration (PT VM credentials, mail settings) is loaded from .env through
# config. An optional SCAN_TASK_IDS variable in .env (comma-separated) limits
# the run to specific scan task IDs; when it is unset, every scan task found is
# processed.
#
# Usage:
#   python3 export_failed_auth.py

import os
import sys
from datetime import datetime
from pathlib import Path
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from ptvm import PTVM
from config import settings
from notifier import notify
import log_file


# Report files are written next to this module, under reports/.
BASE_DIR = Path(__file__).resolve().parent
REPORTS_DIR = BASE_DIR / "reports"

# Spreadsheet columns, in display order.
REPORT_HEADERS = [
    "#",
    "Scan task",
    "Scan task ID",
    "Asset (failed authentication)",
]


def _log(text, level="INFO"):
    """
    Print a tagged line to stdout and mirror it to the project log file.
    """
    line = f"[{level}] {text}"
    print(line)
    try:
        prefix = "error" if level == "ERROR" else "log"
        log_file.write(text=f"{line} {datetime.now()}", prefix=prefix)
    except Exception:
        pass


def extract_scan_tasks(raw_tasks):
    """
    Normalise the PT VM scan-tasks response into a list of (task_id, task_name).

    getScanTasks() may return either a plain list of task objects or a dict that
    wraps them under "items", so both shapes are handled. Tasks without an id
    are skipped because they cannot be queried.
    """
    if isinstance(raw_tasks, dict):
        items = raw_tasks.get("items", [])
    else:
        items = raw_tasks or []

    tasks = []
    for item in items:
        if not isinstance(item, dict):
            continue
        task_id = item.get("id")
        if not task_id:
            continue
        # Fall back to the id when no human-readable name is present.
        task_name = item.get("name") or item.get("displayName") or task_id
        tasks.append((task_id, task_name))
    return tasks


def select_task_ids():
    """
    Return the optional SCAN_TASK_IDS allowlist from .env, or None for "all".

    SCAN_TASK_IDS is a comma-separated list of scan task IDs. When it is empty
    or unset, the module processes every scan task returned by the API.
    """
    raw = os.getenv("SCAN_TASK_IDS")
    if not raw:
        return None
    ids = [item.strip() for item in raw.split(",") if item.strip()]
    return ids or None


def format_target(target):
    """
    Render a scan target as a human-readable string for the report.

    A target is normally an IP/hostname string, but the API can also return a
    dict; in that case the most descriptive field available is used, falling
    back to the raw repr so information is never silently lost.
    """
    if isinstance(target, dict):
        for key in ("ip", "address", "host", "hostname", "name", "target"):
            value = target.get(key)
            if value:
                return str(value)
        return str(target)
    return str(target)


def collect_failed_auth_assets(connect, tasks):
    """
    Walk the given (task_id, task_name) list and gather every asset whose last
    scan job failed authentication.

    A failure in one task is logged and skipped so that the rest of the tasks
    still get processed. Returns a list of record dicts:
        {"task": <name>, "taskId": <id>, "asset": <str>}
    """
    records = []
    for task_id, task_name in tasks:
        #_log(f"Checking scan task '{task_name}' ({task_id}) for failed authentications")
        try:
            targets = connect.getScanWithFaildAuth(task_id)
        except Exception as exc:
            #_log(f"Could not read failed-auth assets for task {task_id}: {exc}")
            continue

        for target in targets:
            records.append({
                "task": task_name,
                "taskId": task_id,
                "asset": format_target(target),
            })
        if len(targets) > 0:
            _log(f"Task '{task_name}': {len(targets)} asset(s) with failed authentication")
    return records


def dedupe_records(records):
    """Drop duplicate (taskId, asset) pairs while preserving first-seen order."""
    seen = set()
    unique = []
    for record in records:
        key = (record["taskId"], record["asset"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return unique


def _autosize_columns(sheet, min_width=8, max_width=80):
    """Resize each column to fit its longest cell value, within sane bounds."""
    for column_cells in sheet.columns:
        longest = 0
        column_letter = get_column_letter(column_cells[0].column)
        for cell in column_cells:
            if cell.value is None:
                continue
            longest = max(longest, len(str(cell.value)))
        width = min(max(longest + 2, min_width), max_width)
        sheet.column_dimensions[column_letter].width = width


def build_report(records, output_path):
    """
    Write the collected failed-auth assets into a formatted .xlsx workbook.

    The header row is styled and frozen, an auto-filter is applied, and column
    widths are sized to their content. Returns the saved Path.
    """
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Failed auth assets"

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="34495E")
    header_alignment = Alignment(horizontal="center", vertical="center")

    # Header row.
    for column_index, header in enumerate(REPORT_HEADERS, start=1):
        cell = sheet.cell(row=1, column=column_index, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment

    # Data rows (the first column is a simple 1-based sequence number).
    for row_index, record in enumerate(records, start=2):
        sheet.cell(row=row_index, column=1, value=row_index - 1)
        sheet.cell(row=row_index, column=2, value=record["task"])
        sheet.cell(row=row_index, column=3, value=record["taskId"])
        sheet.cell(row=row_index, column=4, value=record["asset"])

    # Freeze the header, enable filtering, and size columns to their content.
    sheet.freeze_panes = "A2"
    last_column_letter = get_column_letter(len(REPORT_HEADERS))
    last_row = max(len(records) + 1, 1)
    sheet.auto_filter.ref = f"A1:{last_column_letter}{last_row}"
    _autosize_columns(sheet)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path


def build_email_body(records, tasks_count, report_path):
    """Compose a short plain-text summary for the notification e-mail."""
    asset_count = len(records)
    lines = [
        "Maxpatrol VM Integrations - assets with failed authentication (last scan jobs)",
        "",
        f"Generated:               {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"Scan tasks checked:      {tasks_count}",
        f"Assets with failed auth: {asset_count}",
        f"Report file:             {report_path.name}",
        "",
    ]
    if asset_count:
        lines.append("The full list of affected assets is in the attached .xlsx report.")
    else:
        lines.append("No assets with failed authentication were found in the last scan jobs.")
    return "\n".join(lines)


def main():
    """Run the full export-and-notify workflow. Returns a process exit code."""
    _log(f"Start export of assets with failed authentication {datetime.now()}")

    # --- PT VM API credentials (loaded from .env via config.settings) ---
    mp_host = settings.MP_HOST              # PT VM host (FQDN or IP)
    mp_login = settings.MP_LOGIN            # PT VM API user
    mp_password = str(settings.MP_PWD)      # PT VM API password (forced to str)
    client_secret = settings.CLIENTSECRETKEY  # OAuth client secret for the API

    # Connect to the PT VM API and obtain an access token.
    connecttoptvm = PTVM(mp_host, client_secret, mp_login, mp_password)
    connecttoptvm.connect()

    # Enumerate scan tasks, optionally narrowed by SCAN_TASK_IDS from .env.
    raw_tasks = connecttoptvm.getScanTasks()
    tasks = extract_scan_tasks(raw_tasks)

    allowlist = select_task_ids()
    if allowlist is not None:
        tasks = [task for task in tasks if task[0] in allowlist]
        _log(f"SCAN_TASK_IDS set: limiting run to {len(tasks)} task(s)")

    if not tasks:
        _log("No scan tasks found to process - nothing to export", "WARN")
        return 0

    # Collect assets with failed authentication from each task's last scan job.
    records = collect_failed_auth_assets(connecttoptvm, tasks)
    records = dedupe_records(records)

    # Write the .xlsx report (timestamped so successive runs do not overwrite).
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    report_path = REPORTS_DIR / f"failed_auth_assets_{timestamp}.xlsx"
    build_report(records, report_path)
    _log(f"Report written: {report_path} ({len(records)} asset row(s))")

    # E-mail the report through the .env-configured notifier.
    subject = f"Maxpatrol VM Integrations: {len(records)} asset(s) with failed authentication"
    body = build_email_body(records, len(tasks), report_path)
    try:
        notify(subject=subject, body=body, attachments=[str(report_path)])
    except Exception as exc:
        # The report still exists on disk; surface the mail failure to the caller.
        _log(f"Report generated but e-mail notification failed: {exc}", "ERROR")
        return 1

    _log(f"End export of assets with failed authentication {datetime.now()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
