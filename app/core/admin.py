from app.models.user import User

SUPER_ADMIN_EMAILS = {
    "khw01104@gmail.com",
}


def is_super_admin_email(email: str | None) -> bool:
    normalized = (email or "").strip().lower()
    return normalized in SUPER_ADMIN_EMAILS


def apply_super_admin_flag(user: User | None) -> User | None:
    if user and is_super_admin_email(user.email):
        user.is_admin = True
    return user

