"""Download one NGED licence area's LTDS CIM zip from the Connected Data Portal.

Usage: python tools/fetch_nged.py west-midlands area.zip

Set NGED_API_TOKEN to send a portal API token (free: register on the portal, then
My User Profile > API Tokens). Exits with status 3 when the portal refuses or is unavailable,
so a scheduled job can tell that apart from a fault in ltds-check.
"""
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request

HOST = "connecteddata.nationalgrid.co.uk"
LISTING = f"https://{HOST}/api/3/action/package_show?id=ltds-common-information-model"
UNAVAILABLE = 3


class KeepTokenPrivate(urllib.request.HTTPRedirectHandler):
    """Downloads can redirect to a storage host, which must not be sent the portal token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new and urllib.parse.urlsplit(newurl)[:2] != ("https", HOST):
            new.remove_header("Authorization")
        return new


def get(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "ltds-check (+https://github.com/aranganrishikesh/ltds-check)"})
    token = os.environ.get("NGED_API_TOKEN", "").strip()
    if token and urllib.parse.urlsplit(url)[:2] == ("https", HOST):
        request.add_header("Authorization", token)
    return urllib.request.build_opener(KeepTokenPrivate).open(request, timeout=120)


def main(area: str, out: str) -> int:
    try:
        with get(LISTING) as response:
            resources = json.load(response)["result"]["resources"]
        url = next((r["url"] for r in resources if r.get("url", "").endswith(f"ltds-cim-{area}.zip")), None)
        if not url:
            print(f"No download link for {area} in the portal's listing. It hides links that need a token.", file=sys.stderr)
            return UNAVAILABLE
        with get(url) as response, open(out, "wb") as fh:
            shutil.copyfileobj(response, fh)
    except urllib.error.HTTPError as exc:
        hint = "" if os.environ.get("NGED_API_TOKEN") else " Try setting NGED_API_TOKEN."
        print(f"The NGED portal answered {exc.code} {exc.reason}.{hint}", file=sys.stderr)
        return UNAVAILABLE
    except (OSError, ValueError, KeyError) as exc:
        print(f"Couldn't download from the NGED portal: {exc}", file=sys.stderr)
        return UNAVAILABLE
    print(f"{url} -> {out} ({os.path.getsize(out):,} bytes)")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    raise SystemExit(main(*sys.argv[1:]))
