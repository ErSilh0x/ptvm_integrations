#!/usr/bin/python3
#
# clean_duplicates.py
# -------------------
# Removes duplicate assets from MaxPatrol 10 VM (PT VM).
#
# A "duplicate" = the same hostname appearing more than once. The most
# recently updated asset is kept; all older copies are deleted.
#
# Workflow:
#   1. Export the asset inventory from PT VM (scoped to a group) to a CSV file.
#   2. Load the CSV into a pandas DataFrame and normalize the columns.
#   3. Detect duplicate hostnames, keeping the newest by UpdateTime.
#   4. Delete the older duplicate assets from PT VM.

import sys
import traceback
from ptvm import PTVM
from datetime import datetime
import log_file
import notifier
from config import (BASE_DIR, OUT_CSV, settings)
import pandas as pd
from pandas import DataFrame
from pathlib import Path


# --- PT VM API credentials (loaded from .env via config.settings) ---
MP_HOST = settings.MP_HOST
MP_LOGIN = settings.MP_LOGIN
MP_PWD = str(settings.MP_PWD)
CLIENTSECRETKEY = settings.CLIENTSECRETKEY
all_gr_id = [settings.ASSETS_GROUP]   # asset group ID(s) to scope the export to

# Path of the intermediate CSV export, written next to this script.
EXPORT_DIR = Path(OUT_CSV)
EXPORT_DIR.mkdir(parents=True, exist_ok=True)
file_name_csv = EXPORT_DIR / 'export_assets.csv'

pd.set_option('display.max_columns', None) # show all columns during print

# PDQL query exporting the asset inventory. Only assets that have both an
# AuditTime and an UpdateTime are included; results are sorted by hostname.
# limit(0) means no row limit (export everything).
pdql_export_assets = (f"select(@Host as Host, host.Hostname as Hostname, Host.@ID as HostID, "
                          f"host.SystemID as SystemID, host.MacAddress as MacAddress, Host.IpAddress as IpAddress, "
                          f"Host.@CreationTime as CreationTime, Host.@UpdateTime as UpdateTime, "
                          f"Host.@AuditTime as AuditTime, Host.@PentestTime as PentestTime) | filter(AuditTime and UpdateTime) | "
                          f"sort(Hostname ASC) | limit(0)")


def export_assets(file: Path, api_connection, pdql, group) -> None:
    """
    Export the asset list from PT VM to a CSV file.

    Delegates to PTVM.exportByPDQLByGroup, which polls the API until the
    export is ready (with bounded retries on HTTP 404).
    """
    #print(api_connection)
    sleep_time = 5  # initial seconds to wait between export-status polls
    api_connection.exportByPDQLByGroup(pdql=pdql, fileName=file, sleep_time=sleep_time, gr=group)

    return None


def read_csv_to_df(file: Path):
    """
    Read the exported CSV into a DataFrame and normalize the columns.

    Hostname/Host are upper-cased and trimmed so duplicate detection is
    case-insensitive; UpdateTime is parsed to datetime for sorting.
    """
    # Semicolon-delimited CSV; read everything as str to avoid type coercion surprises.
    df = pd.read_csv(file, delimiter=';', encoding='utf8', dtype=str)
    df["Hostname"] = df["Hostname"].str.strip().str.upper()
    df["Host"] = df["Host"].str.strip().str.upper()
    df["UpdateTime"] = pd.to_datetime(df["UpdateTime"])  # needed to find the newest row
    df["HostID"] = df["HostID"].str.strip()

    '''print(df.head(5))
    print(df.info())
    print(df["UpdateTime"].value_counts())'''

    return df


