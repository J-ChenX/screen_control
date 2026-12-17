// 在组装后的门户中复现 Windows 探针缺失、慢中继与恢复。隔离全部网络和桌面操作。
const {chromium} = require("@playwright/test");
const assert = require("node:assert/strict");
const path = require("node:path");

const ids = ["lerrem", "echova", "nix", "jiang-chenx"];
const local = "jiang-chenx";
function snapshot(mode) {
    const results = [];
    for (const source of ids) {
        for (const target of ids) {
            if (source === target) continue;
            const edge = {source, target, path:"internet", attempts:5, responses:5, rttMs:9.1};
            if (mode === 0 && source === local) {
                Object.assign(edge, {path:"unavailable", attempts:0, responses:0, rttMs:undefined});
            } else if ([source,target].includes(local) && [source,target].includes("lerrem")) {
                if (mode === 0) Object.assign(edge, {path:"timeout", responses:0, rttMs:undefined});
                if (mode === 1) Object.assign(edge, {path:"derp", rttMs:1720});
                if (mode === 2) edge.initialRelay = true;
            }
            results.push(edge);
        }
    }
    const when = new Date(Date.UTC(2026,0,1,0,mode)).toISOString();
    return {state:"complete", results, startedAt:when, completedAt:when};
}

async function verify(browser, root, width) {
    const page = await browser.newPage({viewport:{width, height:860}});
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let mode = 0;
    await page.route("**/*", route => {
        const req = route.request();
        const {origin, pathname} = new URL(req.url());
        assert.equal(origin,"http://localhost:8445");
        if (!pathname.startsWith("/api/")) {
            return route.fulfill({path:path.join(root, pathname === "/" ? "index.html" : pathname)});
        }
        let data;
        if (pathname === "/api/v1/identity/device") data = {deviceId:local};
        else if (pathname === "/api/v1/control/snapshot") data = {devices:ids.map(id => ({id,state:"online"}))};
        else {
            assert.equal(pathname,"/api/v1/network/tests");
            if (req.method() === "POST") {
                assert.deepEqual(req.postDataJSON(), {});
                mode++;
                data = {state:"running"};
            } else data = snapshot(mode);
        }
        return route.fulfill({json:{data}});
    });
    await page.goto("http://localhost:8445/");
    const status = page.locator("#network-status");
    const summary = page.locator("#network-summary");
    const rows = page.locator("#network tbody tr");
    await status.filter({hasText:"未收到 Windows 的探测结果"}).waitFor({timeout:5000});
    assert.equal(await rows.count(),6);
    assert.equal(await summary.textContent(),"3 组直连 · 1 组探测超时 · 2 组路径待确认");
    assert.match(await rows.first().locator(".path-state").getAttribute("title"), /Windows → lerrem 无探测结果\nlerrem → Windows 末次超时/);
    assert.match(await page.locator('[data-device="nix"] .meta').textContent(),/9.1 ms（单向）/);
    assert.match(await page.locator("#summary").textContent(),/4 \/ 4/);
    await page.locator('[data-scope="local"]').click();
    assert.equal(await rows.count(),3);
    await page.locator("#run-network").click();
    await summary.filter({hasText:"1 组中继"}).waitFor({timeout:5000});
    assert.doesNotMatch(await status.textContent(), /未收到/);
    assert.match(await rows.first().locator(".path-state").getAttribute("title"),/DERP 中继（收到 5\/5 次响应）/);
    await page.locator('[data-scope="all"]').click();
    await page.locator("#run-network").click();
    await summary.filter({hasText:"全部 6 组直连"}).waitFor({timeout:5000});
    assert.equal(await rows.count(),6);
    assert.equal(await page.locator(".path-state.direct").count(),6);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
    assert.deepEqual(errors,[]);
    await page.close();
}
(async () => {
    const browser = await chromium.launch();
    try {
        for (const width of [1200,390]) await verify(browser, path.resolve(process.argv[2]), width);
        console.log("双向检测与恢复显示通过，宽度 1200 和 390");
    } finally {
        await browser.close();
    }
})().catch(err => { console.error(err); process.exitCode=1; });
