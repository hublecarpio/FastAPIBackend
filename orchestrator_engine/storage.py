"""
Almacenamiento MinIO (S3-compatible) para el Orchestrator.
Convención de keys: audio/{job_id}/..., heygen/{job_id}/..., assets/{job_id}/..., final/{job_id}/...
"""

from typing import Optional

from .config import Config, OrchestratorConfigError, get_config


def _public_url(config: Config, key: str) -> str:
    base = config.minio_public_base_url.rstrip("/")
    if config.minio_public_include_bucket:
        return f"{base}/{config.minio_bucket}/{key}"
    return f"{base}/{key}"


def _get_client(config: Optional[Config] = None):
    if config is None:
        config = get_config()
    import boto3
    from botocore.config import Config as BotoConfig

    return boto3.client(
        "s3",
        endpoint_url=config.minio_endpoint,
        aws_access_key_id=config.minio_access_key,
        aws_secret_access_key=config.minio_secret_key,
        config=BotoConfig(signature_version="s3v4"),
        region_name="us-east-1",
    )


def upload_bytes(
    data: bytes,
    key: str,
    content_type: Optional[str] = None,
    config: Optional[Config] = None,
) -> str:
    """
    Sube bytes a MinIO y devuelve la URL pública.
    key: ej. audio/{job_id}/tts.mp3, final/{job_id}/video.mp4
    """
    if config is None:
        config = get_config()
    client = _get_client(config)
    extra = {}
    if content_type:
        extra["ContentType"] = content_type
    client.put_object(
        Bucket=config.minio_bucket,
        Key=key,
        Body=data,
        **extra,
    )
    return _public_url(config, key)


def upload_file(
    path: str,
    key: str,
    content_type: Optional[str] = None,
    config: Optional[Config] = None,
) -> str:
    """
    Sube un archivo desde path local a MinIO y devuelve la URL pública.
    key: ej. heygen/{job_id}/segment_0.mp4
    """
    if config is None:
        config = get_config()
    client = _get_client(config)
    extra = {}
    if content_type:
        extra["ContentType"] = content_type
    with open(path, "rb") as f:
        client.upload_fileobj(f, config.minio_bucket, key, ExtraArgs=extra)
    return _public_url(config, key)
