import hashlib
import secrets
import jwt
from datetime import datetime, timedelta
from functools import wraps
from flask import request, jsonify, current_app
from flask_mail import Message
import database as db
import urllib.parse

SECRET_KEY = secrets.token_hex(32)  # Generate a random secret key
TOKEN_EXPIRY = timedelta(days=7)

def hash_password(password):
    """Hash a password using SHA-256"""
    return hashlib.sha256(password.encode()).hexdigest()

def verify_password(password, password_hash):
    """Verify a password against its hash"""
    return hash_password(password) == password_hash

def create_token(email, remember=False):
    """Create a JWT token"""
    expiry = timedelta(days=30) if remember else TOKEN_EXPIRY
    payload = {
        'email': email,
        'exp': datetime.utcnow() + expiry,
        'iat': datetime.utcnow()
    }
    return jwt.encode(payload, SECRET_KEY, algorithm='HS256')

def decode_token(token):
    """Decode a JWT token"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=['HS256'])
        return payload['email']
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None

def generate_remember_token():
    """Generate a random remember me token"""
    return secrets.token_urlsafe(32)

def require_auth(f):
    """Decorator to require authentication"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        token = None
        
        # Check for token in Authorization header
        if 'Authorization' in request.headers:
            auth_header = request.headers['Authorization']
            if auth_header.startswith('Bearer '):
                token = auth_header.split(' ')[1]
        
        # Check for token in cookies
        elif 'token' in request.cookies:
            token = request.cookies.get('token')
        
        if not token:
            return jsonify({'error': 'Authentication required'}), 401
        
        email = decode_token(token)
        if not email:
            return jsonify({'error': 'Invalid or expired token'}), 401
            
        user = db.get_user_by_email(email)
        if not user:
            return jsonify({'error': 'User not found'}), 401
        
        # Attach user info to request
        request.user_email = email
        request.user_id = user['id']
        return f(*args, **kwargs)
    
    return decorated_function

def login(email, password, remember=False):
    """Authenticate user and return token"""
    
    user = db.get_user_by_email(email)
    
    if not user:
        return None, "User not found"
    
    if not verify_password(password, user['password_hash']):
        return None, "Invalid password"
    
    # Create JWT token
    token = create_token(email, remember)
    
    # If remember me, also create a long-lived remember token
    if remember:
        remember_token = generate_remember_token()
        db.update_remember_token(email, remember_token)
    
    return token, None

def register(email, password):
    """Register a new user"""
    
    # Check if user already exists
    existing_user = db.get_user_by_email(email)
    if existing_user:
        return None, "User already exists"
    
    # Hash password and create user
    password_hash = hash_password(password)
    user_id = db.add_user(email, password_hash, '')
    
    if not user_id:
        return None, "Failed to create user"
    
    # Create token
    token = create_token(email)
    return token, None

def forgot_password(email, mail_obj=None):
    """Generate and send a recovery code via Email"""
    # 1. Find user by email
    user = db.get_user_by_email(email)
    if not user:
        return False, "User not found"
        
    
    # 3. Generate 6-digit code
    code = ''.join(secrets.choice('0123456789') for _ in range(6))
    db.set_user_recovery_code(email, code)
    
    # 4. Send via Email if configured
    email_sent = False
    try:
        # User requested that ALL recovery emails come from the developer account (global SMTP)
        # So we do NOT load user-specific settings here.
        # The app is already configured with global SMTP settings from .env
        
        msg = Message(
            subject="كاشير - رمز استعادة الحساب",
            recipients=[email],
            body=f"""عزيزي المستخدم،

لقد طلبت إعادة تعيين كلمة السر لحسابك في تطبيق كاشير.

رمز التحقق الخاص بك هو: {code}

هذا الرمز صالح لمدة 15 دقيقة فقط. إذا لم تكن أنت من طلب ذلك، يرجى تجاهل هذا البريد.

مع تحيات،
فريق دعم كاشير"""
        )
        print(f"Sending recovery email to {email}...")
        mail_obj.send(msg)
        email_sent = True
        print(f"Email sent successfully to {email}")
    except Exception as e:
        print(f"ERROR: Failed to send email: {e}")
    
    # For debug/development, still log it
    print(f"DEBUG: Recovery code for {email} is: {code}")
    if email_sent:
        print("   Sent via Email")
    else:
        print("WARNING: Email delivery failed. Code only in server log.")
    
    return True, email
    
    return True, email

def reset_password(email, code, new_password):
    """Verify code and update password"""
    password_hash = hash_password(new_password)
    success = db.reset_user_password(email, code, password_hash)
    if not success:
        return False, "Invalid or expired code"
    return True, None

def verify_token_validity(token):
    """Verify if a token is still valid"""
    email = decode_token(token)
    if email:
        user = db.get_user_by_email(email)
        return user is not None
    return False
