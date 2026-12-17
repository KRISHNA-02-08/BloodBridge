import os

import boto3

region = os.getenv("AWS_REGION", "us-east-1")
topic_name = os.getenv("SNS_TOPIC_NAME", "BloodBridge-Notifications")
sns = boto3.client("sns", region_name=region)

response = sns.create_topic(Name=topic_name)
print(response["TopicArn"])
