import bcrypt

class PasswordHashError(Exception):
    """Raised when Password Hash fails."""
    pass

# create bcrypt hash from password user input
def hash_password(password: str) -> str:
    
    b_password = password.encode('utf-8')
    
    # raise simple error on long length error instead of bcrypts error
    if len(b_password) > 72:
        raise PasswordHashError('Password too long') from None
    
    # default rounds fine for this project
    salt = bcrypt.gensalt()
    
    return bcrypt.hashpw(b_password, salt).decode('utf-8')

# verify user input pw with hashed version
def verify_password(password: str, hashed: str) -> bool:
    
    b_password = password.encode('utf-8')
    
    try:
        return bcrypt.checkpw(b_password, hashed.encode('utf-8'))
    
    # return any error as generic fail
    except Exception:
        return False

