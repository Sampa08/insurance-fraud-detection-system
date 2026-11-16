from django.contrib.auth import get_user_model


class NoCacheMiddleware:
    """Prevent browser caching for all HTML pages."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if 'text/html' in response.get('Content-Type', ''):
            response['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'
        return response


class TabSessionMiddleware:
    """
    Makes each browser tab use an independent login session so users can
    be logged in as different accounts in different tabs of the same browser.

    Design — store per-tab auth inside the existing shared session:
    ----------------------------------------------------------------
    Rather than swapping request.session (which breaks Django's
    SessionMiddleware, CSRF, and session saving), we store each tab's
    authenticated user ID inside the existing shared session under a
    tab-specific key:

        session['tab_auth_<tab_id>'] = user_pk   (or None when logged out)

    This middleware reads that key before the view runs and temporarily
    sets request.user to the right user for this tab.  After the view
    runs it writes any auth change back to the same slot.

    Django's SessionMiddleware, CSRF, and everything else keep working
    normally because request.session is never touched.
    """

    TAB_AUTH_PREFIX = 'tab_auth_'

    def __init__(self, get_response):
        self.get_response = get_response

    def _get_tab_id(self, request):
        """Read tab_id from header first, then POST body fallback."""
        tab_id = request.META.get('HTTP_X_TAB_ID', '').strip()
        if not tab_id and request.method == 'POST':
            # request.POST is safe to read here — SessionMiddleware has
            # already run before us and Django only parses POST once.
            tab_id = request.POST.get('tab_id', '').strip()
        # Sanitise — only allow hex chars to prevent session key injection
        import re
        tab_id = re.sub(r'[^a-f0-9]', '', tab_id.lower())[:40]
        return tab_id

    def _is_internal_path(self, path):
        return (
            path.startswith('/internal/') or
            path.startswith('/claims/') or
            path.startswith('/admin/')
        )

    def __call__(self, request):
        tab_id = self._get_tab_id(request)

        if tab_id and self._is_internal_path(request.path_info):
            session_key = self.TAB_AUTH_PREFIX + tab_id

            # Load the user this tab is authenticated as (if any).
            tab_user_pk = request.session.get(session_key)
            if tab_user_pk is not None:
                try:
                    User = get_user_model()
                    user = User.objects.get(pk=tab_user_pk)
                    # Stamp the backend so Django's auth machinery is happy.
                    from django.contrib.auth import SESSION_KEY, BACKEND_SESSION_KEY, HASH_SESSION_KEY
                    if not hasattr(user, 'backend'):
                        user.backend = 'claims.auth_backends.EmailBackend'
                    request.user = user
                except Exception:
                    # User deleted or error — treat tab as logged out.
                    request.user = _anonymous_user()
                    request.session.pop(session_key, None)
            # else: leave request.user as whatever AuthenticationMiddleware set
            # (the shared session user) — if the tab has never logged in it
            # will be AnonymousUser, which is correct.

            request._tab_id = tab_id
            request._tab_session_key = session_key

        response = self.get_response(request)

        # After the view: persist any auth change made by login()/logout()
        # calls back into the tab's slot in the shared session.
        if hasattr(request, '_tab_session_key'):
            try:
                from django.contrib.auth.models import AnonymousUser
                if request.user and request.user.is_authenticated:
                    request.session[request._tab_session_key] = request.user.pk
                else:
                    request.session.pop(request._tab_session_key, None)
            except Exception:
                pass

        return response


def _anonymous_user():
    """Return an AnonymousUser instance."""
    from django.contrib.auth.models import AnonymousUser
    return AnonymousUser()
