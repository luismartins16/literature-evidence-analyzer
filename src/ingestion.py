from pathlib import Path
from .utils import atomic_bytes, digest


def discover(folder: str, recursive: bool = False):
    root = Path(folder).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError('Provide an existing absolute directory accessible to the Python server.')
    paths = root.rglob('*') if recursive else root.iterdir()
    resolved = root.resolve()
    return sorted(p.resolve() for p in paths if p.is_file() and p.suffix.lower() == '.pdf'
                  and not p.is_symlink() and p.resolve().is_relative_to(resolved))


def store_upload(root: Path, filename: str, content: bytes, extension: str = '.pdf'):
    if len(content) > 100 * 1024 * 1024:
        raise ValueError('File exceeds the 100 MB local upload limit.')
    name = Path(filename.replace('\\', '/')).name
    if Path(name).suffix.lower() != extension:
        raise ValueError(f'Expected {extension} file.')
    # User filenames never become paths, including browser directory upload names.
    target = root / (digest(content) + extension)
    if target.exists() and digest(target.read_bytes()) != digest(content):
        raise ValueError('Stored copy checksum mismatch. Restore or remove the changed managed copy before reuploading.')
    if not target.exists():
        atomic_bytes(target, content)
    return target, name, digest(content)
