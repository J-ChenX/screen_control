// Keep the legacy SPA inside bridge file/desktop pages:
// 1. Single homepage: / (always loaded as a full document, never bridge SPA Overview)
// 2. Desktop views: /devices/{lerrem,jiang-chenx}/desktop, /devices/nix/desktop, /devices/echova/main-screen.html
// 3. File views: /devices/{lerrem,echova,nix,jiang-chenx}/files
// 4. SyncClipboard: /clipboard.html (full document)
// Any other path (/settings/security, /login, /, unknown) hard-navigates to /.
(() => {
    const filePattern = /^\/devices\/(?:lerrem|echova|nix|jiang-chenx)\/files\/?$/;
    const nativeDesktopRedirects = new Map([
        ["/devices/lerrem/desktop", "/devices/lerrem/desktop"],
        ["/devices/jiang-chenx/desktop", "/devices/jiang-chenx/desktop"],
        ["/devices/nix/desktop", "/devices/nix/desktop"],
        ["/devices/echova/desktop", "/devices/echova/main-screen.html"],
    ]);

    function resolveHardTarget(pathname) {
        const clean = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
        if (clean === "/clipboard.html") return clean;
        if (nativeDesktopRedirects.has(clean)) {
            return nativeDesktopRedirects.get(clean);
        }
        if (filePattern.test(pathname)) {
            return null;
        }
        return "/";
    }

    function hardNavigate(target, replace = false) {
        document.documentElement.style.visibility = "hidden";
        if (replace) location.replace(target);
        else location.assign(target);
    }

    const initialTarget = resolveHardTarget(location.pathname);
    if (initialTarget) {
        hardNavigate(initialTarget, true);
        return;
    }

    function wrapHistory(method) {
        const original = history[method].bind(history);
        history[method] = (state, unused, url) => {
            const next = new URL(url ?? location.href, location.href);
            if (next.origin === location.origin) {
                const target = resolveHardTarget(next.pathname);
                if (target) {
                    hardNavigate(target, method === "replaceState");
                    return;
                }
            }
            original(state, unused, url);
        };
    }

    wrapHistory("pushState");
    wrapHistory("replaceState");

    window.addEventListener("popstate", () => {
        const target = resolveHardTarget(location.pathname);
        if (target) {
            hardNavigate(target, true);
        }
    });
})();
