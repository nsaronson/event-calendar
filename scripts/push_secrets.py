"""Set up secrets in AWS Parameter Store.

- {prefix}/keys: copied from .secrets/keys.json, if there is one.
- {prefix}/session-secret: made once (signs logins and calendar-feed links).
  Delete it and redeploy to sign everyone out and break every feed link.
"""
import json
import secrets
import sys
from pathlib import Path

import boto3

prefix = sys.argv[1]
ssm = boto3.client("ssm")
path = Path(__file__).resolve().parent.parent / ".secrets" / "keys.json"
if path.exists():
    ssm.put_parameter(Name=f"{prefix}/keys", Value=json.dumps(json.loads(path.read_text())),
                      Type="SecureString", Overwrite=True)
    print("Saved keys")
else:
    print("No .secrets/keys.json; no keys uploaded")
try:
    ssm.get_parameter(Name=f"{prefix}/session-secret")
except ssm.exceptions.ParameterNotFound:
    ssm.put_parameter(Name=f"{prefix}/session-secret", Value=secrets.token_urlsafe(48), Type="SecureString")
    print("Made the login secret")
