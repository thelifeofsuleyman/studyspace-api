import os
from pathlib import Path
from secrets import token_urlsafe

USERS = ("alice", "bob")
ENV_FILE = Path(".studyspace.env")


def key_variable(user: str) -> str:
    return f"STUDYSPACE_{user.upper()}_KEY"


def main():
    try:
        fd = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"Using existing credentials in {ENV_FILE}")
        return

    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
        for user in USERS:
            file.write(f"{key_variable(user)}={token_urlsafe(32)}\n")
    print(f"Created {ENV_FILE} with local API keys for Alice and Bob")


if __name__ == "__main__":
    main()
