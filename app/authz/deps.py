from typing import Annotated
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from app.auth.tokens import verify_token, TokenValidationError

class User(BaseModel):
    userid: str
    username: str
    role: str

security = HTTPBearer(auto_error=False)

def get_current_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)]):
    # try call verify_token(token)
    # if tokenvalidation exception raised, raise http 401 unauth exception
    # if valid, grab sub(userid), username, and role 
    # if sub is empty, raise same exception 401
    # return id + username + role
    
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    if credentials is None:
        raise credentials_exception
    
    try:
        payload = verify_token(credentials.credentials)        
    except TokenValidationError:
        raise credentials_exception
    
    userid = payload.get('sub')
    if not userid:
        raise credentials_exception
        
    return User(
        userid=userid,
        username=payload.get('username'),
        role=payload.get('role'))