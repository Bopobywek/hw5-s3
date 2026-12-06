import os
import re
from typing import Annotated, Literal
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import boto3
from botocore.config import Config

import csv
from datetime import UTC, datetime
from io import StringIO
from botocore.exceptions import ClientError


app = FastAPI(title="DocVault")

BUCKET = "docvault"

s3 = boto3.client(
    "s3",
    endpoint_url=os.getenv("S3_ENDPOINT", "http://localhost:9000"),
    region_name="us-east-1",
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
)

class UploadResponse(BaseModel):
    doc_id: UUID
    filename: str


class Document(BaseModel):
    doc_id: str
    filename: str
    size: int
    uploaded_at: str


class DocumentsResponse(BaseModel):
    documents: list[Document]


class DocumentURLResponse(BaseModel):
    url: str
    expires_in: Literal[3600] = 3600


class AnalyticsResponse(BaseModel):
    status: Literal["ok"] = "ok"
    key: str


def require_api_key(
    api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> str:
    if api_key is None or re.fullmatch(r"[A-Za-z0-9_-]+", api_key) is None:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")
    return api_key


ApiKey = Annotated[str, Depends(require_api_key)]


@app.post("/api/v1/documents", response_model=UploadResponse, status_code=201)
async def upload_document(api_key: ApiKey, file: Annotated[UploadFile, File()]):
    filename = file.filename or ""
    if file.content_type != "application/pdf" or not filename.lower().endswith(".pdf"):
        return JSONResponse(status_code=415, content={"error": "UNSUPPORTED_FORMAT"})
    doc_id = uuid4()
    key = f"docs/{api_key}/originals/{doc_id}.pdf"

    s3.upload_fileobj(
        file.file,
        BUCKET,
        key,
        ExtraArgs={
            "ContentType": "application/pdf",
            "Metadata": {"owner": api_key, "filename": filename},
            "Tagging": "type=original&visibility=private",
        },
    )

    return UploadResponse(doc_id=doc_id, filename=filename)



@app.get("/api/v1/documents", response_model=DocumentsResponse)
async def list_documents(api_key: ApiKey):
    documents = []
    prefix = f"docs/{api_key}/originals/"
    paginator = s3.get_paginator("list_objects_v2")

    for page in paginator.paginate(Bucket=BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            path = PurePosixPath(key)
            if path.suffix != ".pdf":
                continue

            metadata = s3.head_object(Bucket=BUCKET, Key=key)["Metadata"]
            documents.append(
                Document(
                    doc_id=path.stem,
                    filename=metadata.get("filename", path.name),
                    size=obj["Size"],
                    uploaded_at=obj["LastModified"].isoformat(),
                )
            )

    return DocumentsResponse(documents=documents)


@app.get("/api/v1/documents/{doc_id}/url", response_model=DocumentURLResponse)
async def get_document_url(doc_id: str, api_key: ApiKey):
    key = f"docs/{api_key}/originals/{doc_id}.pdf"

    try:
        obj = s3.head_object(Bucket=BUCKET, Key=key)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            raise HTTPException(status_code=404, detail="Document not found") from exc
        raise

    if obj["Metadata"].get("owner") != api_key:
        raise HTTPException(status_code=403, detail="Access denied")

    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": key},
        ExpiresIn=3600,
    )
    return DocumentURLResponse(url=url)


@app.post("/api/v1/analytics/rebuild", response_model=AnalyticsResponse)
async def rebuild_analytics(api_key: ApiKey):
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["owner", "type", "size_bytes"])

    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET):
        for item in page.get("Contents", []):
            key = item["Key"]
            obj = s3.head_object(Bucket=BUCKET, Key=key)
            tag_set = s3.get_object_tagging(Bucket=BUCKET, Key=key)["TagSet"]
            tags = {tag["Key"]: tag["Value"] for tag in tag_set}

            owner = obj["Metadata"].get("owner")
            if not owner:
                parts = key.split("/", 2)
                owner = parts[1] if len(parts) == 3 and parts[0] == "docs" else ""

            writer.writerow([owner, tags.get("type", ""), obj["ContentLength"]])

    date = datetime.now(UTC).date().isoformat()
    report_key = f"analytics/{date}/audit_report.csv"
    s3.put_object(
        Bucket=BUCKET,
        Key=report_key,
        Body=output.getvalue().encode("utf-8"),
        ContentType="text/csv; charset=utf-8",
    )
    return AnalyticsResponse(key=report_key)
