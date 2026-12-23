"""Return the signed-in staff user; roles are checked in authorize.py."""
from flask_login import current_user


def signed_in_staff():
    """Return the logged-in user for role checks and template display, or None
    when the visitor has not signed in."""
    # Flask-Login supplies the same current_user used by authorize.py.
    if current_user.is_authenticated:
        return current_user
    return None
