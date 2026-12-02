"""Probe Bedrock rerank availability for the configured token."""
import os

import boto3

tok = os.environ["AWS_BEARER_TOKEN_BEDROCK"]
for region in ["us-west-2", "us-east-1", "ap-northeast-1", "ca-central-1", "eu-central-1"]:
    c = boto3.client("bedrock-agent-runtime", region_name=region)

    def _b(request, **kw):
        request.headers["Authorization"] = f"Bearer {tok}"

    c.meta.events.register("before-sign.bedrock-agent-runtime.*", _b)
    try:
        r = c.rerank(
            queries=[{"type": "TEXT", "textQuery": {"text": "กฎหมายคุ้มครองข้อมูลส่วนบุคคล"}}],
            sources=[
                {"type": "INLINE", "inlineDocumentSource": {"type": "TEXT", "textDocument": {"text": "PDPA กำหนดหน้าที่ผู้ควบคุมข้อมูล"}}},
                {"type": "INLINE", "inlineDocumentSource": {"type": "TEXT", "textDocument": {"text": "ราคาทองคำวันนี้"}}},
            ],
            rerankingConfiguration={
                "type": "BEDROCK_RERANKING_MODEL",
                "bedrockRerankingConfiguration": {
                    "modelConfiguration": {"modelArn": f"arn:aws:bedrock:{region}::foundation-model/cohere.rerank-v3-5:0"},
                    "numberOfResults": 2,
                },
            },
        )
        print("OK", region, [(x["index"], round(x["relevanceScore"], 3)) for x in r["results"]])
        break
    except Exception as e:
        print("FAIL", region, str(e)[:140])
