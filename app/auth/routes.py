from fastapi import APIRouter, Response, status, HTTPException, Depends, Cookie
from datetime import datetime, timezone, timedelta
from pydantic import BaseModel
from typing import Annotated
import hashlib
import secrets
import sqlite3

from app.authz.deps import get_current_user, User
from app.db import get_auth_db
from app.auth.hashing import verify_password
from app.auth.tokens import create_token
from app.logs import LogEvent, write_log

router = APIRouter()

class LoginRequest(BaseModel):
    username: str
    password: str
    
class Cookies(BaseModel):
    refresh_token: str | None = None

class LoginResponse(BaseModel):
    access_token: str
    
LOGIN_ATTEMPT_THRESHOLD = 4
    
@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, response: Response, db: sqlite3.Connection = Depends(get_auth_db)):
    
    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="login attempt",
        user_id=None,
        username=payload.username,
        endpoint="/login",
        result="fail",
        details={}
    )
    
    cursor = db.cursor()
       
    # Look up user using parameterized query
    cursor.execute(
        """
        SELECT id, username, password_hash, role, failed_attempts, locked_until 
        FROM users 
        WHERE username = ?
        """, (payload.username, )
    )
    user = cursor.fetchone()
    
    if user is None:
        log_event.details = {"reason":"401: user not found"}
        write_log(log_event)
        raise HTTPException(status_code=401, detail="Unable to login")
    
    log_event.user_id = str(user["id"])
    
    # check account if is locked
    if user['locked_until'] and datetime.now(timezone.utc) < datetime.strptime(user['locked_until'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc):
        log_event.details = {"reason":"401: user account locked"}
        write_log(log_event)
        raise HTTPException(status_code=401, detail="Unable to login")
    
    # Verify password from user with input
    if not verify_password(payload.password, user['password_hash']):
        # Add failed attempt to user
        failed_attempts = user['failed_attempts'] + 1
        locked_until = None
        
        # lock account if too many fails or was already locked on previous attempt
        if failed_attempts >= LOGIN_ATTEMPT_THRESHOLD:
            locked_until = (datetime.now(timezone.utc) + timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:%S')
            
        # update user auth table with login fail
        cursor.execute(
            """
            UPDATE users 
            SET failed_attempts = ?, locked_until = ?
            WHERE username = ?
            """,
            (failed_attempts, locked_until, user['username'])
        )
        db.commit()
        
        log_event.details = {"reason":"401: Wrong Password"}
        write_log(log_event)
        
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to login"
        )
    
    # generate random obtuse refresh token with 7 day exp and hash it
    raw_ref_token = secrets.token_urlsafe(32)
    h_ref_token = hashlib.sha256(raw_ref_token.encode('utf-8')).hexdigest()
    expiry = (datetime.now(timezone.utc) + timedelta(days=7)).strftime('%Y-%m-%d %H:%M:%S')
    
    # push new refresh token to auth db and refresh locked status
    cursor.execute(
        """
        UPDATE users 
        SET token_hash = ?, expiry = ?, failed_attempts = ?, locked_until = ?
        WHERE username = ?
        """,
        (h_ref_token, expiry, 0, None, user['username'])
    )
    db.commit()
    
    # create access token jwt with user and role from auth db
    acc_token = create_token(userid=str(user['id']), username=user['username'], role=user['role'])

    # set refresh token as a client cookie with secure storage
    response.set_cookie(
        key="refresh_token",
        value=raw_ref_token,
        max_age= 604800,
        httponly=True,
        samesite='strict',
        secure=True
    )
    
    log_event.result = "success"
    write_log(log_event)
    
    # return access token
    return LoginResponse(access_token=acc_token)

@router.post("/refresh", response_model=LoginResponse)
def refresh(cookies: Annotated[Cookies, Cookie()], db: sqlite3.Connection = Depends(get_auth_db)):
    
    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="refresh token",
        user_id=None,
        username=None,
        endpoint="/refresh",
        result="fail",
        details={}
    )
    
    refresh_token = cookies.refresh_token

    if not refresh_token:
        log_event.details = {'reason':"401: no refresh token in request"}
        write_log(log_event)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalid, login again"
        )

    h_ref_token = hashlib.sha256(refresh_token.encode('utf-8')).hexdigest()
    cursor = db.cursor()
       
    # Look up user 
    cursor.execute("SELECT id, username, token_hash, expiry, role FROM users WHERE token_hash = ?", (h_ref_token,))
    user = cursor.fetchone()
    
    if user is None:
        log_event.details = {'reason':"401: no matching refresh token in db"}
        write_log(log_event)
        raise HTTPException(status_code=401, detail="User not found")
    
    log_event.user_id = str(user['id'])
    log_event.username = user['username']
        
    if datetime.now(timezone.utc) > datetime.strptime(user['expiry'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc):
        cursor.execute(
            """
            UPDATE users 
            SET token_hash = ?, expiry = ?
            WHERE username = ?
            """,
            (None, None, user['username'],)
        )
        db.commit()
        
        log_event.details = {'reason':"401: refresh token expired"}
        write_log(log_event)
        
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalid, login again"
        )
    
    # create access token jwt with user and role from auth db
    acc_token = create_token(userid=str(user['id']), username=user['username'], role=user['role'])
    
    log_event.result = 'success'
    write_log(log_event)
    
    # return access token
    return LoginResponse(access_token=acc_token)

@router.post("/logout", status_code=204)
def logout(current_user: Annotated[User, Depends(get_current_user)], response: Response, db: sqlite3.Connection = Depends(get_auth_db)):
    
    log_event = LogEvent(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        action="user logout",
        user_id=current_user.userid,
        username=current_user.username,
        endpoint="/logout",
        result="success",
        details={}
    )
    
    write_log(log_event)
    
    cursor = db.cursor()
       
    cursor.execute(
        """
        UPDATE users 
        SET token_hash = ?, expiry = ?
        WHERE id = ?
        """,
        (None, None, int(current_user.userid),)
    )
    db.commit()
    
    response.delete_cookie("refresh_token")