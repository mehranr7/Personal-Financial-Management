"""Provision the existing Android debug workflow from a Windows user profile."""
import json
import os
import subprocess
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

SECRET = "LEDGERLY_ANDROID_DEBUG_KEYSTORE"
ALIAS = b"androiddebugkey"
# Standard Android debug signing contract. Protect the file itself.
PASSWORD = b"android"


def keystore(path):
    if not path.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Ledgerly Android Debug")])
        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=365 * 35))
            .sign(key, hashes.SHA256())
        )
        data = pkcs12.serialize_key_and_certificates(
            ALIAS, key, cert, None, serialization.BestAvailableEncryption(PASSWORD)
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(data)
    data = path.read_bytes()
    store = pkcs12.load_pkcs12(data, PASSWORD)
    if not store.key or not store.cert or store.cert.friendly_name != ALIAS:
        raise SystemExit("Unexpected keystore. No changes made to GitHub.")
    return data


def main():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    repo = subprocess.check_output(
        ["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"], text=True
    ).strip()
    if not repo or repo.count("/") != 1:
        raise SystemExit("Check your GitHub repository.")
    args = ["--repo", repo]
    existing = json.loads(subprocess.check_output(["gh", "secret", "list", *args, "--json", "name"]))
    if any(entry["name"] == SECRET for entry in existing):
        raise SystemExit("Signing secret already exists. Nothing changed.")
    path = (Path(os.environ["LOCALAPPDATA"]) / "Ledgerly" / "signing" / "debug.keystore").resolve()
    if path.is_relative_to(root):
        raise SystemExit("Signing key must be stored outside the project.")
    data = keystore(path)
    print(f"Keep a private backup of {path}")
    if input(f"Set {SECRET} in {repo}? Type YES to continue: ").strip() != "YES":
        raise SystemExit("Local key retained. Nothing uploaded.")
    subprocess.run(["gh", "secret", "set", SECRET, *args], input=b64encode(data), check=True)
    print("Signing secret saved. Start a new Ledgerly Companion workflow run.")


if __name__ == "__main__":
    main()
