"""Screen the Git index before committing. Never print matched private text."""

import re
import subprocess
import sys
from pathlib import Path, PurePosixPath


def git(*args):
    return subprocess.check_output(["git", *args])


def files(*args):
    return set(filter(None, git("ls-files", "-z", *args).decode().split("\0")))


def sensitive(data):
    # Omit only the two literal dummy identifiers used in parser tests.
    data = data.replace(b"DE" + b"0" * 20, b"").replace(b"XA" + b"1234567890" * 2 + b"1234", b"")
    return b"\0" in data or bool(re.search(
        rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[a-zA-Z0-9]{28,}|"
        rb"github_pat_[a-zA-Z0-9_]{40,}|sk-[a-zA-Z0-9_-]{32,}|"
        rb"(?i:[A-Z]:[\\/]+Users[\\/]|/(?:home|Users)/[\w.-]+/)|"
        rb"\b[A-Z]{2}\d{2}\d{14,30}\b", data
    ))


def main():
    local = sys.argv[1:] == ["--local"]
    tracked = files()
    if local:
        tracked.update(files("--others", "--exclude-standard"))
    blocked = files("--cached", "--ignored", "--exclude-standard")
    for path in tracked:
        p = PurePosixPath(path)
        if p.suffix.lower() in {".csv", ".xml"} and path not in {
            "backend/tests/fixtures/camt.xml", "backend/tests/fixtures/paypal.csv",
            "backend/tests/fixtures/revolut.csv",
        }:
            blocked.add(path)
        if path not in blocked and sensitive(Path(path).read_bytes() if local else git("show", ":" + path)):
            blocked.add(path)
    if "backend/app/private_rules.py" not in tracked:
        raise SystemExit("Missing required source file backend/app/private_rules.py")
    if blocked:
        if local:
            print(*sorted(blocked), sep="\n")
        raise SystemExit(f"Review {len(blocked)} flagged file(s) locally before publishing.")
    print(f"Checked {len(tracked)} files. Review staged changes manually as well.")


if __name__ == "__main__":
    main()
