"""Offline inventory of local weights. Never load a model or contact the Hub."""

import os
import signal
import sys
from pathlib import Path


def hub_cache():
    cache = Path(os.getenv("XDG_CACHE_HOME", "~/.cache")).expanduser()
    home = Path(os.getenv("HF_HOME", cache / "huggingface"))
    return Path(os.getenv("HF_HUB_CACHE") or os.getenv("HUGGINGFACE_HUB_CACHE") or home / "hub").expanduser()


def revision(folder):
    try:
        with (folder / "REVISION").open() as f:
            pin = f.readline().strip()
    except FileNotFoundError:
        return "unknown"
    return pin.split("@")[-1].split(":")[0][:12] or "unknown"


def entries(root, mlx, gguf, vlm, speech):
    for kind, folder, pattern in (("MLX", mlx, "*.safetensors"), ("MLX-VLM", vlm, "*.safetensors"),
                                  ("GGUF", gguf, "*.gguf"), ("Whisper", speech, "*.bin")):
        for path in sorted(folder.glob("*")):
            if path.is_dir() and any(path.glob(pattern)):
                yield kind, path.name, revision(path), path
        for path in sorted(folder.glob(pattern)):
            yield kind, path.name, revision(folder), path

    for hub in dict.fromkeys([(root / "huggingface/hub").resolve(), hub_cache().resolve()]):
        for snap in sorted(hub.glob("models--*/snapshots/*")):
            if snap.is_dir():
                name = snap.parent.parent.name[8:].replace("--", "/")
                yield "HF", name, snap.name[:12], snap
        # Both per-repository and shared blob layouts exist. Some blobs lack a snapshot.
        for blobs in [hub / "blobs", *sorted(hub.glob("models--*/blobs"))]:
            if blobs.is_dir():
                yield "HF", "Other cached blobs", "unknown", blobs


def inventory(*paths):
    seen = set()
    for kind, name, rev, path in entries(*paths):
        size = 0
        for file in path.rglob("*") if path.is_dir() else [path]:
            if file.is_symlink() and not file.exists():
                print(f"warning: broken link: {file}", file=sys.stderr)
                continue
            if not file.is_file() or file.suffix in (".lock", ".refs"):
                continue
            stat = file.stat()
            key = stat.st_dev, stat.st_ino
            if key not in seen:
                seen.add(key)
                size += stat.st_size
        if size:
            yield kind, name, rev, size, path


if __name__ == "__main__":
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    rows = list(inventory(*map(Path, sys.argv[1:])))
    width = max([len(row[1]) for row in rows] + [5])
    print(f"{'Store':8}  {'Model':{width}}  {'Revision':12}  {'GiB':>7}  Path")
    for kind, name, rev, size, path in rows:
        print(f"{kind:8}  {name:{width}}  {rev:12}  {size / 2**30:7.3f}  {path}")
    print(f"Total: {sum(row[3] for row in rows) / 2**30:.3f} GiB (shared files counted once)")
