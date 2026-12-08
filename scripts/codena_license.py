#!/usr/bin/env python3
"""Lizenzdateien für Codena erzeugen und prüfen (docs/DEPLOYMENT.md, Abschnitt 19).

    python3 scripts/codena_license.py keygen
    python3 scripts/codena_license.py issue --customer "Kunde AG" --until 2027-01-31 --out kunde.lic
    python3 scripts/codena_license.py show kunde.lic

Der private Schlüssel liegt außerhalb des Repositorys (Standard: ~/.config/codena/license-signing-key.pem).
Wer ihn hat, kann beliebige Lizenzen ausstellen. Nur `cryptography` wird gebraucht.
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "packages" / "codena-models"))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from codena_models.licensing import TRUSTED_KEYS, LicenseError, evaluate, parse_license, sign_license  # noqa: E402

DEFAULT_KEY = Path(os.environ.get("CODENA_LICENSE_KEY", Path.home() / ".config" / "codena" / "license-signing-key.pem"))
DEFAULT_KEY_ID = "codena-2026-12"


def _inside_repo(path: Path) -> bool:
    try:
        path.resolve().relative_to(REPO)
        return True
    except ValueError:
        return False


def _load_key(path: Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit(f"{path} ist kein Ed25519-Schlüssel.")
    return key


def _public_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def cmd_keygen(args) -> None:
    path = Path(args.key)
    if _inside_repo(path):
        raise SystemExit("Der private Schlüssel gehört nicht ins Repository.")
    if path.exists():
        raise SystemExit(f"{path} existiert bereits; nicht überschrieben.")
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(pem)
    print(f"Privater Schlüssel: {path}")
    print("In TRUSTED_KEYS (packages/codena-models/codena_models/licensing.py) eintragen:")
    print(f'    "{args.key_id}": "{_public_b64(key)}",')


def cmd_issue(args) -> None:
    key = _load_key(Path(args.key))
    trusted = TRUSTED_KEYS.get(args.key_id)
    if trusted != _public_b64(key):
        raise SystemExit(f"Schlüssel passt nicht zu TRUSTED_KEYS[{args.key_id!r}]; die Lizenz würde abgelehnt.")
    try:
        text = sign_license(
            key,
            args.key_id,
            customer=args.customer,
            kind=args.kind,
            valid_from=date.fromisoformat(args.valid_from) if args.valid_from else None,
            valid_until=date.fromisoformat(args.until) if args.until else None,
            grace_days=args.grace_days,
        )
    except LicenseError as exc:
        raise SystemExit(str(exc))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Lizenz geschrieben: {args.out}")
    else:
        sys.stdout.write(text)
    _describe(text, sys.stderr if not args.out else sys.stdout)


def _describe(text: str, out) -> None:
    lic = parse_license(text)
    status = evaluate(text, required=True)
    print(f"Kunde:      {lic.customer}", file=out)
    print(f"Art:        {lic.kind}", file=out)
    print(f"Lizenz-ID:  {lic.license_id}", file=out)
    print(f"Gültig:     {lic.valid_from} bis {lic.valid_until or 'unbefristet'}", file=out)
    print(f"Nachfrist:  {lic.grace_days} Tage", file=out)
    print(f"Heute:      {status.state} {status.message}".rstrip(), file=out)


def cmd_show(args) -> None:
    text = Path(args.file).read_text(encoding="utf-8")
    try:
        _describe(text, sys.stdout)
    except LicenseError as exc:
        raise SystemExit(f"Ungültig: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    keygen = sub.add_parser("keygen", help="neues Schlüsselpaar erzeugen")
    keygen.add_argument("--key", default=str(DEFAULT_KEY))
    keygen.add_argument("--key-id", default=DEFAULT_KEY_ID)
    keygen.set_defaults(func=cmd_keygen)

    issue = sub.add_parser("issue", help="Lizenz ausstellen")
    issue.add_argument("--customer", required=True)
    issue.add_argument("--until", help="letzter gültiger Tag (JJJJ-MM-TT); bei --kind full optional")
    issue.add_argument("--from", dest="valid_from", help="erster gültiger Tag, Standard heute")
    issue.add_argument("--kind", choices=("trial", "full"), default="trial")
    issue.add_argument("--grace-days", type=int, default=7)
    issue.add_argument("--key", default=str(DEFAULT_KEY))
    issue.add_argument("--key-id", default=DEFAULT_KEY_ID)
    issue.add_argument("--out")
    issue.set_defaults(func=cmd_issue)

    show = sub.add_parser("show", help="Lizenzdatei prüfen und anzeigen")
    show.add_argument("file")
    show.set_defaults(func=cmd_show)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
