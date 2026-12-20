#!/usr/bin/env python3
"""Safely prepare, inventory, deduplicate, and checkpoint literature batches."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import stat
import sys
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterable


SUPPORTED_DOCUMENTS = {".pdf", ".docx", ".txt", ".md"}
NESTED_ARCHIVES = {".zip", ".tar", ".gz", ".tgz", ".7z", ".rar"}
MODE_NAMES = {
    "1": "纯全文翻译",
    "2": "全文翻译＋整体讲解",
    "3": "中英逐段对照",
    "4": "分节翻译＋分节讲解",
}
STATUS_LABELS = {
    "pending": "待处理",
    "completed": "已完成",
    "duplicate": "重复文件",
    "unreadable": "无法读取",
    "unsupported": "格式不支持",
    "failed": "处理失败",
    "needs_user_input": "需要用户补充文件",
}
PRESERVED_ON_RESUME = {"已完成"}
MAX_MEMBERS = 10000
MAX_EXTRACTED_BYTES = 2 * 1024 * 1024 * 1024


class ArchiveSafetyError(ValueError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def safe_relative_name(raw_name: str) -> Path:
    normalized = raw_name.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or not pure.parts:
        raise ArchiveSafetyError(f"unsafe absolute or empty archive path: {raw_name!r}")
    if any(part in {"", ".", ".."} for part in pure.parts):
        raise ArchiveSafetyError(f"unsafe archive path traversal: {raw_name!r}")
    if ":" in pure.parts[0]:
        raise ArchiveSafetyError(f"unsafe drive-qualified archive path: {raw_name!r}")
    return Path(*pure.parts)


def safe_extract_zip(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as source:
        members = source.infolist()
        if len(members) > MAX_MEMBERS:
            raise ArchiveSafetyError("archive has too many members")
        total_size = sum(member.file_size for member in members)
        if total_size > MAX_EXTRACTED_BYTES:
            raise ArchiveSafetyError("archive expands beyond the safety limit")
        checked = []
        for member in members:
            relative = safe_relative_name(member.filename)
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ArchiveSafetyError(f"archive contains a symbolic link: {member.filename}")
            checked.append((member, relative))
        for member, relative in checked:
            target = destination / relative
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(member) as input_handle, target.open("xb") as output_handle:
                shutil.copyfileobj(input_handle, output_handle)


def safe_extract_tar(archive: Path, destination: Path) -> None:
    with tarfile.open(archive, "r:*") as source:
        members = source.getmembers()
        if len(members) > MAX_MEMBERS:
            raise ArchiveSafetyError("archive has too many members")
        total_size = sum(member.size for member in members if member.isfile())
        if total_size > MAX_EXTRACTED_BYTES:
            raise ArchiveSafetyError("archive expands beyond the safety limit")
        checked = []
        for member in members:
            relative = safe_relative_name(member.name)
            if not (member.isfile() or member.isdir()):
                raise ArchiveSafetyError(f"archive contains a link or special entry: {member.name}")
            checked.append((member, relative))
        for member, relative in checked:
            target = destination / relative
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = source.extractfile(member)
            if extracted is None:
                raise tarfile.ExtractError(f"cannot extract {member.name}")
            with extracted, target.open("xb") as output_handle:
                shutil.copyfileobj(extracted, output_handle)


def is_supported_archive(path: Path) -> bool:
    lower = path.name.lower()
    return lower.endswith((".zip", ".tar", ".tar.gz", ".tgz"))


def is_nested_archive(path: Path) -> bool:
    lower = path.name.lower()
    return lower.endswith((".zip", ".tar", ".tar.gz", ".tgz", ".7z", ".rar"))


def unique_root(parent: Path, desired: str) -> Path:
    candidate = parent / desired
    counter = 2
    while candidate.exists():
        candidate = parent / f"{desired}_{counter}"
        counter += 1
    return candidate


def copy_tree_without_overwrite(source: Path, destination: Path) -> None:
    if source.is_symlink():
        raise ArchiveSafetyError(f"symbolic-link input is not accepted: {source}")
    if source.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        return
    destination.mkdir(parents=True, exist_ok=False)
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        target = destination / relative
        if path.is_symlink():
            continue
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def prepare_input(path: Path, sources_dir: Path) -> tuple[Path | None, str | None]:
    root_name = path.name
    if path.is_file() and is_supported_archive(path):
        for suffix in (".tar.gz", ".zip", ".tar", ".tgz"):
            if root_name.lower().endswith(suffix):
                root_name = root_name[: -len(suffix)]
                break
        destination = unique_root(sources_dir, root_name or "archive")
        destination.mkdir(parents=True)
        try:
            if zipfile.is_zipfile(path):
                safe_extract_zip(path, destination)
            elif tarfile.is_tarfile(path):
                safe_extract_tar(path, destination)
            else:
                raise tarfile.ReadError("archive format could not be recognized")
        except Exception:
            shutil.rmtree(destination, ignore_errors=True)
            raise
        return destination, None
    destination = unique_root(sources_dir, path.stem if path.is_file() else path.name)
    if path.is_file():
        destination.mkdir(parents=True)
        copy_tree_without_overwrite(path, destination / path.name)
    else:
        copy_tree_without_overwrite(path, destination)
    return destination, None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_document(path: Path) -> tuple[str, str, bool | None]:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_DOCUMENTS:
        if is_nested_archive(path):
            return STATUS_LABELS["needs_user_input"], "检测到嵌套压缩包，请单独提交或重新打包", None
        return STATUS_LABELS["unsupported"], f"不支持的文件格式：{suffix or '无扩展名'}", None
    try:
        if path.stat().st_size == 0:
            return STATUS_LABELS["unreadable"], "文件为空", None
        if suffix == ".pdf":
            with path.open("rb") as handle:
                header = handle.read(8)
                sample = header + handle.read(1024 * 1024)
            if not header.startswith(b"%PDF-"):
                return STATUS_LABELS["unreadable"], "PDF文件头无效", None
            if b"/Encrypt" in sample:
                return STATUS_LABELS["needs_user_input"], "PDF可能已加密，需要未加密版本", None
            return STATUS_LABELS["pending"], "", None
        if suffix == ".docx":
            if not zipfile.is_zipfile(path):
                return STATUS_LABELS["unreadable"], "DOCX容器无效", None
            with zipfile.ZipFile(path) as source:
                if "word/document.xml" not in source.namelist():
                    return STATUS_LABELS["unreadable"], "DOCX缺少正文XML", None
            return STATUS_LABELS["pending"], "", False
        data = path.read_bytes()
        for encoding in ("utf-8-sig", "utf-16", "gb18030"):
            try:
                data.decode(encoding)
                return STATUS_LABELS["pending"], "", False
            except UnicodeDecodeError:
                continue
        return STATUS_LABELS["unreadable"], "文本编码无法识别", None
    except (OSError, zipfile.BadZipFile) as exc:
        return STATUS_LABELS["unreadable"], str(exc), None


def previous_by_hash(manifest_path: Path) -> dict[str, dict]:
    if not manifest_path.exists():
        return {}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        item.get("sha256", ""): item
        for item in payload.get("items", [])
        if item.get("sha256")
    }


def discover_documents(sources_dir: Path, manifest_path: Path, default_mode: str | None) -> list[dict]:
    old = previous_by_hash(manifest_path)
    seen: dict[str, int] = {}
    items: list[dict] = []
    paths = sorted(path for path in sources_dir.rglob("*") if path.is_file())
    for path in paths:
        relative = path.relative_to(sources_dir).as_posix()
        status, reason, ocr_required = validate_document(path)
        try:
            digest = sha256_file(path)
        except OSError as exc:
            digest = ""
            status, reason = STATUS_LABELS["unreadable"], str(exc)
        item_id = len(items) + 1
        duplicate_of = None
        if digest and digest in seen:
            duplicate_of = seen[digest]
            status = STATUS_LABELS["duplicate"]
            reason = f"内容与第{duplicate_of}项完全相同"
        elif digest:
            seen[digest] = item_id
        old_item = old.get(digest, {})
        output = ""
        if (
            not duplicate_of
            and old_item.get("status") in PRESERVED_ON_RESUME
            and old_item.get("output")
            and (manifest_path.parent / old_item["output"]).exists()
        ):
            status = old_item["status"]
            reason = old_item.get("reason", "")
            output = old_item["output"]
        item = {
            "id": item_id,
            "relative_path": relative,
            "file_type": path.suffix.lower().lstrip(".") or "unknown",
            "sha256": digest,
            "duplicate_of": duplicate_of,
            "readable": status in {STATUS_LABELS["pending"], STATUS_LABELS["completed"]},
            "ocr_required": ocr_required,
            "selected_mode": default_mode or old_item.get("selected_mode"),
            "status": status,
            "output": output,
            "reason": reason,
            "updated_at": utc_now(),
        }
        items.append(item)
    return items


def write_csv(path: Path, items: Iterable[dict]) -> None:
    fields = [
        "id", "relative_path", "file_type", "sha256", "duplicate_of",
        "readable", "ocr_required", "selected_mode", "status", "output", "reason",
    ]
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(items)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def save_manifest(path: Path, payload: dict) -> None:
    payload["updated_at"] = utc_now()
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    write_csv(path.with_suffix(".csv"), payload["items"])


def command_prepare(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).expanduser().resolve()
    sources_dir = work_dir / "sources"
    resolved_inputs = [Path(raw).expanduser().resolve() for raw in args.input]
    for source in resolved_inputs:
        if source == sources_dir or sources_dir in source.parents:
            raise SystemExit("input cannot be the managed sources directory or one of its children")
    if sources_dir.exists():
        shutil.rmtree(sources_dir)
    sources_dir.mkdir(parents=True, exist_ok=True)
    errors = []
    for source in resolved_inputs:
        if not source.exists():
            errors.append({"input": str(source), "reason": "输入路径不存在"})
            continue
        try:
            prepare_input(source, sources_dir)
        except (OSError, ArchiveSafetyError, zipfile.BadZipFile, tarfile.TarError) as exc:
            errors.append({"input": str(source), "reason": str(exc)})
    manifest_path = work_dir / "batch_manifest.json"
    items = discover_documents(sources_dir, manifest_path, args.default_mode)
    payload = {
        "schema_version": 1,
        "created_at": utc_now(),
        "work_dir": str(work_dir),
        "sources_dir": "sources",
        "translated_dir": "translated",
        "default_mode": args.default_mode,
        "input_errors": errors,
        "items": items,
    }
    save_manifest(manifest_path, payload)
    counts: dict[str, int] = {}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    print(json.dumps({
        "manifest": str(manifest_path),
        "documents": len(items),
        "status_counts": counts,
        "input_errors": errors,
    }, ensure_ascii=False, indent=2))
    return 0 if items else 2


def command_mark(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest).expanduser().resolve()
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    item = next((entry for entry in payload["items"] if entry["id"] == args.id), None)
    if item is None:
        raise SystemExit(f"manifest has no item id {args.id}")
    if item.get("duplicate_of") and args.status == "completed":
        raise SystemExit("a duplicate item cannot be marked completed; update its canonical item")
    if args.mode is not None:
        item["selected_mode"] = args.mode
    if args.output is not None:
        output_path = safe_relative_name(args.output)
        item["output"] = output_path.as_posix()
    if args.status == "completed":
        if not item.get("selected_mode"):
            raise SystemExit("completed items require a selected translation mode")
        if not item.get("output"):
            raise SystemExit("completed items require --output")
        completed_output = manifest_path.parent / item["output"]
        if not completed_output.is_file():
            raise SystemExit(f"completed output does not exist: {completed_output}")
    item["status"] = STATUS_LABELS[args.status]
    if args.reason is not None:
        item["reason"] = args.reason
    item["updated_at"] = utc_now()
    save_manifest(manifest_path, payload)
    print(json.dumps(item, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="safely stage and inventory inputs")
    prepare.add_argument("--input", action="append", required=True, help="file, folder, or archive; repeatable")
    prepare.add_argument("--work-dir", required=True, help="batch working directory")
    prepare.add_argument("--default-mode", choices=MODE_NAMES, help="optional batch mode number")
    prepare.set_defaults(func=command_prepare)

    mark = subparsers.add_parser("mark", help="update one manifest checkpoint")
    mark.add_argument("--manifest", required=True)
    mark.add_argument("--id", required=True, type=int)
    mark.add_argument("--status", required=True, choices=tuple(STATUS_LABELS))
    mark.add_argument("--output")
    mark.add_argument("--reason")
    mark.add_argument("--mode", choices=MODE_NAMES)
    mark.set_defaults(func=command_mark)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
