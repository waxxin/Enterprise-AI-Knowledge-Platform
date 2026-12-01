"""数据库与文件存储备份 / 恢复 / 校验。

用法（在 backend 目录下）：
    python scripts/backup.py backup  --output backups/20261112-1200
    python scripts/backup.py verify  backups/20261112-1200
    python scripts/backup.py restore backups/20261112-1200 --force

支持：
- SQLite：使用 sqlite3 在线备份 API（服务运行中也可得到一致快照）
- PostgreSQL：调用 pg_dump（custom 格式），恢复使用 pg_restore
- 本地文件存储（LOCAL_STORAGE_DIR）：打包为 files.tar.gz
- MinIO：脚本不直接备份对象存储，输出 mc mirror 命令提示（避免静默漏备）

备份目录结构：
    db.sqlite3 | db.dump
    files.tar.gz
    manifest.json      # 版本、时间、alembic revision、表行数、SHA-256

安全约定：恢复必须显式 `--force`；覆盖 SQLite 前自动保留 .bak；恢复前先校验
manifest 与文件 SHA-256，任一不符立即中止。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

MANIFEST = "manifest.json"
FORMAT_VERSION = 1
COUNT_TABLES = (
    "tenants",
    "users",
    "memberships",
    "knowledge_bases",
    "documents",
    "chunks",
    "conversations",
    "messages",
    "data_sources",
    "agent_runs",
    "audit_logs",
)


class BackupError(RuntimeError):
    """备份/恢复失败（面向运维的可读错误）。"""


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------

def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _engine_url(database_url: str):
    from sqlalchemy.engine import make_url

    url = make_url(database_url)
    return url.get_backend_name(), url


def _sqlite_path(url) -> str:
    if not url.database or url.database == ":memory:":
        raise BackupError("SQLite 内存数据库无法备份")
    return os.path.abspath(url.database)


def _pg_url(url) -> str:
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def _human_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f}{unit}"
        value /= 1024
    return f"{size}B"


def _db_counts(database_url: str) -> dict[str, int]:
    """读取核心表行数，失败的表跳过（不同版本表结构可能不同）。"""
    from sqlalchemy import create_engine, text

    counts: dict[str, int] = {}
    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            for table in COUNT_TABLES:
                try:
                    counts[table] = int(
                        conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                    )
                except Exception:  # noqa: BLE001 - 表不存在时跳过
                    continue
    finally:
        engine.dispose()
    return counts


def _alembic_revision(database_url: str) -> str:
    from sqlalchemy import create_engine, text

    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            try:
                return str(
                    conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                )
            except Exception:  # noqa: BLE001
                return ""
    finally:
        engine.dispose()


# --------------------------------------------------------------------------
# 备份
# --------------------------------------------------------------------------

def _backup_sqlite(source: str, dest: str) -> None:
    if not os.path.exists(source):
        raise BackupError(f"数据库文件不存在: {source}")
    src = sqlite3.connect(source)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _backup_postgres(database_url: str, dest: str) -> None:
    if shutil.which("pg_dump") is None:
        raise BackupError(
            "未找到 pg_dump，请在装有 PostgreSQL 客户端的机器上执行，"
            "或使用容器内备份：docker compose exec postgres pg_dump -U $POSTGRES_USER -Fc $POSTGRES_DB > db.dump"
        )
    cmd = [
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        f"--file={dest}",
        f"--dbname={database_url}",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise BackupError(f"pg_dump 失败: {result.stderr.strip()[:500]}")


def _backup_files(storage_dir: str, storage_backend: str, dest: str) -> dict:
    if storage_backend == "minio":
        raise BackupError(
            "MinIO 对象存储需单独备份，请执行：\n"
            "  mc alias set ekmp http://<minio>:9000 <access_key> <secret_key>\n"
            "  mc mirror --overwrite ekmp/<bucket> backups/minio-<日期>/\n"
            "如仅需备份数据库，可加 --skip-files"
        )
    root = os.path.abspath(storage_dir)
    files = 0
    total = 0
    with tarfile.open(dest, "w:gz") as tar:
        if os.path.isdir(root):
            for dirpath, _dirnames, filenames in os.walk(root):
                for name in filenames:
                    full = os.path.join(dirpath, name)
                    arcname = os.path.relpath(full, root)
                    tar.add(full, arcname=arcname)
                    files += 1
                    total += os.path.getsize(full)
        # 空目录也生成合法归档，恢复时结构一致
    return {"backend": storage_backend, "source": root, "files": files, "bytes": total}


def backup(
    *,
    database_url: str,
    storage_dir: str,
    storage_backend: str = "local",
    output_dir: str,
    include_files: bool = True,
) -> dict:
    """执行备份并返回 manifest。输出目录必须不存在或为空，避免覆盖旧备份。"""
    output_dir = os.path.abspath(output_dir)
    if os.path.isdir(output_dir) and os.listdir(output_dir):
        raise BackupError(f"备份目录非空，拒绝覆盖: {output_dir}")
    os.makedirs(output_dir, exist_ok=True)

    kind, url = _engine_url(database_url)
    manifest: dict = {
        "format": FORMAT_VERSION,
        "app_version": _app_version(),
        "created_at": _utcnow(),
        "database": {"kind": kind},
        "storage": {"backend": storage_backend},
        "alembic_revision": _alembic_revision(database_url),
        "counts": _db_counts(database_url),
    }

    if kind == "sqlite":
        db_file = os.path.join(output_dir, "db.sqlite3")
        _backup_sqlite(_sqlite_path(url), db_file)
        manifest["database"].update(
            {
                "file": "db.sqlite3",
                "bytes": os.path.getsize(db_file),
                "sha256": _sha256(db_file),
            }
        )
    elif kind == "postgresql":
        db_file = os.path.join(output_dir, "db.dump")
        _backup_postgres(_pg_url(url), db_file)
        manifest["database"].update(
            {
                "file": "db.dump",
                "bytes": os.path.getsize(db_file),
                "sha256": _sha256(db_file),
            }
        )
    else:
        raise BackupError(f"不支持的数据库类型: {kind}（支持 sqlite / postgresql）")

    if include_files:
        files_file = os.path.join(output_dir, "files.tar.gz")
        info = _backup_files(storage_dir, storage_backend, files_file)
        info.update(
            {
                "file": "files.tar.gz",
                "bytes": os.path.getsize(files_file),
                "sha256": _sha256(files_file),
            }
        )
        manifest["storage"].update(info)
    else:
        manifest["storage"]["skipped"] = True

    manifest_path = os.path.join(output_dir, MANIFEST)
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)

    return manifest


def _app_version() -> str:
    try:
        from app.core.config import get_settings

        return get_settings().APP_VERSION
    except Exception:  # noqa: BLE001 - 允许脱离配置运行
        return "unknown"


# --------------------------------------------------------------------------
# 校验 / 恢复
# --------------------------------------------------------------------------

def verify(backup_dir: str) -> dict:
    """校验备份完整性（manifest + 每个归档的 SHA-256）。"""
    backup_dir = os.path.abspath(backup_dir)
    manifest_path = os.path.join(backup_dir, MANIFEST)
    if not os.path.isfile(manifest_path):
        raise BackupError(f"缺少 {MANIFEST}: {backup_dir}")
    with open(manifest_path, encoding="utf-8") as handle:
        manifest = json.load(handle)
    if manifest.get("format") != FORMAT_VERSION:
        raise BackupError(f"备份格式版本不兼容: {manifest.get('format')}")

    for section in ("database", "storage"):
        info = manifest.get(section) or {}
        if info.get("skipped"):
            continue
        name = info.get("file")
        if not name:
            raise BackupError(f"manifest 缺少 {section}.file")
        path = os.path.join(backup_dir, name)
        if not os.path.isfile(path):
            raise BackupError(f"备份文件缺失: {name}")
        if info.get("sha256") and _sha256(path) != info["sha256"]:
            raise BackupError(f"备份文件校验失败（SHA-256 不匹配）: {name}")
    return manifest


def _restore_postgres(dump_file: str, database_url: str) -> None:
    if shutil.which("pg_restore") is None:
        raise BackupError(
            "未找到 pg_restore，请在装有 PostgreSQL 客户端的机器上执行，"
            "或使用容器：docker compose exec -T postgres pg_restore -U $POSTGRES_USER -d $POSTGRES_DB --clean --if-exists < db.dump"
        )
    cmd = [
        "pg_restore",
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        f"--dbname={database_url}",
        dump_file,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    # pg_restore 对“对象不存在”等非致命问题返回 1，需结合 stderr 判断
    if result.returncode != 0 and "error" in result.stderr.lower():
        raise BackupError(f"pg_restore 失败: {result.stderr.strip()[:500]}")


def _restore_files(archive: str, storage_dir: str, force: bool) -> int:
    root = os.path.abspath(storage_dir)
    if os.path.isdir(root) and os.listdir(root) and not force:
        raise BackupError(f"目标存储目录非空，如需覆盖请加 --force: {root}")
    os.makedirs(root, exist_ok=True)

    with tarfile.open(archive, "r:gz") as tar:
        # 防路径穿越（备份文件也可能被篡改）
        for member in tar.getmembers():
            target = os.path.abspath(os.path.join(root, member.name))
            if not target.startswith(root + os.sep) and target != root:
                raise BackupError(f"归档包含非法路径: {member.name}")
        try:
            tar.extractall(root, filter="data")  # Python 3.12+：仅解压数据，拒绝危险成员
        except TypeError:  # 兼容旧版本 Python
            tar.extractall(root)
    return len(os.listdir(root))


def restore(
    *,
    backup_dir: str,
    database_url: str,
    storage_dir: str,
    force: bool = False,
    include_files: bool = True,
) -> dict:
    """恢复备份。必须 force=True 才允许覆盖现有数据。"""
    if not force:
        raise BackupError("恢复会覆盖现有数据，必须显式 --force")
    manifest = verify(backup_dir)
    kind, url = _engine_url(database_url)
    if kind != manifest["database"]["kind"]:
        raise BackupError(
            f"备份数据库类型({manifest['database']['kind']})与目标({kind})不一致"
        )

    backup_dir = os.path.abspath(backup_dir)

    if kind == "sqlite":
        target = _sqlite_path(url)
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        if os.path.exists(target):
            stamp = datetime.now().strftime("%Y%m%d%H%M%S")
            shutil.copy2(target, f"{target}.pre-restore-{stamp}.bak")
            for suffix in ("-wal", "-shm"):
                if os.path.exists(target + suffix):
                    os.remove(target + suffix)
        shutil.copy2(os.path.join(backup_dir, manifest["database"]["file"]), target)
    elif kind == "postgresql":
        _restore_postgres(
            os.path.join(backup_dir, manifest["database"]["file"]), _pg_url(url)
        )
    else:
        raise BackupError(f"不支持的数据库类型: {kind}")

    restored_files = 0
    if include_files and not manifest["storage"].get("skipped"):
        restored_files = _restore_files(
            os.path.join(backup_dir, manifest["storage"]["file"]), storage_dir, force
        )

    return {
        "manifest": manifest,
        "database_kind": kind,
        "restored_files_root_entries": restored_files,
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _defaults() -> tuple[str, str, str]:
    from app.core.config import get_settings

    settings = get_settings()
    return settings.DATABASE_URL, settings.LOCAL_STORAGE_DIR, settings.STORAGE_BACKEND


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="数据库与文件存储备份/恢复")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--database-url", default=None, help="覆盖 DATABASE_URL")
    common.add_argument("--storage-dir", default=None, help="覆盖 LOCAL_STORAGE_DIR")
    common.add_argument("--skip-files", action="store_true", help="仅备份/恢复数据库")

    p_backup = sub.add_parser("backup", parents=[common], help="创建备份")
    p_backup.add_argument("--output", required=True, help="备份输出目录（须为空）")

    p_verify = sub.add_parser("verify", help="校验备份完整性")
    p_verify.add_argument("backup_dir")

    p_restore = sub.add_parser("restore", parents=[common], help="恢复备份")
    p_restore.add_argument("backup_dir")
    p_restore.add_argument("--force", action="store_true", help="确认覆盖现有数据")

    args = parser.parse_args(argv)
    try:
        default_db, default_storage, backend = _defaults() if args.command != "verify" else ("", "", "local")
        database_url = getattr(args, "database_url", None) or default_db
        storage_dir = getattr(args, "storage_dir", None) or default_storage
        include_files = not getattr(args, "skip_files", False)

        if args.command == "backup":
            manifest = backup(
                database_url=database_url,
                storage_dir=storage_dir,
                storage_backend=backend,
                output_dir=args.output,
                include_files=include_files,
            )
            db_info = manifest["database"]
            storage_info = manifest["storage"]
            print(f"[OK] 备份完成: {os.path.abspath(args.output)}")
            print(f"     数据库 {manifest['database']['kind']} "
                  f"{_human_bytes(db_info['bytes'])} sha256={db_info['sha256'][:12]}…")
            if storage_info.get("skipped"):
                print("     文件存储: 已跳过")
            else:
                print(f"     文件存储 {storage_info['files']} 个文件 "
                      f"{_human_bytes(storage_info['bytes'])}")
            print(f"     alembic={manifest['alembic_revision'] or '未初始化'} "
                  f"表行数={manifest['counts']}")
            return 0

        if args.command == "verify":
            manifest = verify(args.backup_dir)
            print(f"[OK] 备份完整: {os.path.abspath(args.backup_dir)}")
            print(f"     创建时间={manifest['created_at']} 版本={manifest['app_version']} "
                  f"alembic={manifest['alembic_revision'] or '未初始化'}")
            print(f"     表行数={manifest['counts']}")
            return 0

        # restore
        result = restore(
            backup_dir=args.backup_dir,
            database_url=database_url,
            storage_dir=storage_dir,
            force=args.force,
            include_files=include_files,
        )
        manifest = result["manifest"]
        print(f"[OK] 恢复完成: {manifest['created_at']} 的备份")
        print(f"     数据库类型={result['database_kind']}")
        print(f"     存储根目录条目数={result['restored_files_root_entries']}")
        print("[!] 如备份的 alembic revision 低于当前代码，请执行 alembic upgrade head")
        print("[!] 恢复后请重启后端与 worker，并核对 /api/health")
        return 0
    except BackupError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
