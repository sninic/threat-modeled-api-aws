# app/proxy/routes.py

from fastapi import APIRouter, Depends, status, HTTPException
from pydantic import BaseModel, Field, ConfigDict
import psycopg
from typing import Annotated
from datetime import datetime, timezone

from app.authz.deps import get_current_user, User
from app.db import get_docs_db
from app.proxy.vendor import call_vendor
from app.proxy.ratelimit import check_rate_limit
from app.proxy.obfuscate import redact
from app.logs import LogEvent, write_log


router = APIRouter()

class PromptRequest(BaseModel):
    prompt: str = Field(max_length=1000)
    model_config = ConfigDict(extra="forbid")

class PromptResponse(BaseModel):
    message: str

@router.post("/prompt", response_model=PromptResponse, status_code=status.HTTP_200_OK)
def send_prompt(payload: PromptRequest, current_user: Annotated[User, Depends(get_current_user)], db: psycopg.Connection = Depends(get_docs_db)):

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

    cursor = db.cursor()

    # Added owner id clause for document retrieval
    # TODO (Layer 4, "S3 retrieval with owner check"): `documents` no longer exists.
    # This query is rewritten against docs_metadata + S3 GetObject in that item.
    cursor.execute(
        """
        SELECT id, file_name, content
        FROM documents
        WHERE owner_id = %s
        LIMIT 5
        """, (int(current_user.userid), )
    )
    docs = cursor.fetchall()
    # Create list of docs to attach as content
    context = []
    for doc in docs:
        raw_context = f'<file name="{doc["file_name"]}">{doc["content"]}</file>'
        sanitized_context = redact(raw_context)
        redacted = raw_context != sanitized_context
        log_event.details['doc_info'] = log_event.details.get('doc_info', "") + f'doc_id:[{doc["id"]}], redacted:[{redacted}] |'
        context.append(sanitized_context)


    response = call_vendor(prompt, context)

    log_event.result = 'success'
    write_log(log_event)

    return PromptResponse(message=redact(response))