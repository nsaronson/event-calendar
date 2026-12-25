"""Where keys are kept.

On AWS: Parameter Store (set SSM_PREFIX). On this computer: the .secrets folder.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

LOCAL = Path(__file__).resolve().parent.parent.parent / ".secrets"


def read_keys() -> dict:
    prefix = os.environ.get("SSM_PREFIX")
    if not prefix:
        path = LOCAL / "keys.json"
        return json.loads(path.read_text()) if path.exists() else {}
    import boto3  # included in the Lambda runtime

    ssm = boto3.client("ssm")
    try:
        found = ssm.get_parameter(Name=f"{prefix}/keys", WithDecryption=True)
    except ssm.exceptions.ParameterNotFound:
        return {}
    return json.loads(found["Parameter"]["Value"])
