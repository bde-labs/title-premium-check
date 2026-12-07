import sys
from typing import List

from .checks import evaluate
from .model import MAX_BYTES, InputError, load_worksheet

USAGE = "error: expected one or more worksheet files"


def read(path: str) -> bytes:
    try:
        with open(path, "rb") as fh:
            data: bytes = fh.read(MAX_BYTES + 1)
    except OSError:
        raise InputError("cannot read file")
    return data


def main(argv: List[str]) -> int:
    if not argv or any(a == "" or a.startswith("--") for a in argv):
        sys.stderr.write(USAGE + chr(10))
        return 2
    lines: List[str] = []
    errors = warnings = 0
    for name in argv:
        try:
            findings = evaluate(load_worksheet(read(name)))
        except InputError as exc:
            sys.stderr.write("error: %s: %s" % (name, exc) + chr(10))
            return 2
        for f in findings:
            lines.append(f.line(name))
            errors += f.severity == "error"
            warnings += f.severity == "warn"
    lines.append("files: %d, errors: %d, warnings: %d" % (len(argv), errors, warnings))
    sys.stdout.write("".join(x + chr(10) for x in lines))
    return 1 if errors else 0


def main_cli() -> int:
    """Console-script entry point: run main() on the process arguments."""
    return main(sys.argv[1:])
