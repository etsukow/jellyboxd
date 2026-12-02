#!/usr/bin/env python3
"""Upload a package to the Chrome Web Store and submit it for review (API v2).

Usage: publish_chrome.py PACKAGE.zip

Environment:
  CWS_SERVICE_ACCOUNT_JSON  the service account key (JSON text, or a path to the file)
  CWS_PUBLISHER_ID          the publisher ID from the Developer Dashboard
  CWS_ITEM_ID               optional, defaults to Jellyboxd's item ID

Standard library only; the token is signed with the openssl command.
"""

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ITEM_ID = os.environ.get("CWS_ITEM_ID", "knhaacoejjhijmlhpkcdijhdbnooiipe")
SCOPE = "https://www.googleapis.com/auth/chromewebstore"
API = "https://chromewebstore.googleapis.com"


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def service_account():
    raw = os.environ["CWS_SERVICE_ACCOUNT_JSON"].strip()
    if not raw.startswith("{"):
        with open(os.path.expanduser(raw)) as f:
            raw = f.read()
    return json.loads(raw)


def access_token(key):
    now = int(time.time())
    header = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = b64(json.dumps({
        "iss": key["client_email"],
        "scope": SCOPE,
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 600,
    }).encode())
    with tempfile.NamedTemporaryFile("w", delete=False) as f:
        os.chmod(f.name, 0o600)
        f.write(key["private_key"])
        key_path = f.name
    try:
        signature = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", key_path],
            input=header + b"." + claims, capture_output=True, check=True,
        ).stdout
    finally:
        os.unlink(key_path)
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": (header + b"." + claims + b"." + b64(signature)).decode(),
    }).encode()
    with urllib.request.urlopen("https://oauth2.googleapis.com/token", data=body, timeout=30) as r:
        return json.loads(r.read())["access_token"]


def call(token, method, url, data=None, content_type="application/json"):
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + token,
        "Content-Type": content_type,
    })
    try:
        with urllib.request.urlopen(request, timeout=300) as r:
            text = r.read().decode()
    except urllib.error.HTTPError as err:
        sys.exit(f"{method} {url} failed ({err.code}): {err.read().decode()[:1000]}")
    return json.loads(text) if text.strip() else {}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    publisher = os.environ["CWS_PUBLISHER_ID"].strip()
    item = f"publishers/{publisher}/items/{ITEM_ID}"
    token = access_token(service_account())

    with open(sys.argv[1], "rb") as f:
        package = f.read()
    upload = call(token, "POST", f"{API}/upload/v2/{item}:upload", package, "application/zip")
    print("Upload:", upload.get("uploadState"), upload.get("crxVersion", ""))

    for _ in range(30):
        if upload.get("uploadState") != "IN_PROGRESS":
            break
        time.sleep(10)
        status = call(token, "GET", f"{API}/v2/{item}:fetchStatus")
        upload = {"uploadState": status.get("lastAsyncUploadState", "IN_PROGRESS")}
    if upload.get("uploadState") not in ("SUCCEEDED", "SUCCESS"):
        sys.exit(f"Upload did not succeed: {json.dumps(upload)[:1000]}")

    published = call(token, "POST", f"{API}/v2/{item}:publish", b"{}")
    print("Publish:", json.dumps(published)[:500])


if __name__ == "__main__":
    main()
