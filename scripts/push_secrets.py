"""Copy .secrets/keys.json to AWS Parameter Store, if there is one."""
import json
import sys
from pathlib import Path

import boto3

path = Path(__file__).resolve().parent.parent / ".secrets" / "keys.json"
if not path.exists():
    print("No .secrets/keys.json; nothing to upload")
    sys.exit()
boto3.client("ssm").put_parameter(
    Name=f"{sys.argv[1]}/keys", Value=json.dumps(json.loads(path.read_text())),
    Type="SecureString", Overwrite=True,
)
print("Saved keys")
