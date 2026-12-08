# app/auth/tokens.py

import jwt
from datetime import datetime, timedelta, timezone

from app.config import settings

class TokenValidationError(Exception):
    """Raised when token verification fails."""
    pass

# create jwt token with sub and role claim
def create_token(userid: str, username: str, role: str) -> str:
    
    key = settings.jwt_secret
    
    issued_at = datetime.now(timezone.utc)
    
    payload = {
        "sub":userid,
        "username": username, 
        "role": role,
        "iat": issued_at,
        "exp": issued_at + timedelta(minutes=5)}
    
    encoded = jwt.encode(payload, key, algorithm="HS256")

    return encoded

# decodes jwt and verifies signature and expiration
def verify_token(token: str) -> dict:
    
    key = settings.jwt_secret
    
    try:
        payload = jwt.decode(token, key, algorithms=["HS256"])
        
    except jwt.ExpiredSignatureError:
        raise TokenValidationError("Expired Signature") from None
    except jwt.InvalidTokenError:
        raise TokenValidationError("Invalid Token") from None
    except jwt.PyJWTError:
        raise TokenValidationError("Server Error") from None
    except Exception as e:
        raise TokenValidationError("Auxiliary Error") from e
    
    return payload