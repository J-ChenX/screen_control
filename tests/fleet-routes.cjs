// Verify the assembled portal with a synthetic inventory. Never acquire a real lease.
const {chromium} = require("@playwright/test");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");

const origin = "http://localhost:8445";
const devices = ["echova", "nix", "lerrem", "jiang-chenx"];
const root = path.resolve(process.argv[2]);

async function verify(browser, width) {
    const page = await browser.newPage({viewport: {width, height: 820}, serviceWorkers: "block"});
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const sessions = [];
    let source;
    await page.route("**/*", route => {
        const req = route.request();
        const url = new URL(req.url());
        const p = url.pathname;
        if (url.origin !== origin) throw Error("Unexpected external request");
        if (p.startsWith("/api/v1/wayland/")) {
            sessions.push([req.method(), p]);
            return route.fulfill({status: 403, body: ""});
        }
        const ok = data => route.fulfill({json: {data}});
        if (p === "/api/v1/identity/device") return ok({deviceId: source});
        if (p === "/api/v1/control/snapshot") return ok({devices:devices.map(id => ({id, state:"online"}))});
        if (p === "/api/v1/network/tests") return ok({state: "idle", results: []});
        if (p.startsWith("/api/")) throw Error("Unexpected API request " + p);
        const file = path.join(root, p === "/" ? "index.html" : p);
        return route.fulfill({path:file, ...(p.endsWith("/desktop") ? {contentType:"text/html"} : {})});
    });
    for (const [i, id] of devices.entries()) {
        source = devices[(i+1) % devices.length];
        const base = "/devices/" + id + "/";
        const href = base + (id === "echova" ? "main-screen.html" : "desktop");
        await page.goto(origin);
        await page.locator('#health[data-tone="good"]').waitFor({state:"attached"});
        assert.equal(await page.locator('[data-device="' + source + '"] .open').getAttribute("href"), null);
        const row = page.locator('[data-device="' + id + '"]');
        assert.equal(await row.locator(".files-link").getAttribute("href"), base + "files");
        assert.equal(await row.locator(".open").getAttribute("href"), href);
        const files = fs.readFileSync(path.join(root, base, "files"), "utf8");
        assert.match(files, /src="\/wayland-navigation.js"/);
        const asset = files.match(/src="(\/assets\/[^"]+\.js)"/);
        assert.ok(asset && fs.existsSync(path.join(root, asset[1])));
        await row.locator(".open").click();
        await page.waitForURL(origin + href);
        await page.locator('#notice[data-tone="error"]').waitFor();
        assert.deepEqual(sessions, [["POST", "/api/v1/wayland/" + id + "/session"]]);
        sessions.length = 0;
        assert.equal(await page.locator("html").getAttribute("data-portal-target"), id);
        assert.equal(await page.locator("#viewer-back").getAttribute("href"), "/");
        assert.deepEqual(await page.locator("#viewer a.legacy").evaluateAll(links =>
            links.map(a => a.getAttribute("href"))), [base + "files", base + "files"]);
        assert.equal(await page.locator("#start").isEnabled(), true);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
    // A bookmark must wait for its owner to choose Connect.
    await page.goto(origin + "/devices/echova/main-screen.html");
    assert.equal(await page.locator("#start").isVisible(), true);
    assert.deepEqual(sessions, []);
    assert.deepEqual(errors, []);
    await page.close();
}

(async () => {
    const browser = await chromium.launch();
    try {
        for (const width of [1240, 390]) await verify(browser, width);
        console.log("四机页面、文件链接和拒绝租约后的返回入口通过，宽度 1240 和 390");
    } finally {
        await browser.close();
    }
})().catch(error => {console.error(error); process.exitCode = 1;});
