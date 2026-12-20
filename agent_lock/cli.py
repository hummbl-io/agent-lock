"""agent-lock CLI: produce and verify hash-addressed lockfiles.

python -m agent_lock produce <config.json> [-o lock.json] [--generated-by X]
python -m agent_lock verify <lockfile.json>
python -m agent_lock hash <config.json>
python -m agent_lock drift <lockfile.json> <config.json> [--registry URL_OR_PATH]
"""

import argparse
import json
import sys
import tempfile
from http.client import HTTPException
from pathlib import Path

from ._json import decode_object
from .core import config_sha256, produce, verify


def _load(path: str) -> dict:
    return decode_object(Path(path).read_text(encoding="utf-8"))


def _write_lockfile(path: Path, text: str) -> None:
    """Publish a complete file in one replacement, without following output links."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("expected a regular output file")
    pending = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".agent-lock-",
            delete=False,
        ) as temp:
            pending = Path(temp.name)
            temp.write(text)
        pending.replace(path)
    except BaseException:
        if pending is not None:
            pending.unlink(missing_ok=True)
        raise


def cmd_produce(args) -> int:
    doc = produce(
        _load(args.config), generated_by=args.generated_by, environment=args.environment
    )
    text = json.dumps(doc, indent=2) + "\n"
    if args.out:
        _write_lockfile(Path(args.out), text)
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_verify(args) -> int:
    doc = _load(args.lockfile)
    ok = verify(doc)
    print(f"{'VERIFIED' if ok else 'MISMATCH'}: {args.lockfile}")
    return 0 if ok else 1


def cmd_hash(args) -> int:
    print(config_sha256(_load(args.config)))
    return 0


def cmd_drift(args) -> int:
    from .drift import drift

    lock = _load(args.lockfile)
    live = _load(args.config)
    resolver = None
    # Never load an external registry for an inconsistent baseline.
    if args.registry and verify(lock):
        from .registry import FileRegistry, UrlRegistry

        registry = (
            UrlRegistry
            if args.registry.lower().startswith(("https:", "http:", "file:"))
            else FileRegistry
        )
        resolver = registry.load(args.registry)
    findings = drift(lock, live, resolver)
    if not findings:
        print("NO DRIFT")
        return 0
    for f in findings:
        print(f"DRIFT: {f}")
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agent-lock", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("produce", help="produce a lockfile from a resolved config")
    p.add_argument("config")
    p.add_argument("-o", "--out")
    p.add_argument("--generated-by", default="agent-lock")
    p.add_argument("--environment")
    p.set_defaults(fn=cmd_produce)

    v = sub.add_parser("verify", help="verify provenance.config_sha256")
    v.add_argument("lockfile")
    v.set_defaults(fn=cmd_verify)

    h = sub.add_parser("hash", help="print config_sha256 for a config")
    h.add_argument("config")
    h.set_defaults(fn=cmd_hash)

    d = sub.add_parser(
        "drift", help="report drift between a lockfile and a live config"
    )
    d.add_argument("lockfile")
    d.add_argument("config")
    d.add_argument(
        "--registry", help="URL/path to a registry for resolving tool schemas"
    )
    d.set_defaults(fn=cmd_drift)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except (OSError, HTTPException):
        print("Could not read or write a file or load the registry.", file=sys.stderr)
    except (ValueError, RecursionError):
        print("Invalid JSON input, registry, or lockfile destination.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
