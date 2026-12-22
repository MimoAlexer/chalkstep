"""Build the pure-Python Chalkstep wheel with the standard library."""
from __future__ import annotations

import argparse
from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from chalkstep import __version__
from .portable import ROOT, runtime_files

_DIST = f"chalkstep-{__version__}"
_INFO = _DIST + ".dist-info"
FILENAME = _DIST + "-py3-none-any.whl"


def entries() -> dict[str, bytes]:
    """The wheel consists of the runtime package and generated metadata."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if project["name"] != "chalkstep" or project["scripts"] != {"chalkstep": "chalkstep.__main__:main"}:
        raise ValueError("the wheel builder is specific to the Chalkstep package")
    metadata = (
        "Metadata-Version: 2.1\n"
        f"Name: {project['name']}\n"
        f"Version: {__version__}\n"
        f"Summary: {project['description']}\n"
        f"Requires-Python: {project['requires-python']}\n\n"
    )
    files = runtime_files()
    files[f"{_INFO}/METADATA"] = metadata.encode("utf-8")
    files[f"{_INFO}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: chalkstep\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    files[f"{_INFO}/entry_points.txt"] = (
        f"[console_scripts]\nchalkstep = {project['scripts']['chalkstep']}\n".encode("utf-8")
    )
    rows = StringIO(newline="")
    writer = csv.writer(rows, lineterminator="\n")
    for name, data in files.items():
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode("ascii")
        writer.writerow((name, "sha256=" + digest, len(data)))
    record = f"{_INFO}/RECORD"
    writer.writerow((record, "", ""))
    files[record] = rows.getvalue().encode("utf-8")
    return files


def wheel_bytes() -> bytes:
    files = entries()
    data = BytesIO()
    with ZipFile(data, "w") as output:
        for path, raw in files.items():
            info = ZipInfo(path, (2000, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            output.writestr(info, raw, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(data) as artifact:
        if artifact.namelist() != list(files) or any(artifact.read(k) != v for k, v in files.items()):
            raise RuntimeError("wheel contents differ from the source")
    return data.getvalue()


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None) -> str:
    """PEP 517 hook. It needs no build dependencies or network access."""
    output = Path(wheel_directory) / FILENAME
    data = wheel_bytes()
    with output.open("xb") as stream:
        stream.write(data)
    if output.read_bytes() != data:
        raise RuntimeError("written wheel differs from the verified bytes")
    return output.name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="folder for the new wheel")
    args = parser.parse_args()
    try:
        args.directory.mkdir(exist_ok=True, parents=True)
        path = args.directory / build_wheel(args.directory)
        data = path.read_bytes()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Built {path} ({len(data)} bytes)")
    print(sha256(data).hexdigest(), path.name)


if __name__ == "__main__":
    main()
