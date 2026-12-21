from datetime import datetime, timedelta
from typing import Optional
import bcrypt
import jwt
from jwt import PyJWTError as JWTError
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from app.config import settings
from app.database import get_database
from app.models import UserInDB, TokenData, PyObjectId

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/login")
pwd_context = bcrypt


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def token_for_user(user) -> str:
    """Issue a token bound to the user's token_version (logout-all support)."""
    is_dict = isinstance(user, dict)
    uid = str(user["_id"] if is_dict else user.id)
    email = user["email"] if is_dict else user.email
    version = int((user.get("token_version", 0) if is_dict else getattr(user, "token_version", 0)) or 0)
    payload = {"sub": email, "uid": uid, "v": version, "ver": version}
    org_id = user.get("organization_id") if is_dict else getattr(user, "organization_id", None)
    role = user.get("role") if is_dict else getattr(user, "role", None)
    if org_id is not None:
        payload["org_id"] = str(org_id)
    if role:
        payload["role"] = str(role)
    return create_access_token(data=payload)


async def record_auth_access_log(
    db,
    *,
    event: str,
    email: Optional[str] = None,
    user_id=None,
    organization_id=None,
    request=None,
    meta: Optional[dict] = None,
) -> None:
    """Best-effort access log bridge avoiding circular top-level imports with rbac.py."""
    try:
        from app.rbac import record_access_log

        await record_access_log(
            db,
            organization_id=organization_id,
            user_id=user_id,
            email=email,
            event=event,
            request=request,
            meta=meta,
        )
    except Exception:
        pass


async def get_user_by_email(email: str) -> Optional[UserInDB]:
    database = await get_database()
    raw = (email or "").strip()
    lowered = raw.lower()
    candidates = [raw] if raw == lowered else [lowered, raw]
    user_doc = await database.users.find_one({"email": {"$in": candidates}})
    if user_doc:
        user_id = user_doc.pop("_id", None)
        user = UserInDB(**user_doc)
        user.id = user_id
        return user
    return None


async def get_user_by_id(user_id: PyObjectId) -> Optional[UserInDB]:
    database = await get_database()
    user_doc = await database.users.find_one({"_id": user_id})
    if user_doc:
        return UserInDB(**user_doc)
    return None


async def create_user(user_data: dict) -> UserInDB:
    database = await get_database()
    user_data["hashed_password"] = get_password_hash(user_data.pop("password"))
    user_data["created_at"] = datetime.utcnow()
    user_data["updated_at"] = datetime.utcnow()
    result = await database.users.insert_one(user_data)
    user_id = result.inserted_id
    user_data["_id"] = user_id
    # Remove _id from user_data before creating UserInDB, 
    # as Pydantic v2 has issues with PyObjectId validation
    user_data_no_id = {k: v for k, v in user_data.items() if k != "_id"}
    user_in_db = UserInDB(**user_data_no_id)
    user_in_db.id = user_id
    return user_in_db


async def authenticate_user(email: str, password: str) -> Optional[UserInDB]:
    user = await get_user_by_email(email)
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


async def get_current_user(token: str = Depends(oauth2_scheme)) -> UserInDB:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
        token_data = TokenData(email=email)
    except JWTError:
        raise credentials_exception
    user = await get_user_by_email(token_data.email)
    if user is None:
        raise credentials_exception
    # token-version binding: logout-all invalidates older tokens
    try:
        token_ver = payload.get("ver", payload.get("v", 0))
        if int(token_ver) != int(getattr(user, "token_version", 0) or 0):
            raise credentials_exception
    except HTTPException:
        raise
    except Exception:
        raise credentials_exception
    return user


async def revoke_user_sessions(
    db,
    user_id,
    *,
    email: Optional[str] = None,
    organization_id=None,
    request=None,
) -> int:
    """Bump token_version to revoke all active JWTs and record LOGOUT_ALL access log."""
    user_doc = await db.users.find_one({"_id": user_id})
    new_version = int((user_doc or {}).get("token_version", 0) or 0) + 1
    await db.users.update_one(
        {"_id": user_id},
        {"$set": {"token_version": new_version, "updated_at": datetime.utcnow()}},
    )
    await record_auth_access_log(
        db,
        event="LOGOUT_ALL",
        email=email or (user_doc or {}).get("email"),
        user_id=user_id,
        organization_id=organization_id or (user_doc or {}).get("organization_id"),
        request=request,
        meta={"token_version": new_version},
    )
    return new_version


async def get_current_active_user(current_user: UserInDB = Depends(get_current_user)) -> UserInDB:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user
