import argparse
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from core.config import _find_project_root, getenv
from services.archive.drive_archive import DRIVE_SCOPES
from services.google_admin import ADMIN_DIRECTORY_USER_SCOPES
from services.mailer import SCOPES as GMAIL_SCOPES

PROJECT_ROOT = _find_project_root(Path(__file__).resolve().parent)

# token.json is shared by the mailer and the Drive archiver, so it needs both scope sets.
REGULAR_SCOPES = list(dict.fromkeys([*GMAIL_SCOPES, *DRIVE_SCOPES]))

TARGETS = {
    "regular": ("TOKEN_FILE", "token.json", REGULAR_SCOPES),
    "admin": ("GOOGLE_ADMIN_TOKEN_FILE", "token_admin.json", ADMIN_DIRECTORY_USER_SCOPES),
}


def _resolve(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def _manual_flow(flow: InstalledAppFlow) -> Credentials:
    # No local server: the browser redirect to localhost fails, and the user pastes that URL back.
    flow.redirect_uri = "http://localhost"
    auth_url, state = flow.authorization_url(access_type="offline", prompt="consent")
    print(f"\nOpen this URL in your browser:\n\n{auth_url}\n")
    print("After approving, the browser will show a 'can't connect' page on localhost.")
    redirected = input("Paste the full URL from the address bar here: ").strip()

    query = parse_qs(urlparse(redirected).query)
    if "error" in query:
        sys.exit(f"Authorization failed: {query['error'][0]}")
    if query.get("state", [None])[0] != state:
        sys.exit("State mismatch; paste the URL from this exact authorization attempt.")
    if "code" not in query:
        sys.exit("No 'code' parameter found in the pasted URL.")

    flow.fetch_token(code=query["code"][0])
    return flow.credentials


def _authorize(
    name: str, credentials_path: Path, token_path: Path, scopes: list[str], no_browser: bool, manual: bool
) -> None:
    print(f"\n=== {name} token -> {token_path}")
    print("Scopes:\n  " + "\n  ".join(scopes))
    if name == "admin":
        print("Sign in with a Google Workspace admin account.")
    if sys.stdin.isatty():
        input("Press Enter to start the OAuth flow...")

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
    # prompt=consent forces Google to issue a refresh token even if the app was previously authorized.
    if manual:
        creds = _manual_flow(flow)
    else:
        creds = flow.run_local_server(port=0, open_browser=not no_browser, access_type="offline", prompt="consent")

    if not creds.refresh_token:
        sys.exit(f"No refresh token returned for {name}; token would expire within an hour. Aborting.")

    if token_path.exists():
        backup = token_path.with_name(f"{token_path.stem}.bak{token_path.suffix}")
        token_path.replace(backup)
        print(f"Backed up existing token to {backup}")

    token_path.write_text(creds.to_json())
    token_path.chmod(0o600)
    print(f"Wrote {token_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Google OAuth token files for the app.")
    parser.add_argument("which", nargs="?", choices=[*TARGETS, "all"], default="all")
    parser.add_argument("--no-browser", action="store_true", help="Print the auth URL instead of opening a browser.")
    parser.add_argument(
        "--manual", action="store_true", help="Paste the redirect URL back instead of running a local server (WSL)."
    )
    args = parser.parse_args()

    credentials_path = _resolve(getenv("CREDENTIALS_FILE", "credentials.json"))
    if not credentials_path.exists():
        sys.exit(f"OAuth client file not found: {credentials_path}")

    names = list(TARGETS) if args.which == "all" else [args.which]
    for name in names:
        env_var, default, scopes = TARGETS[name]
        _authorize(name, credentials_path, _resolve(getenv(env_var, default)), scopes, args.no_browser, args.manual)


if __name__ == "__main__":
    main()
