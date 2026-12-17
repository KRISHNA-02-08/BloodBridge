import os


class DynamoService:
    """Production DynamoDB adapter. Activated by DATABASE_MODE=dynamodb."""

    def __init__(self):
        if os.getenv("DATABASE_MODE", "sqlite") != "dynamodb":
            raise RuntimeError("DynamoDB mode is not enabled")
        import boto3
        self.region = os.getenv("AWS_REGION", "us-east-1")
        self.prefix = os.getenv("DYNAMODB_TABLE_PREFIX", "BloodBridge-")
        self.dynamodb = boto3.resource("dynamodb", region_name=self.region)

    def table(self, name):
        return self.dynamodb.Table(f"{self.prefix}{name}")
