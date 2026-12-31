/*
 * V2API — the one fetch wrapper for /api/v1 (Fresh Start Phase 1).
 * Speaks the hdc.services.api_common envelope:
 *   { ok:true, data, meta }  /  { ok:false, error:{code,message} }
 * Mutations carry the CSRF token in the X-CSRFToken header, which
 * hdc.extensions._csrf_protect accepts.
 */
(function () {
  'use strict';

  function csrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? (meta.getAttribute('content') || '') : '';
  }

  function request(path, opts) {
    opts = opts || {};
    var method = (opts.method || 'GET').toUpperCase();
    var headers = { 'Accept': 'application/json' };
    if (opts.headers) {
      Object.keys(opts.headers).forEach(function (k) { headers[k] = opts.headers[k]; });
    }
    var init = { method: method, headers: headers, credentials: 'same-origin' };
    if (opts.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    if (method !== 'GET') headers['X-CSRFToken'] = csrfToken();
    return fetch('/api/v1' + path, init).then(function (resp) {
      return resp.json().catch(function () { return null; }).then(function (payload) {
        if (!resp.ok || !payload || payload.ok !== true) {
          var message = (payload && payload.error && payload.error.message)
            || ('Request failed (' + resp.status + ')');
          var err = new Error(message);
          err.code = (payload && payload.error && payload.error.code) || ('http_' + resp.status);
          err.status = resp.status;
          throw err;
        }
        return payload;
      });
    });
  }

  window.V2API = {
    request: request,
    get: function (path) { return request(path); },
    post: function (path, body) { return request(path, { method: 'POST', body: body }); },
    list: function (path, params) {
      var qs = '';
      if (params) {
        var parts = [];
        Object.keys(params).forEach(function (k) {
          if (params[k] !== undefined && params[k] !== null && params[k] !== '') {
            parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(params[k]));
          }
        });
        if (parts.length) qs = '?' + parts.join('&');
      }
      return request(path + qs);
    }
  };
})();
