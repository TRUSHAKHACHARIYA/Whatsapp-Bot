"""Cloudflare R2 (S3-compatible) object storage. Optional."""
import asyncio

from app.core.config import settings


def storage_configured() -> bool:
    return bool(settings.R2_ACCOUNT_ID and settings.R2_ACCESS_KEY and settings.R2_SECRET_KEY)


def _client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.R2_ACCESS_KEY,
        aws_secret_access_key=settings.R2_SECRET_KEY,
        region_name="auto",
    )


async def put_object(key: str, data: bytes, content_type: str) -> None:
    await asyncio.to_thread(
        lambda: _client().put_object(
            Bucket=settings.R2_BUCKET_NAME, Key=key, Body=data, ContentType=content_type
        )
    )


async def get_object(key: str) -> bytes:
    return await asyncio.to_thread(
        lambda: _client().get_object(Bucket=settings.R2_BUCKET_NAME, Key=key)["Body"].read()
    )
