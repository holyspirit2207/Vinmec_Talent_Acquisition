"""Safe atomic ZIP packaging."""

from pathlib import Path, PurePosixPath
import zipfile


def package_directory(export_dir: Path, zip_path: Path) -> None:
    part = zip_path.with_name(zip_path.name + ".part")
    part.unlink(missing_ok=True)
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            for path in sorted(export_dir.rglob("*")):
                if path.is_file():
                    relative = path.relative_to(export_dir)
                    name = PurePosixPath(*relative.parts)
                    if name.is_absolute() or ".." in name.parts:
                        raise ValueError("unsafe ZIP member")
                    archive.write(path, name.as_posix())
        part.replace(zip_path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
