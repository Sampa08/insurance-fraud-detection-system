(function() {
  'use strict';

  var params = new URLSearchParams(window.location.search);
  var isTimeout = params.get('timeout') === '1';

  var SUPERUSER_ONLY_PREFIXES = [
    '/internal/admin/users/',
    '/internal/admin/garages/',
    '/internal/admin/part-pricing/',
    '/internal/admin/submission-config/',
    '/admin/auth/'
  ];

  function isAdminOnlyUrl(urlStr) {
    try {
      var url = new URL(urlStr, window.location.origin);
      var path = url.pathname;
      for (var i = 0; i < SUPERUSER_ONLY_PREFIXES.length; i++) {
        if (path.indexOf(SUPERUSER_ONLY_PREFIXES[i]) === 0) {
          return true;
        }
      }
      if (path.indexOf('/delete/') !== -1 || path.indexOf('/bulk-delete/') !== -1) {
        return true;
      }
    } catch (e) {}
    return false;
  }

  function clearRedirectStorage() {
    try {
      sessionStorage.removeItem('post_login_redirect');
    } catch (e) {}
    try {
      localStorage.removeItem('post_login_redirect');
    } catch (e2) {}
  }

  function insertTimeoutBanner() {
    if (!isTimeout) return;
    try {
      var bannerHtml = '' +
        '<div id="sessionTimeoutBanner" style="background:#fef3c7;border-left:4px solid #f59e0b;border-radius:8px;padding:.75rem 1rem;margin:1rem 0;display:flex;align-items:flex-start;gap:.6rem;">' +
          '<svg style="color:#d97706;width:18px;height:18px;margin-top:.1rem;flex-shrink:0;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>' +
          '<div>' +
            '<strong style="color:#92400e;font-size:.85rem;">Session timed out</strong>' +
            '<p style="color:#78350f;font-size:.8rem;margin:.15rem 0 0;line-height:1.45;">You were logged out due to 5 minutes of inactivity. Please sign in again to continue where you left off.</p>' +
          '</div>' +
        '</div>';

      var target = null;
      var form = document.querySelector('form#login-form, form[method="post"][action*="login"], form#loginForm');
      if (form && form.parentNode) {
        target = form.parentNode;
        target.insertBefore((new DOMParser()).parseFromString(bannerHtml, 'text/html').body.firstElementChild, form);
      } else {
        var content = document.querySelector('.content, #content, .main');
        if (content) {
          content.insertAdjacentHTML('afterbegin', bannerHtml);
        } else if (document.body) {
          var temp = document.createElement('div');
          temp.innerHTML = bannerHtml;
          var first = temp.firstElementChild;
          if (first && document.body.firstChild) {
            document.body.insertBefore(first, document.body.firstChild);
          } else if (first) {
            document.body.appendChild(first);
          }
        }
      }
    } catch (e) {}
  }

  function fillNextFromStorage() {
    var nextFields = document.querySelectorAll('input[type="hidden"][name="next"]');
    var nextField = null;
    for (var i = 0; i < nextFields.length; i++) {
      if (!nextFields[i].value) {
        nextField = nextFields[i];
        break;
      }
    }
    if (!nextField) {
      var forms = document.querySelectorAll('form');
      for (var j = 0; j < forms.length; j++) {
        var f = forms[j];
        if (f.querySelector('input[name="username"]') && f.querySelector('input[name="password"]')) {
          var existing = f.querySelector('input[name="next"]');
          if (!existing) {
            var ni = document.createElement('input');
            ni.type = 'hidden';
            ni.name = 'next';
            f.insertBefore(ni, f.firstChild);
            nextField = ni;
            break;
          }
        }
      }
    }

    if (nextField && !nextField.value) {
      try {
        var stored = sessionStorage.getItem('post_login_redirect')
                  || localStorage.getItem('post_login_redirect');
        if (stored) {
          try {
            var url = new URL(stored);
            if (url.host === window.location.host && !isAdminOnlyUrl(stored)) {
              nextField.value = stored;
            }
          } catch (err) {}
        }
      } catch (err) {}
    }

    clearRedirectStorage();
  }

  function bindFormSubmitCleanup() {
    var forms = document.querySelectorAll('form');
    for (var i = 0; i < forms.length; i++) {
      var f = forms[i];
      if (f.querySelector('input[name="username"]') && f.querySelector('input[name="password"]')) {
        f.addEventListener('submit', clearRedirectStorage, { once: true, passive: true });
      }
    }
  }

  function init() {
    insertTimeoutBanner();
    fillNextFromStorage();
    bindFormSubmitCleanup();
    setTimeout(clearRedirectStorage, 500);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

