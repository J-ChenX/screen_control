// Exercise the assembled page only. No desktop session or real agent traffic.
const {chromium} = require("@playwright/test");
const assert = require("node:assert/strict");
const path = require("node:path");
const root = path.resolve(process.argv[2]);

async function verify(browser, width) {
    const page = await browser.newPage({viewport:{width, height:960}});
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", err => errors.push(err.message));
    const devices = ["nix", "lerrem", "echova", "jiang-chenx"].map(id => ({id, state:"online", platform:id === "jiang-chenx" ? "Windows" : "Linux"}));
    let queries = 0;
    let registered = true;
    const revision = "a".repeat(40);
    const sha256 = "b".repeat(64);
    await page.route("**/*", route => {
        const req = route.request();
        const {origin, pathname} = new URL(req.url());
        assert.equal(origin, "http://localhost:8445");
        const ok = data => route.fulfill({json:{data}});
        if (pathname === "/api/v1/control/snapshot") return ok({devices});
        if (pathname === "/api/v1/identity/device") return ok(registered ? {deviceId:"nix"} : {});
        if (pathname === "/api/v1/network/tests") return ok({state:"idle"});
        if (pathname === "/api/v1/versions") {
            assert.equal(req.method(), "POST");
            assert.equal(req.postData(), null);
            queries++;
            if (queries === 2) return route.fulfill({status:404, body:"not found"});
            return ok({checked:new Date().toISOString(), portal:{version:"0.2.0",revision}, agents:{
                nix:{status:"ok", build:{version:"0.2.0",revision,sha256}},
                lerrem:{status:"unsupported"}, echova:{status:"unreachable"},
                "jiang-chenx":{status:"ok", build:{version:"0.2.1-rc.1",revision:revision+"-dirty",sha256}},
            }});
        }
        assert.ok(!pathname.startsWith("/api/"), "unexpected API request " + pathname);
        return route.fulfill({path:path.join(root, pathname === "/" ? "index.html" : pathname)});
    });
    await page.goto("http://localhost:8445/");
    const button = page.locator("#check-versions");
    const report = page.locator("#version-report");
    const boxes = page.locator(".agent-build");
    assert.match(await page.locator("html").getAttribute("data-version"), /^\d+\.\d+\.\d+/);
    assert.equal(queries, 0);
    await button.click();
    await report.filter({hasText:"2 / 4"}).waitFor();
    assert.match(await report.textContent(), /与页面构建不同/);
    assert.match(await boxes.nth(0).textContent(), /旧版未提供版本/);
    assert.match(await boxes.nth(1).textContent(), /服务不可达/);
    assert.match(await boxes.nth(3).textContent(), /含本地改动.*与门户版本不同/);
    const local = page.locator('[data-device="nix"]');
    await local.locator("summary").click();
    assert.match(await local.locator("code").innerText(), new RegExp(sha256));
    assert.equal(await local.locator(".open").getAttribute("href"), null);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await button.click();
    await report.filter({hasText:"查询失败"}).waitFor();
    assert.equal(await page.locator(".agent-build:visible").count(), 0);
    await button.click();
    await report.filter({hasText:"2 / 4"}).waitFor();
    registered = false;
    await page.evaluate(() => window.dispatchEvent(new Event("pageshow")));
    await report.waitFor({state:"hidden"});
    assert.ok(await button.isDisabled());
    assert.equal(await page.locator(".agent-build:visible").count(), 0);
    assert.deepEqual(errors, []);
    await page.close();
}

(async () => {
    const browser = await chromium.launch();
    try {
        for (const width of [1240, 390, 320]) await verify(browser, width);
        console.log("四机版本查询、旧端、混合版本、请求失败、身份失效与窄屏通过");
    } finally {
        await browser.close();
    }
})().catch(error => {console.error(error); process.exitCode = 1;});
