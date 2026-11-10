(function() {
  'use strict';

  var INACTIVITY_LIMIT = 4 * 60 * 1000;
  var WARNING_DURATION = 5;
  var PING_INTERVAL = 30 * 1000;

  var lastActivity = Date.now();
  var inactivityTimer = null;
  var warningInterval = null;
  var countdownValue = WARNING_DURATION;
  var warningShown = false;
  var pingTimer = null;

  var isAdminPortal = window.location.pathname.indexOf('/admin') === 0
    && window.location.pathname.indexOf('/admin/login') !== 0;
  var isInternalPortal = window.location.pathname.indexOf('/internal') === 0
    && window.location.pathname.indexOf('/internal/login') !== 0;

  if (!isAdminPortal && !isInternalPortal) {
    return;
  }

  function getCookie(name) {
    var value = '; ' + document.cookie;
    var parts = value.split('; ' + name + '=');
    if (parts.length === 2) return parts.pop().split(';').shift();
    return null;
  }

  function saveCurrentUrl() {
    try {
      sessionStorage.setItem('post_login_redirect', window.location.href);
    } catch (e) {
      try {
        localStorage.setItem('post_login_redirect', window.location.href);
      } catch (e2) {}
    }
  }

  function pingServer() {
    if (warningShown) return;
    fetch('/', {
      method: 'HEAD',
      credentials: 'same-origin',
      cache: 'no-store'
    }).catch(function() {});
  }

  function buildModalHtml() {
    return '' +
      '<div id="sessionTimeoutOverlay" style="position:fixed;inset:0;background:rgba(15,23,42,0.75);z-index:999999;display:flex;align-items:center;justify-content:center;backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px);animation:stFadeIn .2s ease;">' +
        '<div id="sessionTimeoutModal" style="background:#fff;border-radius:16px;box-shadow:0 25px 50px -12px rgba(0,0,0,0.25);max-width:440px;width:90%;padding:2rem;position:relative;overflow:hidden;animation:stSlideUp .25s ease;">' +
          '<div style="position:absolute;top:0;left:0;right:0;height:4px;background:linear-gradient(90deg,#ef4444,#f59e0b,#ef4444);background-size:200% 100%;animation:stShimmer 1s linear infinite;"></div>' +
          '<div style="display:flex;flex-direction:column;align-items:center;text-align:center;">' +
            '<div style="width:64px;height:64px;border-radius:50%;background:linear-gradient(135deg,#fef3c7,#fee2e2);display:flex;align-items:center;justify-content:center;margin-bottom:1rem;">' +
              '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#dc2626" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
                '<circle cx="12" cy="12" r="10"></circle>' +
                '<polyline points="12 6 12 12 16 14"></polyline>' +
              '</svg>' +
            '</div>' +
            '<h2 style="font-size:1.35rem;font-weight:700;color:#0f172a;margin:0 0 .5rem;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',sans-serif;">Session Expiring Soon</h2>' +
            '<p style="color:#64748b;font-size:.92rem;margin:0 0 1.25rem;line-height:1.5;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',sans-serif;">You have been inactive for over 4 minutes. For your security, you will be logged out automatically in:</p>' +
            '<div id="sessionCountdown" style="font-size:3rem;font-weight:800;color:#dc2626;font-family:\'SF Mono\',Menlo,Consolas,monospace;margin-bottom:1.25rem;line-height:1;animation:stPulse 1s ease-in-out infinite;">' +
              WARNING_DURATION +
            '</div>' +
            '<p style="color:#475569;font-size:.82rem;margin:0 0 1.5rem;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',sans-serif;">Click <strong>"Stay Logged In"</strong> to continue your session.</p>' +
            '<button id="sessionStayBtn" type="button" style="background:linear-gradient(135deg,#2563eb,#1d4ed8);color:#fff;border:none;border-radius:10px;padding:.75rem 2rem;font-size:.95rem;font-weight:600;cursor:pointer;transition:all .2s ease;box-shadow:0 4px 14px rgba(37,99,235,0.35);font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',sans-serif;">Stay Logged In</button>' +
          '</div>' +
        '</div>' +
      '</div>' +
      '<style>' +
        '@keyframes stFadeIn{from{opacity:0}to{opacity:1}}' +
        '@keyframes stSlideUp{from{opacity:0;transform:translateY(20px)}to{opacity:1;transform:translateY(0)}}' +
        '@keyframes stPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.08)}}' +
        '@keyframes stShimmer{0%{background-position:0% 0}100%{background-position:200% 0}}' +
      '</style>';
  }

  function showWarning() {
    if (warningShown) return;
    warningShown = true;
    countdownValue = WARNING_DURATION;

    var wrapper = document.createElement('div');
    wrapper.innerHTML = buildModalHtml();
    document.body.appendChild(wrapper.firstElementChild);
    document.body.style.overflow = 'hidden';

    var countdownEl = document.getElementById('sessionCountdown');
    var stayBtn = document.getElementById('sessionStayBtn');
    var overlay = document.getElementById('sessionTimeoutOverlay');

    if (stayBtn) {
      stayBtn.addEventListener('click', function(e) {
        e.preventDefault();
        e.stopPropagation();
        stayLoggedIn();
      });
    }

    warningInterval = setInterval(function() {
      countdownValue--;
      if (countdownEl) {
        countdownEl.textContent = countdownValue;
      }
      if (countdownValue <= 0) {
        clearInterval(warningInterval);
        performLogout();
      }
    }, 1000);
  }

  function removeWarning() {
    var overlay = document.getElementById('sessionTimeoutOverlay');
    if (overlay) overlay.remove();
    document.body.style.overflow = '';
    if (warningInterval) {
      clearInterval(warningInterval);
      warningInterval = null;
    }
    warningShown = false;
  }

  function stayLoggedIn() {
    removeWarning();
    resetActivity();
    pingServer();
  }

  function performLogout() {
    saveCurrentUrl();

    var csrftoken = getCookie('csrftoken');
    // Use the relative path only — an absolute URL in ?next= can confuse
    // the CSRF middleware when the Host header changes (tunnel, proxy, etc.)
    var currentPath = window.location.pathname + window.location.search;
    var logoutUrl;
    var loginRedirect;

    if (isAdminPortal) {
      logoutUrl     = '/admin/logout/';
      loginRedirect = '/admin/login/?timeout=1&next=' + encodeURIComponent(currentPath);
    } else {
      logoutUrl     = '/logout/';
      loginRedirect = '/internal/login/?timeout=1&next=' + encodeURIComponent(currentPath);
    }

    // Use fetch for the logout POST so the browser never submits the old
    // CSRF token via a form — it just reads the Set-Cookie on the response
    // and the subsequent navigation to the login page gets the fresh token.
    var body = new URLSearchParams();
    body.append('csrfmiddlewaretoken', csrftoken || '');
    body.append('next', loginRedirect);

    fetch(logoutUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRFToken': csrftoken || '' },
      body: body,
    })
    .catch(function() {})  // network error — still navigate away
    .finally(function() {
      // replace() so the back button doesn't return to the authenticated page
      window.location.replace(loginRedirect);
    });
  }

  function resetActivity() {
    lastActivity = Date.now();
    if (inactivityTimer) {
      clearTimeout(inactivityTimer);
    }
    inactivityTimer = setTimeout(showWarning, INACTIVITY_LIMIT);
  }

  function activityHandler() {
    if (warningShown) return;
    resetActivity();
  }

  var events = ['mousemove', 'keydown', 'mousedown', 'click', 'scroll', 'touchstart', 'wheel'];
  events.forEach(function(evt) {
    document.addEventListener(evt, activityHandler, { passive: true });
  });

  resetActivity();
  pingTimer = setInterval(pingServer, PING_INTERVAL);

  window.addEventListener('beforeunload', function() {
    if (inactivityTimer) clearTimeout(inactivityTimer);
    if (warningInterval) clearInterval(warningInterval);
    if (pingTimer) clearInterval(pingTimer);
  });
})();
