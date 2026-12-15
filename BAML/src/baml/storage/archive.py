"""Stream into a fresh directory without extracting ZIP permissions or links."""
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
import stat
from zipfile import ZipFile

from .path_guard import check_path
from .vault import walk

MAX_FILES = 50000
MAX_BYTES = 16 * 1024**3
BLOCK = 1024**2


def digest(stream, progress, output=None, limit=None):
    hasher = sha256()
    total = 0
    while block := stream.read(BLOCK):
        total += len(block)
        if limit is not None and total > limit:
            raise ValueError("文件大小异常 / Size changed")
        if output is not None:
            output.write(block)
        hasher.update(block)
        progress(len(block))
    if limit is not None and total != limit:
        raise ValueError("文件大小异常 / Size changed")
    return hasher.hexdigest(), total


def member(info):
    raw = info.orig_filename
    if not info.flag_bits & 0x800:
        encoded = raw.encode("cp437")
        for encoding in ("utf-8", "gb18030"):
            try:
                raw = encoded.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
    name = raw.replace("\\", "/")
    parts = name.removesuffix("/").split("/")
    kind = stat.S_IFMT(info.external_attr >> 16)
    if (any(not p or p in (".", "..") or ":" in p or "\0" in p for p in parts)
            or kind not in (0, stat.S_IFREG, stat.S_IFDIR)
            or info.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or info.flag_bits & 1):
        raise ValueError(f"不安全的 ZIP 条目 / Unsafe ZIP entry: {raw!r}")
    return Path(*parts), name.endswith("/")


def entries(source, archive, dest):
    if archive is None:
        for path in walk(source):
            yield path.relative_to(source), path, path.stat().st_size
        return
    if len(archive.filelist) > MAX_FILES:
        raise ValueError("ZIP 条目过多 / Too many ZIP entries")
    files = []
    for info in archive.infolist():
        relative, directory = member(info)
        check_path(dest / relative)
        if not directory:
            files.append((relative, info, info.file_size))
    unwrap = all(len(rel.parts) > 1 and rel.parts[0].casefold() == source.stem.casefold()
                 for rel, _, _ in files)
    for rel, info, size in files:
        yield Path(*rel.parts[1:]) if unwrap else rel, info, size


def copy_package(vault, source, dest, progress):
    vault.source(source)
    hashes, seen, total = {}, set(), 0
    vault.guard(dest).mkdir()
    with (nullcontext() if source.is_dir() else ZipFile(source)) as archive:
        for relative, item, size in entries(source, archive, dest):
            target = vault.guard(dest / relative)
            if not target.resolve().is_relative_to(dest.resolve()) or relative in seen:
                raise ValueError(f"路径重复或越界 / Invalid entry: {relative}")
            seen.add(relative)
            total += size
            if len(seen) > MAX_FILES or total > MAX_BYTES:
                raise ValueError("超出导入限制 / Import limit exceeded")
            target.parent.mkdir(parents=True, exist_ok=True)
            if archive is None:
                check_path(item)
            with (archive.open(item) if archive else item.open("rb")) as src:
                with vault.guard(target).open("xb") as dst:
                    hashes[relative.as_posix()] = digest(src, progress, dst, size)[0]
    if not hashes:
        raise ValueError("没有可导入的文件 / Empty package")
    return hashes, total
