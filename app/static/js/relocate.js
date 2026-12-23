// When the laptop's internet address changes (a tunnel was replaced), a page that is already
// open keeps asking the old, dead address. Ask the relay where the laptop is now and move
// there, keeping the guest's token in the address fragment (never sent to any server).
// Added 24 Dec 2026. Works without AbortSignal.timeout (iPhones before iOS 16).
(function () {
  "use strict";
  function answers(base, ms) {
    return new Promise(function (resolve) {
      var done = false, ctl = null;
      try { ctl = new AbortController(); } catch (e) { /* very old browser */ }
      var timer = setTimeout(function () { if (!done) { done = true; if (ctl) ctl.abort(); resolve(false); } }, ms);
      fetch(base + "/healthz", ctl ? { signal: ctl.signal, cache: "no-store" } : { cache: "no-store" })
        .then(function (r) { if (!done) { done = true; clearTimeout(timer); resolve(r.ok); } })
        .catch(function () { if (!done) { done = true; clearTimeout(timer); resolve(false); } });
    });
  }
  var busy = false;
  // relay: the relay's origin; publicId: the event; path: where to land, e.g. "/g#g=..."
  window.snapRelocate = function (relay, publicId, path) {
    if (busy || !relay || !publicId || relay === location.origin) return Promise.resolve(false);
    busy = true;
    return fetch(relay + "/api/where/" + encodeURIComponent(publicId), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : { addresses: [] }; })
      .then(function (body) {
        var others = (body.addresses || []).filter(function (a) { return a !== location.origin; });
        var tryNext = function (i) {
          if (i >= others.length) return false;
          return answers(others[i], 5000).then(function (ok) {
            if (ok) { location.replace(others[i] + path); return true; }
            return tryNext(i + 1);
          });
        };
        return tryNext(0);
      })
      .catch(function () { return false; })
      .then(function (moved) { busy = false; return moved; });
  };
})();
