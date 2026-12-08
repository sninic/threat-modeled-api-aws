# app/proxy/routes.py

from datetime import datetime, timezone
from functools import lru_cache
from typing import Annotated

import boto3
import psycopg
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.authz.deps import User, get_current_user
from app.config import settings
from app.db import get_docs_db
from app.logs import LogEvent, write_log
from app.proxy.obfuscate import redact
from app.proxy.ratelimit import check_rate_limit
from app.proxy.vendor import call_vendor


router = APIRouter()

MAX_CONTEXT_DOCS = 5

# Per-document byte cap at retrieval (decided 2026-11-22). Bounds task memory
# and vendor tokens per prompt (~16k tokens/doc, estimate) without relying on
# ingest. Size control only: says nothing about what the content contains.
MAX_DOC_BYTES = 65_536

# S3 statuses that mean "this one document isn't available". The task role has
# s3:GetObject but no s3:ListBucket, so S3 answers a missing key with 403, not
# 404 (AWS docs; untested live until AUTHZ-4). Anything else propagates.
SKIP_STATUSES = (403, 404)


class PromptRequest(BaseModel):
    prompt: str = Field(max_length=1000)
    model_config = ConfigDict(extra="forbid")


class PromptResponse(BaseModel):
    message: str


@lru_cache
def get_s3_client():
    # One client per process. A dependency (not a module-level client) so tests
    # can swap it with app.dependency_overrides. Importing this module still
    # needs the env vars, because settings = Settings() runs at import.
    # Own Session: keeps creation off boto3's shared default session, which is
    # not thread-safe (sync dependencies run in FastAPI's threadpool). The
    # client itself is safe to share across threads once created.
    # @lru_cache is deliberate: without it, every request would build a new
    # session and client and fetch task-role credentials.
    return boto3.session.Session().client("s3", region_name=settings.aws_region)


@router.post("/prompt", response_model=PromptResponse, status_code=status.HTTP_200_OK)
def send_prompt(
    payload: PromptRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[psycopg.Connection, Depends(get_docs_db)],
    s3: Annotated[object, Depends(get_s3_client)],
):

    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="send prompt",
        user_id=current_user.userid,
        username=current_user.username,
        endpoint="/prompt",
        result="fail",
        details={}
    )

    try:
        check_rate_limit(current_user.userid)
    except HTTPException:
        log_event.details = {'reason': 'user prompt capacity reached'}
        write_log(log_event)
        raise

    prompt = redact(payload.prompt)
    redacted = prompt != payload.prompt
    log_event.details['prompt_info'] = f'length:[{len(prompt)}], redacted:[{redacted}]'

    context = []
    attached = []
    skipped = []
    try:
        # Owner check: only rows owned by the token's user come back.
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT doc_id, owner_id, file_name
                FROM docs_metadata
                WHERE owner_id = %s
                ORDER BY doc_id
                LIMIT %s
                """,
                (int(current_user.userid), MAX_CONTEXT_DOCS),
            )
            rows = cursor.fetchall()

        for row in rows:
            # Key built from the metadata row only, never from the request.
            key = f"docs/{row['owner_id']}/{row['doc_id']}"
            try:
                obj = s3.get_object(Bucket=settings.docs_bucket, Key=key)
            except ClientError as e:
                http_status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                if http_status not in SKIP_STATUSES:
                    raise
                skipped.append({
                    "doc_id": str(row["doc_id"]),
                    "code": e.response.get("Error", {}).get("Code"),
                })
                continue

            # Read one byte past the cap so "too large" is distinguishable from
            # "exactly the cap". Size check comes before decode: a truncated read
            # can split a multi-byte UTF-8 character.
            body = obj["Body"]
            try:
                data = body.read(MAX_DOC_BYTES + 1)
            finally:
                body.close()

            if len(data) > MAX_DOC_BYTES:
                skipped.append({
                    "doc_id": str(row["doc_id"]),
                    "code": "TooLarge",
                })
                continue

            try:
                content = data.decode("utf-8")
            except UnicodeDecodeError:
                skipped.append({
                    "doc_id": str(row["doc_id"]),
                    "code": "DecodeError",
                })
                continue

            raw_context = f'<file name="{row["file_name"]}">{content}</file>'
            sanitized_context = redact(raw_context)
            attached.append({
                "doc_id": str(row["doc_id"]),
                "redacted": sanitized_context != raw_context,
            })
            context.append(sanitized_context)

        response = call_vendor(prompt, context)
        message = redact(response)
    except Exception as e:
        # Decided 2026-11-10: errors other than 403/404 (and TooLarge /
        # DecodeError, skipped above) fail the request (500). Extended
        # 2026-12-08 to the metadata query, the vendor call, and response
        # redaction, so every failure after the rate limit writes an event.
        log_event.details.update(
            docs_attached=attached,
            docs_skipped=skipped,
            error=type(e).__name__,
        )
        write_log(log_event)
        raise

    log_event.details['docs_attached'] = attached
    log_event.details['docs_skipped'] = skipped
    log_event.result = 'success'
    write_log(log_event)

    return PromptResponse(message=message)