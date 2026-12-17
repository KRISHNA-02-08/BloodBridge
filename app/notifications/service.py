import os


def publish(topic_arn, subject, message):
    """Publish with boto3 only when SNS_TOPIC_ARN is configured."""
    if not topic_arn:
        return False
    try:
        import boto3
        client = boto3.client("sns", region_name=os.getenv("AWS_REGION", "us-east-1"))
        client.publish(TopicArn=topic_arn, Subject=subject[:100], Message=message)
        return True
    except Exception as exc:
        print(f"SNS publish failed: {exc}")
        return False
