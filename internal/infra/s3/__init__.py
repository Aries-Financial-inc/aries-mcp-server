"""S3 WORM infrastructure package for compliance archival."""

from .client import connect_s3_worm, disconnect_s3_worm, get_s3_worm_client

__all__ = ["connect_s3_worm", "disconnect_s3_worm", "get_s3_worm_client"]
