"""Where logins and calendar ids are kept.

On AWS: Parameter Store (set SSM_PREFIX). On this computer: the .secrets folder.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

LOCAL = Path(__file__).resolve().parent.parent / ".secrets"


class LocalStore:
    def read(self, name: str) -> dict | None:
        path = LOCAL / f"{name}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def write(self, name: str, value: dict, secret: bool = False) -> None:
        LOCAL.mkdir(mode=0o700, exist_ok=True)
        path = LOCAL / f"{name}.json"
        path.touch(mode=0o600)
        path.write_text(json.dumps(value, indent=2))


class SsmStore:
    def __init__(self, prefix: str, client=None):
        if client is None:
            import boto3  # included in the Lambda runtime

            client = boto3.client("ssm")
        self.prefix, self.client = prefix, client

    def read(self, name: str) -> dict | None:
        try:
            found = self.client.get_parameter(Name=f"{self.prefix}/{name}", WithDecryption=True)
        except self.client.exceptions.ParameterNotFound:
            return None
        return json.loads(found["Parameter"]["Value"])

    def write(self, name: str, value: dict, secret: bool = False) -> None:
        self.client.put_parameter(
            Name=f"{self.prefix}/{name}",
            Value=json.dumps(value),
            Type="SecureString" if secret else "String",
            Overwrite=True,
        )


def get_store():
    prefix = os.environ.get("SSM_PREFIX")
    return SsmStore(prefix) if prefix else LocalStore()
