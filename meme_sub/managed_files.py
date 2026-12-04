"""Paths and safe cleanup for tool-managed downloads and backups."""
import hashlib
import os
import shutil

MANAGED_DIR = ".meme_sub_files"


def managed_dir(work_dir: str) -> str:
    root = os.path.abspath(work_dir)
    target = os.path.join(root, MANAGED_DIR)
    if os.path.realpath(target) != target or os.path.islink(target):
        raise ValueError("Thư mục quản lý không được là liên kết")
    return target


def download_dir(work_dir: str) -> str:
    target = os.path.join(managed_dir(work_dir), "downloads")
    if os.path.realpath(target) != os.path.abspath(target):
        raise ValueError("Thư mục tải không được là liên kết")
    os.makedirs(target, exist_ok=True)
    return target


def backup_path(path: str) -> str:
    source = os.path.abspath(path)
    parent = os.path.dirname(source)
    if os.path.basename(parent) == "downloads" and os.path.basename(os.path.dirname(parent)) == MANAGED_DIR:
        parent = os.path.dirname(os.path.dirname(parent))
    key = hashlib.sha256(os.path.normcase(source).encode("utf-8")).hexdigest()[:16]
    target = os.path.join(managed_dir(parent), "backups")
    if os.path.realpath(target) != os.path.abspath(target):
        raise ValueError("Thư mục sao lưu không được là liên kết")
    os.makedirs(target, exist_ok=True)
    return os.path.join(target, key + "_" + os.path.basename(source) + ".bak")


def existing_backup(path: str) -> str:
    target = backup_path(path)
    return target if os.path.isfile(target) else path + ".bak"


def clear_managed_files(work_dir: str) -> dict:
    target = managed_dir(work_dir)
    if os.path.isdir(target):
        # Refuse junctions and symlinks rather than following user-controlled paths.
        for root, dirs, files in os.walk(target, followlinks=False):
            for name in dirs + files:
                p = os.path.join(root, name)
                if os.path.islink(p) or os.path.realpath(p) != os.path.abspath(p):
                    raise ValueError("Không xóa thư mục chứa liên kết")
        shutil.rmtree(target)
    return {"deleted": True, "path": target}
