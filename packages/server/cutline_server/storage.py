"""Object storage: S3 compatible bucket (MinIO, R2, AWS) or a local folder for the desktop sidecar."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Protocol


class Storage(Protocol):
    def put(self, oid: str, data: bytes) -> None: ...
    def get(self, oid: str) -> bytes: ...
    def upload_url(self, oid: str, base: str) -> str: ...
    def download_url(self, oid: str, base: str) -> str: ...
    def test(self) -> str: ...


def check(oid: str, data: bytes) -> None:
    if hashlib.sha256(data).hexdigest() != oid:
        raise ValueError(f"content does not match {oid}")


class LocalStorage:
    """Objects on disk; transfer URLs point back at this server's /objects endpoints."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, oid: str) -> Path:
        return self.root / oid[:2] / oid[2:]

    def put(self, oid: str, data: bytes) -> None:
        check(oid, data)
        p = self._path(oid)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)

    def get(self, oid: str) -> bytes:
        return self._path(oid).read_bytes()

    def upload_url(self, oid: str, base: str) -> str:
        return f"{base}objects/{oid}"

    download_url = upload_url

    def test(self) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        return f"local folder {self.root}"


class S3Storage:
    def __init__(self, cfg: dict[str, Any], cache: Path) -> None:
        import boto3
        from botocore.config import Config

        self.bucket = cfg["bucket"]
        self.cache = cache
        kw = {"aws_access_key_id": cfg["key"], "aws_secret_access_key": cfg["secret"],
                  "region_name": cfg.get("region") or "us-east-1", "config": Config(signature_version="s3v4")}
        self.s3 = boto3.client("s3", endpoint_url=cfg.get("endpoint") or None, **kw)
        # presigned URLs must use the host the client can reach (e.g. localhost vs an internal hostname)
        self.public = boto3.client("s3", endpoint_url=cfg.get("public_endpoint") or cfg.get("endpoint") or None, **kw)

    def _key(self, oid: str) -> str:
        return f"objects/{oid[:2]}/{oid[2:]}"

    def put(self, oid: str, data: bytes) -> None:
        check(oid, data)
        self.s3.put_object(Bucket=self.bucket, Key=self._key(oid), Body=data)

    def get(self, oid: str) -> bytes:
        p = self.cache / oid
        if p.exists():
            return p.read_bytes()
        data = self.s3.get_object(Bucket=self.bucket, Key=self._key(oid))["Body"].read()
        check(oid, data)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return data

    def upload_url(self, oid: str, base: str) -> str:
        return self.public.generate_presigned_url("put_object", Params={"Bucket": self.bucket, "Key": self._key(oid)},
                                                  ExpiresIn=3600)

    def download_url(self, oid: str, base: str) -> str:
        return self.public.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": self._key(oid)},
                                                  ExpiresIn=3600)

    def test(self) -> str:
        try:
            self.s3.head_bucket(Bucket=self.bucket)
        except Exception:  # noqa: BLE001 - missing bucket is created; real auth errors re-raise below
            self.s3.create_bucket(Bucket=self.bucket)
        return f"bucket {self.bucket} reachable"


def from_config(cfg: dict[str, Any] | None, data_dir: Path) -> Storage:
    if cfg and cfg.get("bucket"):
        return S3Storage(cfg, data_dir / "cache")
    return LocalStorage(data_dir / "objects")


def env_config() -> dict[str, Any] | None:
    if not os.environ.get("CUTLINE_S3_BUCKET"):
        return None
    return {
        "endpoint": os.environ.get("CUTLINE_S3_ENDPOINT"),
        "public_endpoint": os.environ.get("CUTLINE_S3_PUBLIC_ENDPOINT"),
        "bucket": os.environ["CUTLINE_S3_BUCKET"],
        "key": os.environ.get("CUTLINE_S3_KEY", ""),
        "secret": os.environ.get("CUTLINE_S3_SECRET", ""),
        "region": os.environ.get("CUTLINE_S3_REGION", "us-east-1"),
    }
