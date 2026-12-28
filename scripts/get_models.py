"""Downloads the speech models into models/ (about 240 MB) and checks every file.

Run once after installing the requirements:  python scripts/get_models.py
Models that are already there are skipped.
"""

import hashlib
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"

# Folder name, address, and the checksum published by the people who made the download.
MODELS = (
    ("vosk-model-small-en-us-0.15",
     "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
     "md5:09ab50ccd62b674cbaa231b825f9c1cb"),
    ("sherpa-onnx-moonshine-base-en-quantized-2026-02-27",
     f"{RELEASES}/asr-models/sherpa-onnx-moonshine-base-en-quantized-2026-02-27.tar.bz2",
     "sha256:43232c1d13013d37317163baec3135bd771a186a4356f28c889bab453bb0e891"),
    ("sherpa-onnx-supertonic-tts-int8-2026-03-06",
     f"{RELEASES}/tts-models/sherpa-onnx-supertonic-tts-int8-2026-03-06.tar.bz2",
     "sha256:8c74359f63edd5045d47747f65331f0f6dbcbc91d7e898dd756d631295fe3259"),
)


def download(url: str, file: Path, checksum: str) -> None:
    """Save the address to a file; raise an error if it is not exactly the expected one."""
    algorithm, _, expected = checksum.partition(":")
    actual, done = hashlib.new(algorithm), 0
    with urllib.request.urlopen(url, timeout=60) as response, file.open("wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        while block := response.read(1 << 18):
            out.write(block)
            actual.update(block)
            done += len(block)
            print(f"\r  {done / 1e6:.0f} of {total / 1e6:.0f} MB", end="", flush=True)
    print()
    if actual.hexdigest() != expected:
        raise ValueError("the download is damaged or was changed, please try again")


def unpack(file: Path, folder: Path) -> None:
    if file.suffix == ".zip":
        with zipfile.ZipFile(file) as archive:
            archive.extractall(folder)
    else:
        with tarfile.open(file) as archive:
            archive.extractall(folder, filter="data")  # refuses files outside the folder


def main() -> int:
    MODELS_DIR.mkdir(exist_ok=True)
    failed = 0
    for name, url, checksum in MODELS:
        if (MODELS_DIR / name).is_dir():
            print(f"{name}: already there")
            continue
        print(f"{name}: downloading")
        file = MODELS_DIR / url.rpartition("/")[2]
        try:
            download(url, file, checksum)
            unpack(file, MODELS_DIR)
        except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
            print(f"  failed: {exc}")
            failed += 1
        finally:
            file.unlink(missing_ok=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
