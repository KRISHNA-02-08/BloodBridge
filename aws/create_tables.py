import os

import boto3

region = os.getenv("AWS_REGION", "us-east-1")
prefix = os.getenv("DYNAMODB_TABLE_PREFIX", "BloodBridge-")
dynamodb = boto3.resource("dynamodb", region_name=region)

tables = [
    ("Users", "PK", "STRING"),
    ("Donors", "PK", "STRING"),
    ("Recipients", "PK", "STRING"),
    ("BloodInventory", "PK", "STRING"),
    ("BloodRequests", "PK", "STRING"),
    ("Donations", "PK", "STRING"),
    ("Notifications", "PK", "STRING"),
    ("AuditLogs", "PK", "STRING"),
]

for name, key_name, key_type in tables:
    table_name = f"{prefix}{name}"
    try:
        dynamodb.create_table(
            TableName=table_name,
            KeySchema=[{"AttributeName": key_name, "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": key_name, "AttributeType": key_type}],
            BillingMode="PAY_PER_REQUEST",
        )
        print(f"Creating {table_name}")
    except dynamodb.meta.client.exceptions.ResourceInUseException:
        print(f"{table_name} already exists")