def process_df(df: DataFrame):
    """
    Detect duplicate hostnames and return the IDs of the OLDER hostname copies.

    The newest asset per hostname (by UpdateTime) is kept; every older
    asset sharing that hostname is returned for deletion.
    """

    # Keep only the columns needed for duplicate detection.
    df_copy = df[["Hostname", "UpdateTime", "HostID"]]

    # Sort by date so the latest date goes to the bottom
    df_copy = df_copy.sort_values('UpdateTime', ascending=True)

    # Mark every row that is a duplicate hostname EXCEPT the last (newest) one.
    duplicated_hostnames_mask = df_copy.duplicated(subset=['Hostname'], keep='last')

    # Keep only the older duplicate rows (the ones we intend to delete).
    df_duplicated_hostnames = df_copy[duplicated_hostnames_mask]

    # Collect the unique host IDs to delete as a plain Python list.
    ids = df_duplicated_hostnames['HostID'].unique().tolist()

    '''print(df_duplicated_hostnames.head(10))
    print(df_duplicated_hostnames.info())'''
    
    if len(ids) > 0:
        _log(f"Found duplicate entries:\n"
             f"{df_duplicated_hostnames['Hostname'].value_counts()}")
        #print(f"Found duplicate entries:")
        #print(df_duplicated_hostnames["Hostname"].value_counts())
    else:
        _log(f"No duplicates found")
        #print(f"No duplicates found")

    return ids


def _log(text, level="INFO"):
    """Mirror project logging: tagged line to stdout and to log_file."""
    line = f"[{level}] {text}"
    print(line)
    prefix = "error" if level == "ERROR" else "log"
    log_file.write(text=f"{line} {datetime.now()}", prefix=prefix)



def main():
    """Remove duplicate PT VM assets, then e-mail a short result summary."""
    start = datetime.now()
    _log(f"Start Remove duplicates {start}\n")

    try:
        # Authenticate to the PT VM API and obtain an access token.
        connecttoptvm = PTVM(MP_HOST, CLIENTSECRETKEY, MP_LOGIN, MP_PWD)
        connecttoptvm.connect()

        # Step 1: export the current asset inventory from PT VM to a CSV file.
        export_assets(file=file_name_csv, api_connection=connecttoptvm,
                      pdql=pdql_export_assets, group=all_gr_id)

        # Steps 2-3: load the CSV and compute the host IDs of the older duplicates.
        host_ids = process_df(read_csv_to_df(file=file_name_csv))

        # Step 4: delete the older duplicate assets (only if any were found).
        removed = len(host_ids) if host_ids else 0
        if removed > 0:
            connecttoptvm.removeAssets(host_ids)

        end = datetime.now()
        _log(f"End Remove duplicates {end}\n")
        #print(f"[INFO] End Remove duplicates {end}\n")
        #log_file.write(text=f"[INFO] End Remove duplicates {end}\n")

        if removed > 0:
            subject = f"Maxpatrol VM Integrations - clean_duplicates: removed {removed} duplicate asset(s)"
            result_line = f"Duplicate assets removed: {removed}"
        else:
            subject = "Maxpatrol VM Integrations - clean_duplicates: no duplicates found"
            result_line = "No duplicate assets were found."

        # Best-effort result notification (a mail error must not fail the job).
        notifier.safe_notify(
            subject=subject,
            body=("Maxpatrol VM Integrations - duplicate asset cleanup\n\n"
                  f"Started:  {start:%Y-%m-%d %H:%M:%S}\n"
                  f"Finished: {end:%Y-%m-%d %H:%M:%S}\n"
                  f"{result_line}\n"),
        )
        return 0

    except Exception as exc:
        tb = traceback.format_exc()
        _log(f"clean_duplicates failed: {exc}", level="ERROR")
        #print(f"[ERROR] clean_duplicates failed: {exc}")
        _log(f"clean_duplicates failed: {exc}\n{tb}", level="ERROR")
        #log_file.write(text=f"[ERROR] clean_duplicates failed: {exc}\n{tb}", prefix="error")

        notifier.safe_notify(
            subject="Maxpatrol VM Integrations - clean_duplicates: FAILED",
            body=("Maxpatrol VM Integrations - duplicate asset cleanup FAILED\n\n"
                  f"Started: {start:%Y-%m-%d %H:%M:%S}\n"
                  f"Error:   {exc}\n\n{tb}"),
        )
        return 1

    finally:
        # Always remove CSV export
        try:
            file_name_csv.unlink(missing_ok=True)
            _log(f"Removed temp export: {file_name_csv}")
        except OSError as cleanup_exc:
            _log(f"Could not temp export: {file_name_csv}: {cleanup_exc}")


if __name__ == "__main__":
    sys.exit(main())