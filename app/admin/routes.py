# app/admin/routes.py

from fastapi import APIRouter, Depends, status, HTTPException
from pydantic import BaseModel, ConfigDict
import psycopg
from typing import Annotated, Literal
from datetime import datetime, timezone

from app.authz.deps import get_current_user, User
from app.auth.hashing import hash_password, PasswordHashError
from app.db import get_auth_db
from app.logs import LogEvent, write_log

router = APIRouter()

class AddUserRequest(BaseModel):
    username: str
    password: str
    role: Literal["employee", "admin"] = "employee"
    model_config = ConfigDict(extra="forbid")

class ChangeUserRoleRequest(BaseModel):
    role: Literal["employee", "admin"]
    model_config = ConfigDict(extra="forbid")

class AuthChangeResponse(BaseModel):
    message: str

def check_admin(current_user: User, log_event: LogEvent):
    # raise error if user does not have admin role
    if current_user.role != 'admin':
        log_event.details = {'reason': 'forbidden action from non-admin account'}
        write_log(log_event)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden Action"
        )

@router.post("/admin/users", response_model=AuthChangeResponse, status_code=status.HTTP_201_CREATED)
def add_user(payload: AddUserRequest, current_user: Annotated[User, Depends(get_current_user)], db: psycopg.Connection = Depends(get_auth_db)):

    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="add user",
        user_id=current_user.userid,
        username=current_user.username,
        endpoint="/admin/users",
        result="fail",
        details={}
    )

    check_admin(current_user, log_event)

    # hash new password
    try:
        h_password = hash_password(payload.password)
    except PasswordHashError:
        log_event.details = {'reason': 'input password too long'}
        write_log(log_event)

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password too long"
        )

    cursor = db.cursor()
    cursor.execute(
        """
        INSERT INTO users (username, password_hash, role)
        VALUES (%s, %s, %s)
        ON CONFLICT (username) DO NOTHING
        RETURNING id
        """,
        (payload.username, h_password, payload.role)
    )
    row = cursor.fetchone()

    # no row returned: insert skipped due to username "unique" constraint
    if row is None:
        log_event.details = {'reason': 'input username already taken'}
        write_log(log_event)

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username taken"
        )
    db.commit()

    userid = row["id"]

    log_event.result = 'success'
    log_event.details = {'status': f'user_id:[{userid}], user:[{payload.username}], role:[{payload.role}] inserted into auth db'}
    write_log(log_event)

    return AuthChangeResponse(message="User Added")


@router.get("/admin/users", status_code=status.HTTP_200_OK)
def list_users(current_user: Annotated[User, Depends(get_current_user)], db: psycopg.Connection = Depends(get_auth_db)):

    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="list users",
        user_id=current_user.userid,
        username=current_user.username,
        endpoint="/admin/users",
        result="fail",
        details={}
    )

    check_admin(current_user, log_event)

    cursor = db.cursor()

    cursor.execute("SELECT id, username, role, created_at FROM users")
    users = cursor.fetchall()

    log_event.result = 'success'
    log_event.details = {'status': f'{len(users)} users listed'}
    write_log(log_event)

    return users

@router.patch("/admin/users/{userid}/role", status_code=status.HTTP_200_OK)
def update_user(payload: ChangeUserRoleRequest, userid: int, current_user: Annotated[User, Depends(get_current_user)], db: psycopg.Connection = Depends(get_auth_db)):

    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="update user",
        user_id=current_user.userid,
        username=current_user.username,
        endpoint=f"/admin/users/{userid}/role",
        result="fail",
        details={}
    )

    check_admin(current_user, log_event)

    cursor = db.cursor()

    cursor.execute(
        """
        UPDATE users
        SET role = %s
        WHERE id = %s
        """,
        (payload.role, userid)
    )

    # check if user was updated or not found
    if cursor.rowcount == 0:
        log_event.details = {'reason':f'user_id:[{userid}] not found'}
        write_log(log_event)

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User not found"
        )

    db.commit()

    log_event.result = 'success'
    log_event.details = {'status': f'user_id:[{userid}] updated to role:[{payload.role}]'}
    write_log(log_event)

    return AuthChangeResponse(message="User Updated")

@router.delete("/admin/users/{userid}", status_code=status.HTTP_200_OK)
def delete_user(userid: int, current_user: Annotated[User, Depends(get_current_user)], db: psycopg.Connection = Depends(get_auth_db)):

    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="delete user",
        user_id=current_user.userid,
        username=current_user.username,
        endpoint=f"/admin/users/{userid}",
        result="fail",
        details={}
    )

    check_admin(current_user, log_event)

    cursor = db.cursor()

    cursor.execute(
        """
        DELETE FROM users
        WHERE id = %s
        """,
        (userid,)
    )

    # check if user was updated or not found
    if cursor.rowcount == 0:
        log_event.details = {'reason':f'user_id:[{userid}] not found'}
        write_log(log_event)

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User not found"
        )

    db.commit()

    log_event.result = 'success'
    log_event.details = {'status': f'user_id:[{userid}] deleted from auth db'}
    write_log(log_event)

    return AuthChangeResponse(message="User Deleted")