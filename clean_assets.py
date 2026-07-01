#!/usr/bin/python3
#
# clean_assets.py
# ----------------
# Remove stale assets from MaxPatrol 10 VM (PT VM).
#
# Workflow:
#   1. Query Active Directory for the current list of computer objects in a AD OU.
#   2. Ask PT VM (via PDQL) for the assets whose hostname matches that list and extract thier IDs.
#   3. Delete those matching assets from PT VM.
#
# Configuration (PT VM credentials, AD credentials, OU) is loaded from .env
# through config.settings.

import re
import sys
import traceback
from ptvm import PTVM
from datetime import datetime
from config import settings
from ldap3 import Server, Connection, ALL, SUBTREE
import log_file
import notifier
from getpass import getpass

# Allowlist of characters permitted in a hostname (DNS/NetBIOS-safe).
# Anything outside this set (quotes, brackets, spaces, etc.) is rejected,
# Tighten this pattern further if your naming policy is stricter.
_HOSTNAME_RE = re.compile(r'^[A-Za-z0-9._-]{1,255}$')


def sanitize_hostnames(raw):
    """
    Validate hostnames before they are interpolated into a PDQL query.

    Drops None/empty values and any name that does not match the allowlist
    pattern, logging each rejection. Returns the list of safe hostnames.
    """
    clean = []
    for h in raw:
        if not h:
            continue
        h = h.strip()
        if _HOSTNAME_RE.fullmatch(h):
            clean.append(h)
        else:
            print(f"[WARN] Skipping invalid hostname: {h!r}")
            log_file.write(text=f"[WARN] Skipping invalid hostname: {h!r}")
    return clean

def get_first(val):
    """
    Return the first element of an AD attribute.

    ldap3 returns most attributes as lists. This helper flattens a
    single-valued attribute to a scalar (or None if empty).
    """
    if isinstance(val, list):
        return val[0] if val else None
    return val


def get_ad_objects():
    """
    Query Active Directory and return the list of computer hostnames
    found in the configured temporary OU (TEMPOU_DN).
    """
    # AD connection settings (loaded from .env via config.settings)
    AD_SERVER = settings.AD_SERVER
    AD_USER = settings.AD_USER
    AD_PASSWORD = settings.AD_PASSWORD
    TEMPOU_DN = settings.TEMPOU_DN          # base DN of the OU to search
    #AD_PASSWORD = getpass("AD Password: ") #Not for prod

    # Connect over LDAPS (use_ssl=True). get_info=ALL fetches schema/DSE info.
    server = Server(AD_SERVER, get_info=ALL, use_ssl=True)
    # Match only computer objects.
    search_filter="(&(objectCategory=computer)(objectClass=computer))"

    # auto_bind binds (authenticates) immediately; the connection auto-closes on exit.
    with Connection(server, user=AD_USER, password=AD_PASSWORD, auto_bind=True) as conn:
        print(conn.extend.standard.who_am_i())  # sanity check: who we authenticated as

        # Recursive (SUBTREE) search under TEMPOU_DN, requesting a few attributes.
        conn.search(search_base=TEMPOU_DN, search_filter=search_filter, search_scope=SUBTREE, attributes=[
            "name",
            "dNSHostName",
            "operatingSystem",
            #"distinguishedName"
        ])

        # Normalize each AD entry into a simple dict.
        hosts = []
        for o in conn.entries:
            data = o.entry_attributes_as_dict
            hosts.append({
                "name": get_first(data.get("name")),
                "dns": get_first(data.get("dNSHostName")),
                "os": get_first(data.get("operatingSystem")),
                #"dn": get_first(data.get("distinguishedName")),
            })

    # We only need the hostnames for the PDQL filter below.
    result = []
    for host in hosts:
        #print(host['name'], host['dns'], host['os'])
        result.append(host['name'])

    return result

def main():
    """Remove stale PT VM assets, then e-mail a short result summary."""
    start = datetime.now()
    print(f"[INFO] Start removing assets {start}\n")
    log_file.write(text=f"[INFO] Start removing assets {start}\n")

    # --- PT VM API credentials (loaded from .env via config.settings) ---
    MP_HOST = settings.MP_HOST          # PT VM host (FQDN or IP)
    MP_LOGIN = settings.MP_LOGIN        # PT VM API user
    MP_PWD = str(settings.MP_PWD)       # PT VM API password (forced to str)
    CLIENTSECRETKEY = settings.CLIENTSECRETKEY  # OAuth client secret for the API

    try:
        # Authenticate to the PT VM API and obtain an access token.
        connecttoptvm = PTVM(MP_HOST, CLIENTSECRETKEY, MP_LOGIN, MP_PWD)
        connecttoptvm.connect()

        # Pull the current list of computer hostnames from Active Directory, then
        # validate them against the allowlist before they touch the query.
        hosts = sanitize_hostnames(get_ad_objects())

        # Empty-list guard: never build/run a destructive query on an empty set.
        # If AD returned nothing valid, abort rather than risk an ambiguous
        # `filter(Hostname in [])` right before removeAssets().
        if not hosts:
            msg = "No valid hostnames from AD - nothing to remove"
            print(f"[INFO] {msg} {datetime.now()}\n")
            log_file.write(text=f"[INFO] {msg} {datetime.now()}\n")
            notifier.safe_notify(
                subject="Maxpatrol VM Integrations - clean_assets: nothing to remove",
                body=("Maxpatrol VM Integrations - stale asset cleanup\n\n"
                      f"Started: {start:%Y-%m-%d %H:%M:%S}\n"
                      f"Result:  {msg}.\n"),
            )
            return 0

        # Build a PDQL query selecting PT VM assets whose hostname is in the AD list.
        pdql_req = (f"select(@Host, Host.OsName, Host.Hostname as Hostname, Host.SystemID, Host.@CreationTime, "
                    f"Host.@UpdateTime) | filter(Hostname in {hosts})")

        # Resolve the matching assets to their internal PT VM host IDs, then delete them.
        host_ids = connecttoptvm.getHostIdsByPDQL(pdql_req, limit=10000)
        connecttoptvm.removeAssets(host_ids)
        removed = len(host_ids) if host_ids else 0

        end = datetime.now()
        print(f"[INFO] End removing assets {end}\n")
        log_file.write(text=f"[INFO] End removing assets {end}\n")

        # Best-effort result notification (a mail error must not fail the job).
        notifier.safe_notify(
            subject=f"Maxpatrol VM Integrations - clean_assets: removed {removed} stale asset(s)",
            body=("Maxpatrol VM Integrations - stale asset cleanup\n\n"
                  f"Started:        {start:%Y-%m-%d %H:%M:%S}\n"
                  f"Finished:       {end:%Y-%m-%d %H:%M:%S}\n"
                  f"Hosts from AD:  {len(hosts)}\n"
                  f"Stale assets removed: {removed}\n"),
        )
        return 0

    except Exception as exc:
        tb = traceback.format_exc()
        print(f"[ERROR] Maxpatrol VM Integrations - clean_assets failed: {exc}")
        log_file.write(text=f"[ERROR] Maxpatrol VM Integrations - clean_assets failed: {exc}\n{tb}", prefix="error")
        notifier.safe_notify(
            subject="Maxpatrol VM Integrations - clean_assets: stale asset cleanup FAILED",
            body=("Maxpatrol VM Integrations - stale asset cleanup FAILED\n\n"
                  f"Started: {start:%Y-%m-%d %H:%M:%S}\n"
                  f"Error:   {exc}\n\n{tb}"),
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())