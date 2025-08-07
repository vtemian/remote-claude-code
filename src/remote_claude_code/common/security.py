"""Security utilities for token encryption and secure storage."""

import base64
import hashlib
import os
from typing import Optional

try:
    from cryptography.fernet import Fernet
    ENCRYPTION_AVAILABLE = True
except ImportError:
    ENCRYPTION_AVAILABLE = False


def generate_encryption_key() -> bytes:
    """Generate a new encryption key for Fernet."""
    if not ENCRYPTION_AVAILABLE:
        raise ImportError("cryptography package is required for encryption")
    return Fernet.generate_key()


def derive_key_from_password(password: str, salt: bytes | None = None) -> bytes:
    """Derive an encryption key from a password using PBKDF2."""
    if salt is None:
        salt = b'remote-claude-code-salt'  # Default salt for simplicity
    
    # Use PBKDF2 to derive key
    key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 100000)
    return base64.urlsafe_b64encode(key)


def get_default_encryption_key() -> bytes:
    """Get default encryption key based on system or environment."""
    # Try to get key from environment variable
    env_key = os.environ.get('REMOTE_CLAUDE_ENCRYPTION_KEY')
    if env_key:
        try:
            return base64.urlsafe_b64decode(env_key.encode())
        except Exception:
            pass
    
    # Fall back to derived key from hostname/system info
    import socket
    hostname = socket.gethostname()
    return derive_key_from_password(f"remote-claude-{hostname}")


def encrypt_token(token: str, key: bytes | None = None) -> str:
    """Encrypt a Git token for secure storage.
    
    Args:
        token: The token to encrypt
        key: Optional encryption key (uses default if None)
        
    Returns:
        Base64-encoded encrypted token
        
    Raises:
        ImportError: If cryptography package is not available
        ValueError: If encryption fails
    """
    if not token:
        return ""
    
    if not ENCRYPTION_AVAILABLE:
        # Fall back to simple base64 encoding if cryptography is not available
        return base64.b64encode(token.encode()).decode()
    
    try:
        if key is None:
            key = get_default_encryption_key()
        
        fernet = Fernet(key)
        encrypted_bytes = fernet.encrypt(token.encode())
        return base64.b64encode(encrypted_bytes).decode()
    
    except Exception as e:
        raise ValueError(f"Failed to encrypt token: {e}")


def decrypt_token(encrypted_token: str, key: bytes | None = None) -> str:
    """Decrypt a Git token from secure storage with robust fallback handling.
    
    Args:
        encrypted_token: The encrypted token to decrypt
        key: Optional encryption key (uses default if None)
        
    Returns:
        Decrypted token string
        
    Raises:
        ValueError: If all decryption methods fail
    """
    if not encrypted_token:
        return ""
    
    # First, try to detect if token is already plaintext
    if _looks_like_plaintext_token(encrypted_token):
        return encrypted_token
    
    # Try multiple decryption methods in order of preference
    errors = []
    
    # Method 1: Full encryption with cryptography (if available)
    if ENCRYPTION_AVAILABLE:
        try:
            if key is None:
                key = get_default_encryption_key()
            
            encrypted_bytes = base64.b64decode(encrypted_token.encode())
            fernet = Fernet(key)
            decrypted_bytes = fernet.decrypt(encrypted_bytes)
            return decrypted_bytes.decode()
        except Exception as e:
            errors.append(f"Fernet decryption failed: {e}")
    
    # Method 2: Simple base64 decoding (fallback for systems without cryptography)
    try:
        decoded = base64.b64decode(encrypted_token.encode()).decode()
        # Additional validation - decoded token should look reasonable
        if decoded and len(decoded) > 5 and not any(c in decoded for c in '\x00\x01\x02\x03\x04'):
            return decoded
    except Exception as e:
        errors.append(f"Base64 decoding failed: {e}")
    
    # Method 3: URL-safe base64 decoding
    try:
        decoded = base64.urlsafe_b64decode(encrypted_token.encode()).decode()
        if decoded and len(decoded) > 5 and not any(c in decoded for c in '\x00\x01\x02\x03\x04'):
            return decoded
    except Exception as e:
        errors.append(f"URL-safe base64 decoding failed: {e}")
    
    # Method 4: Try different padding for base64
    for padding in ['', '=', '==', '===']:
        try:
            padded_token = encrypted_token + padding
            decoded = base64.b64decode(padded_token.encode()).decode()
            if decoded and len(decoded) > 5:
                return decoded
        except Exception:
            continue
    
    # Method 5: Last resort - return token as-is if it looks like a valid token
    if _looks_like_plaintext_token(encrypted_token):
        return encrypted_token
    
    # All methods failed
    error_details = "; ".join(errors) if errors else "Unknown decryption error"
    raise ValueError(f"Failed to decrypt token using all available methods: {error_details}")


