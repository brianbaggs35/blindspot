// Runs in the page before any of its own script. It only records; it changes nothing the
// page sees. b.browser reads the record back with `collect.js`.
(() => {
  const seen = (window.__blindspot = { sinks: [], sockets: [], sources: [], listeners: 0 });
  const note = (sink, value) => {
    if (seen.sinks.length >= 100) return;
    seen.sinks.push({ sink, value: String(value).slice(0, 200) });
  };
  const wrapSetter = (proto, name, label) => {
    const d = Object.getOwnPropertyDescriptor(proto, name);
    if (!d || !d.set) return;
    Object.defineProperty(proto, name, {
      ...d,
      set(v) {
        note(label, v);
        return d.set.call(this, v);
      },
    });
  };
  wrapSetter(Element.prototype, "innerHTML", "innerHTML");
  wrapSetter(Element.prototype, "outerHTML", "outerHTML");
  const write = document.write;
  document.write = function (...a) {
    note("document.write", a.join(""));
    return write.apply(this, a);
  };
  const ev = window.eval;
  window.eval = function (s) {
    note("eval", s);
    return ev.call(this, s);
  };
  const Fn = window.Function;
  window.Function = new Proxy(Fn, {
    construct(t, a) {
      note("Function", a.join(","));
      return Reflect.construct(t, a);
    },
  });
  for (const name of ["setTimeout", "setInterval"]) {
    const orig = window[name];
    window[name] = function (f, ...rest) {
      if (typeof f === "string") note(name, f);
      return orig.call(this, f, ...rest);
    };
  }
  const WS = window.WebSocket;
  window.WebSocket = new Proxy(WS, {
    construct(t, a) {
      seen.sockets.push(String(a[0]));
      return Reflect.construct(t, a);
    },
  });
  const ES = window.EventSource;
  if (ES)
    window.EventSource = new Proxy(ES, {
      construct(t, a) {
        seen.sources.push(String(a[0]));
        return Reflect.construct(t, a);
      },
    });
  const add = window.addEventListener;
  window.addEventListener = function (type, ...rest) {
    if (type === "message") seen.listeners += 1;
    return add.call(this, type, ...rest);
  };
})();
