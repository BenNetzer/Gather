// Sign-in via Neon Auth (Better Auth REST API). Only posting an event needs an account.
// The session is an HttpOnly cookie on the auth server; here we only keep a short-lived JWT in memory.
window.GatherAuth = (function () {
  const cfg = window.GATHER_CONFIG || {};
  const enabled = Boolean(cfg.NEON_AUTH_URL); // demo mode has no accounts
  const VERIFIER = "neon_auth_session_verifier"; // added to the URL when Google redirects back

  let user = null;
  let jwt = null;
  let jwtExpires = 0;
  const listeners = [];

  async function call(path, body) {
    const opts = { credentials: "include" };
    if (body) {
      opts.method = "POST";
      opts.headers = { "Content-Type": "application/json" };
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(cfg.NEON_AUTH_URL + path, opts);
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const err = new Error((data && data.message) || "Neon Auth " + res.status);
      err.code = data && data.code;
      err.status = res.status;
      throw err;
    }
    return { data, headers: res.headers };
  }

  function setJwt(token) {
    jwt = token || null;
    jwtExpires = 0;
    if (!jwt) return;
    try {
      const part = jwt.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
      jwtExpires = JSON.parse(atob(part)).exp * 1000;
    } catch (e) { /* unreadable → fetched again next time */ }
  }

  async function refresh(query) {
    const { data, headers } = await call("/get-session" + (query || ""));
    user = (data && data.user) || null;
    setJwt(user ? headers.get("set-auth-jwt") : null);
    listeners.forEach((fn) => fn(user));
    return user;
  }

  async function init() {
    if (!enabled) return null;
    const url = new URL(location.href);
    const verifier = url.searchParams.get(VERIFIER);
    try {
      await refresh(verifier ? `?${VERIFIER}=${encodeURIComponent(verifier)}` : "");
    } catch (e) {
      console.error(e); // browsing still works without the auth server
    }
    if (verifier) {
      url.searchParams.delete(VERIFIER);
      history.replaceState(null, "", url);
    }
    return user;
  }

  // JWT for the Data API, or null when nobody is signed in.
  async function token() {
    if (jwt && Date.now() < jwtExpires - 60000) return jwt;
    await refresh();
    if (user && !jwt) setJwt((await call("/token")).data.token);
    return jwt;
  }

  async function afterSignIn() {
    if (!(await refresh())) {
      const err = new Error("session cookie was not kept");
      err.code = "NO_SESSION";
      throw err;
    }
  }

  async function signIn(email, password) {
    await call("/sign-in/email", { email, password });
    await afterSignIn();
  }

  async function signUp(name, email, password) {
    await call("/sign-up/email", { name, email, password });
    await afterSignIn();
  }

  async function signInWithGoogle() {
    const callbackURL = location.origin + location.pathname;
    const { data } = await call("/sign-in/social", { provider: "google", callbackURL });
    location.assign(data.url);
  }

  async function signOut() {
    await call("/sign-out", {});
    user = null;
    setJwt(null);
    listeners.forEach((fn) => fn(user));
  }

  return {
    enabled,
    init,
    token,
    signIn,
    signUp,
    signInWithGoogle,
    signOut,
    user: () => user,
    onChange: (fn) => listeners.push(fn),
  };
})();