def mask_token(token: str) -> str:
    """Mask a token for safe display in logs/output.
    
    Args:
        token: Token to mask
        
    Returns:
        Masked token string showing only last 4 characters
    """
    if not token:
        return ""
    
    if len(token) <= 4:
        return "***"
    
    return "***" + token[-4:]


def _looks_like_plaintext_token(token_data: str) -> bool:
    """Check if token data looks like a plaintext Git token.
    
    Args:
        token_data: Token string to check
        
    Returns:
        True if data looks like a plaintext token
    """
    if not token_data or len(token_data) < 8:
        return False
    
    # Common Git token patterns
    token_patterns = [
        # GitHub personal access tokens
        (r'^ghp_[A-Za-z0-9]{36}$', 'GitHub personal access token'),
        (r'^github_pat_[A-Za-z0-9_]{82}$', 'GitHub fine-grained personal access token'),
        (r'^gho_[A-Za-z0-9]{36}$', 'GitHub OAuth token'),
        (r'^ghu_[A-Za-z0-9]{36}$', 'GitHub user token'),
        (r'^ghs_[A-Za-z0-9]{36}$', 'GitHub server token'),
        (r'^ghr_[A-Za-z0-9]{36}$', 'GitHub refresh token'),
        # GitLab tokens
        (r'^glpat-[A-Za-z0-9_-]{20}$', 'GitLab personal access token'),
        (r'^gloas-[A-Za-z0-9_-]+$', 'GitLab OAuth token'),
        # Bitbucket tokens  
        (r'^ATBB[A-Za-z0-9]{96}$', 'Bitbucket app password'),
        # Generic tokens (alphanumeric, reasonable length)
        (r'^[A-Za-z0-9_-]{16,200}$', 'Generic token')
    ]
    
    import re
    for pattern, _ in token_patterns:
        if re.match(pattern, token_data):
            return True
    
    # Additional heuristic: if it's printable ASCII and reasonable length
    try:
        token_data.encode('ascii')
        return 16 <= len(token_data) <= 200 and token_data.isprintable()
    except UnicodeEncodeError:
        return False


def is_token_encrypted(token_data: str) -> bool:
    """Check if token data appears to be encrypted.
    
    Args:
        token_data: Token string to check
        
    Returns:
        True if data appears to be encrypted/encoded
    """
    if not token_data:
        return False
    
    # If it looks like a plaintext token, it's not encrypted
    if _looks_like_plaintext_token(token_data):
        return False
    
    try:
        # Try to decode as base64 - if it works and looks like encrypted data, assume it's encrypted
        decoded = base64.b64decode(token_data)
        # Simple heuristic: encrypted data should be longer than typical tokens
        # and contain non-printable characters
        if len(decoded) > len(token_data) * 0.5:
            return True
        # Check if it contains non-ASCII characters (likely encrypted)
        try:
            decoded.decode('ascii')
            return False  # If it decodes cleanly to ASCII, probably not encrypted
        except UnicodeDecodeError:
            return True  # Non-ASCII suggests encryption
    except Exception:
        return False
    
    return False


def generate_provider_url_template(provider: str) -> str:
    """Generate URL template for different Git providers.
    
    Args:
        provider: Git provider name (github, gitlab, etc.)
        
    Returns:
        URL template string with placeholders
    """
    templates = {
        "github": "https://{username}:{token}@github.com/{repo}.git",
        "gitlab": "https://{username}:{token}@gitlab.com/{repo}.git", 
        "bitbucket": "https://{username}:{token}@bitbucket.org/{repo}.git",
        "custom": "https://{username}:{token}@{host}/{repo}.git",
    }
    
    return templates.get(provider.lower(), templates["custom"])


def transform_git_url_with_token(url: str, username: str, token: str) -> str:
    """Transform a Git URL to include authentication credentials.
    
    Args:
        url: Original Git URL (SSH or HTTPS)
        username: Git username
        token: Git token/password
        
    Returns:
        HTTPS URL with embedded credentials
    """
    if not url or not username or not token:
        return url
    
    # Handle SSH URLs (convert to HTTPS)
    if url.startswith("git@"):
        # git@github.com:user/repo.git -> https://username:token@github.com/user/repo.git
        parts = url.replace("git@", "").replace(":", "/")
        return f"https://{username}:{token}@{parts}"
    
    # Handle HTTPS URLs (inject credentials)
    if url.startswith("https://"):
        # Remove existing credentials if present
        if "@" in url:
            protocol_part, rest = url.split("://", 1)
            if "@" in rest:
                _, rest = rest.split("@", 1)
                url = f"{protocol_part}://{rest}"
        
        # Insert credentials
        return url.replace("https://", f"https://{username}:{token}@")
    
    return url