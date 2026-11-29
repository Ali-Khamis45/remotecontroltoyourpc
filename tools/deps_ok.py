"""Exit code 0 if everything in requirements.txt is installed at the listed
version, 1 if anything is missing or different. start.bat uses this to decide
whether it needs to install anything."""

import sys
from importlib import metadata
from pathlib import Path

for line in (Path(__file__).parent.parent / "requirements.txt").read_text().splitlines():
    line = line.split("#")[0].strip()
    if not line:
        continue
    name, _, wanted = line.partition("==")
    try:
        installed = metadata.version(name.strip())
    except metadata.PackageNotFoundError:
        sys.exit(1)
    if wanted and installed != wanted.strip():
        sys.exit(1)
