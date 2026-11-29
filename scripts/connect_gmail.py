"""Get a Gmail refresh token for the Windows credential setup script."""
import base64
import hashlib
import json
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx


def authorize(client_path, label_name):
    client = json.loads(Path(client_path).read_text(encoding="utf-8-sig"))["installed"]
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            values = parse_qs(url.query)
            if url.path != "/callback" or values.get("state") != [state]:
                self.send_error(400)
                return
            result.update(values)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"OAuth response recorded. Return to PowerShell.")

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        server.timeout = 1
        redirect = f"http://127.0.0.1:{server.server_port}/callback"
        params = dict(client_id=client["client_id"], redirect_uri=redirect,
                      response_type="code", access_type="offline", prompt="consent",
                      scope="https://www.googleapis.com/auth/gmail.readonly", state=state,
                      code_challenge=challenge, code_challenge_method="S256")
        webbrowser.open("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params))
        deadline = time.monotonic() + 240
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if "code" not in result:
        raise ValueError("Authorization was declined or timed out")

    with httpx.Client(timeout=15, trust_env=False) as session:
        response = session.post("https://oauth2.googleapis.com/token", data={
            "client_id": client["client_id"], "client_secret": client["client_secret"],
            "grant_type": "authorization_code", "code": result["code"][0],
            "redirect_uri": redirect, "code_verifier": verifier,
        })
        tokens = response.raise_for_status().json()
        response = session.get("https://gmail.googleapis.com/gmail/v1/users/me/labels",
                               headers={"Authorization": "Bearer " + tokens["access_token"]})
        labels = response.raise_for_status().json()["labels"]
        label_id = next((row["id"] for row in labels if row["name"] == label_name), None)
        if label_id is None:
            raise ValueError("Create the requested Gmail label before connecting")
    return dict(JOBPILOT_GMAIL_CLIENT_ID=client["client_id"],
                JOBPILOT_GMAIL_CLIENT_SECRET=client["client_secret"],
                JOBPILOT_GMAIL_REFRESH_TOKEN=tokens["refresh_token"],
                JOBPILOT_GMAIL_LABEL_ID=label_id)


if __name__ == "__main__":
    try:
        print(json.dumps(authorize(sys.argv[1], sys.argv[2])))
    except ValueError as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit(f"Gmail setup failed ({type(error).__name__}). Check the Desktop OAuth client and Gmail API settings.")
