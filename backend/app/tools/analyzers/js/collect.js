// Read at the end of a page load by b.browser: what the page left behind.
(function collect() {
  return {
    seen: window.__blindspot || { sinks: [], sockets: [], sources: [], listeners: 0 },
    local: Object.keys(localStorage),
    session: Object.keys(sessionStorage),
    url: location.href,
    hash: location.hash,
    search: location.search,
  };
})();
