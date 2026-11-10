from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

UserModel = get_user_model()


class EmailBackend(ModelBackend):
    """Authenticate users by their email address instead of a username.

    Usernames are no longer accepted as login credentials. The login forms
    submit the value in the ``username`` POST field (to stay compatible with
    Django's ``authenticate`` signature), but it is interpreted as an email.

    A secondary lookup against the username column is kept only as a fallback
    for legacy accounts whose username is literally their email address.

    Subclassing ``ModelBackend`` preserves the standard permission handling and
    the ``user_can_authenticate`` (is_active) check.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        email = kwargs.get('email') or username
        if email is None or password is None:
            return None

        email = email.strip()

        user = UserModel.objects.filter(email__iexact=email).first()

        # Legacy fallback: some older accounts were created with the email
        # address stored in the username column.
        if user is None and '@' in email:
            user = UserModel.objects.filter(username__iexact=email).first()

        if user is None:
            # Run the hasher once anyway to mitigate user-enumeration timing.
            UserModel().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
