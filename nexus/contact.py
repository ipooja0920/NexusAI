"""The contact address the download scripts send to SEC, OpenAlex and
ClinicalTrials.gov. SEC refuses requests whose User-Agent names no contact;
OpenAlex and ClinicalTrials.gov use it only if given.

It is read from CONTACT_EMAIL in .env (git-ignored), so no address is
written in the code or pushed to GitHub. Standard library only (python-dotenv
is used when installed), like the fetch scripts that import it."""
import os
from pathlib import Path
from typing import Optional

_ENV = Path(__file__).resolve().parent.parent / ".env"

MISSING = ("CONTACT_EMAIL is not set. SEC asks every program that downloads its "
           "data to name a contact address. Add this line to .env (it is "
           "git-ignored and never leaves your machine):\n"
           "  CONTACT_EMAIL=you@example.com")


def contact_email() -> Optional[str]:
    """CONTACT_EMAIL from the environment or .env, or None."""
    try:
        from dotenv import load_dotenv
        load_dotenv(_ENV)
    except ImportError:
        pass
    value = (os.getenv("CONTACT_EMAIL") or "").strip()
    return value or None


def user_agent(label: str, contact: Optional[str]) -> str:
    """'label (contact)', or just the label when there is no contact."""
    return f"{label} ({contact})" if contact else label
