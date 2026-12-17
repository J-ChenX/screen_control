// Run against an assembled fleet directory with Playwright and Chromium.
// All navigations and API requests stay inside Playwright's request interceptor.
const {chromium} = require("@playwright/test");
const assert = require("node:assert/strict");
const path = require("node:path");

async function test(browser, root, width) {
    const page = await browser.newPage({viewport: {width, height: 820}});
    // Exercise both copy paths without ever touching the desktop clipboard.
    await page.addInitScript(modern => {
        Object.defineProperty(navigator, "clipboard", {value:modern ? {
            writeText:async text => { window.copied = text; }
        } : undefined});
        document.execCommand = name => {
            if (name !== "copy") return false;
            window.copied = window.getSelection().toString();
            return true;
        };
    }, width > 600);
    const ids = ["lerrem", "echova", "nix", "jiang-chenx"];
    const settings = {server:true, enabled:true, push:true, pull:true, history:true};
    const clients = Object.fromEntries(ids.map(id => [id, {settings, instances:1, direct:true}]));
    clients.lerrem = {...clients.lerrem, direct:false, proxy:true};
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    let status = 200;
    let current = {kind:"Text", id:"current", version:"v1", text:"<b>测试文本</b>\n第二行", size:32};
    const pixel = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
    const records = Array.from({length:146}, (_, i) => ({
        id:"row"+i, revision:0, kind:"Text", used:new Date(Date.UTC(2026,11,17,8,0)-i*365000),
        size:40+i, text:"会议记录 " + i
    }));
    Object.assign(records[0], current);
    Object.assign(records[1], {kind:"Image", needsData:true, text:"屏幕截图.png", size:1525838});
    Object.assign(records[2], {kind:"File", text:"新版本验收清单.pdf", size:16000});
    Object.assign(records[3], {starred:true, text:"检查远程桌面的画面比例、文件传输和剪贴板历史。"});
    Object.assign(records[4], {text:"test".repeat(900)});
    let requests = 0;
    let loads = 0;
    let limited = false;
    let writes = 0, reject = false;
    await page.route("**/*", async route => {
        const request = route.request();
        const url = new URL(request.url());
        assert.equal(url.origin, "http://localhost:8445");
        if (!url.pathname.startsWith("/api/")) {
            return route.fulfill({path:path.join(root, url.pathname === "/" ? "index.html" : url.pathname)});
        }
        const source = "jiang-chenx";
        if (url.pathname.startsWith("/api/v1/clipboard/")) requests++;
        if (["/api/v1/clipboard/copy","/api/v1/clipboard/delete"].includes(url.pathname)) {
            assert.equal(request.method(), "POST");
            const removed = url.pathname.endsWith("/delete");
            const input = request.postDataJSON();
            assert.equal(input.confirm, removed ? true : undefined);
            const index = records.findIndex(r => r.id === input.id);
            if (reject || index < 0 || input.revision !== records[index].revision) return route.fulfill({status:409,json:{}});
            const [record] = records.splice(index,1);
            writes++;
            record.revision++;
            record.used = new Date();
            if (!removed) {
                records.unshift(record);
                current = {...record,version:"action"+writes, image:record.kind==="Image" ? pixel : undefined};
            } else if (record.id === current.id) {
                current = {kind:"Empty",version:"action"+writes};
            }
            return route.fulfill({json:{data:{id:record.id,revision:record.revision,used:record.used,removed}}});
        }
        if (url.pathname === "/api/v1/clipboard/history") {
            assert.equal(request.method(), "POST");
            return route.fulfill({status:limited ? 502 : status,json:{data:records}});
        }
        if (url.pathname === "/api/v1/clipboard/preview") {
            loads++;
            assert.equal(request.postDataJSON().id, "row1");
            return route.fulfill({status, json:{data:{kind:"Image", image:pixel}}});
        }
        if (url.pathname === "/api/v1/clipboard/current") {
            assert.equal(request.method(), "POST");
            const data = request.postDataJSON().known === current.version ? {kind:"Unchanged"} : current;
            return route.fulfill({status,json:{data}});
        }
        if (url.pathname === "/api/v1/clipboard/status") {
            assert.equal(request.method(), "POST");
            assert.deepEqual(request.postDataJSON(), {});
            const snapshot = {checked:new Date(), clients, local:"challenge", gateway:"challenge"};
            return route.fulfill({status, json:{data:{source, snapshot}}});
        }
        const data = {
            "/api/v1/identity/device": {deviceId:source},
            "/api/v1/control/snapshot": {devices:ids.map(id => ({id, state:"online"}))},
            "/api/v1/network/tests": {state:"idle"}
        }[url.pathname];
        assert.ok(data);
        return route.fulfill({json:{data}});
    });
    await page.goto("http://localhost:8445/");
    await page.getByText("4 / 4 台在线").waitFor();
    const fits = async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await fits();
    await page.getByRole("link", {name:"剪贴板"}).click();
    await page.getByText("已连代理").waitFor();
    const rows = page.locator("#history-body tr");
    const privacy = page.locator("#privacy");
    const refresh = page.locator("#refresh");
    await page.getByText("146 条").waitFor();
    assert.equal(await rows.count(),146);
    assert.equal(await page.locator("details,.config,.advice").count(),0);
    assert.equal(await page.locator('.now:visible').count(),1);
    await page.locator("tr img[src]").first().waitFor();
    await fits();
    if (process.env.SCREENSHOTS) await page.screenshot({path:path.join(process.env.SCREENSHOTS, width+".png"), fullPage:true});
    assert.equal(await page.getByRole("button", {name:"查看",exact:true}).count(),0);
    await rows.first().locator(".excerpt").click();
    await page.locator("#text").waitFor();
    assert.equal(await page.locator("#text").textContent(), current.text);
    assert.equal(await page.locator("#text b").count(), 0);
    await page.locator("#copy").click();
    await page.getByText("已复制并移至顶部").waitFor();
    assert.equal(await page.evaluate(() => window.copied), current.text);
    await rows.nth(1).locator(".excerpt").click();
    await page.locator("#image").waitFor();
    await page.locator("#image").evaluate(img => img.decode());
    assert.ok(loads >= 2);
    await page.locator("#close").click();
    await page.locator('[data-type="star"]').click();
    assert.equal(await rows.count(),1);
    await page.locator('[data-type="file"]').click();
    assert.equal(await rows.count(),1);
    await page.locator('[data-type="all"]').click();
    await page.locator("#search").fill("会议记录 145");
    assert.equal(await rows.count(),1);
    await page.locator("#search").clear();
    await rows.last().locator(".excerpt").scrollIntoViewIfNeeded();
    await rows.last().locator(".excerpt").click();
    assert.equal(await page.locator("#text").textContent(), "会议记录 145");
    await page.locator("#close").click();
    current = {kind:"Image", id:"row1", version:"v2", image:pixel};
    await refresh.click();
    await page.locator('tr[data-current="true"][data-key="row1"]').waitFor({state:"attached"});
    assert.equal(await rows.count(),146);
    assert.ok(await page.locator(".history-table").evaluate(t => t.scrollTop > 4000));
    const before = await rows.last().evaluate(row=>row.getBoundingClientRect().top);
    current = {kind:"Text", id:"incoming", version:"in", text:"新到达的记录"};
    await refresh.click();
    await page.getByText("147 条").waitFor();
    const after = await rows.last().evaluate(row=>row.getBoundingClientRect().top);
    assert.ok(Math.abs(before-after)<2);
    current = {kind:"Image", id:"row1", version:"v2", image:pixel};
    await privacy.click();
    assert.equal(await page.locator("#text").textContent(), "");
    assert.equal(await rows.count(),0);
    const paused = requests;
    await page.waitForTimeout(2100);
    assert.equal(requests,paused);
    await privacy.click();
    await page.getByText("146 条").waitFor();
    current = {kind:"File", id:"new", version:"v3", text:"样例文件.txt"};
    await page.getByText("样例文件.txt").waitFor({timeout:5000});
    assert.equal(await page.locator("#image").getAttribute("src"), null);
    assert.equal(await page.getByText("已连接", {exact:true}).count(), 3);
    assert.equal(await rows.count(),147);
    await page.getByText("Jiang_ChenX（本机）").waitFor();
    await fits();
    clients.nix = null;
    clients.echova = {...clients.echova, settings:{...settings, push:false}};
    limited = true;
    await refresh.click();
    await page.getByText("未取得状态").waitFor();
    await page.getByText("仅接收").waitFor();
    await page.getByText(/暂时无法读取同步历史/).waitFor();
    limited = false;
    status = 403;
    await refresh.click();
    await page.getByRole("alert").waitFor();
    await page.getByText(/仅限四台登记电脑/).waitFor();
    assert.equal(await rows.count(),0);
    assert.equal(await page.getByText("已连接", {exact:true}).count(), 0);
    status = 200;
    await refresh.click();
    await page.getByText("仅接收").waitFor();
    await page.getByText("147 条").waitFor();
    await rows.last().locator(".copy-row").click();
    await page.locator('tr[data-current="true"][data-key="row145"]').waitFor();
    assert.equal(await rows.first().getAttribute("data-key"),"row145");
    assert.equal(await page.evaluate(()=>window.copied),"会议记录 145");
    assert.equal(await page.locator(".history-table").evaluate(t=>t.scrollTop),0);
    await page.getByText("146 条").waitFor();
    await rows.first().locator(".copy-row").click();
    await page.waitForFunction(()=>document.getElementById("feedback").textContent==="已复制并移至顶部");
    assert.equal(await rows.count(),146);
    assert.equal(await page.locator('tr[data-key="row145"]').count(),1);
    await rows.first().locator(".delete-row").click();
    await page.locator("#cancel-remove").click();
    assert.equal(writes,3);
    await rows.first().locator(".delete-row").click();
    await page.getByRole("button",{name:"确认删除"}).click();
    await page.getByText("145 条").waitFor();
    assert.equal(await page.locator('tr[data-key="row145"]').count(),0);
    await refresh.click();
    await page.locator('tr[data-key="row1"] .copy-row').click();
    await page.locator('tr[data-key="row1"][data-current="true"]').waitFor();
    assert.equal(await rows.first().getAttribute("data-key"),"row1");
    assert.equal(await rows.count(),145);
    reject = true;
    await rows.first().locator(".delete-row").click();
    await page.locator("#confirm-remove").click();
    await page.getByText(/记录已变化/).waitFor();
    assert.equal(await rows.count(),145);
    assert.equal(writes,5);
    await fits();
    await page.getByRole("link", {name:"设备", exact:true}).click();
    await page.getByText("4 / 4 台在线").waitFor();
    assert.ok((await page.locator('[data-device="echova"] .open').getAttribute("href")).endsWith("main-screen.html"));
    assert.deepEqual(errors, []);
    await page.close();
    console.log(width, "passed");
}

(async () => {
    const browser = await chromium.launch();
    try {
        await Promise.all([1200, 390, 320].map(width=>test(browser, path.resolve(process.argv[2]), width)));
    } finally {
        await browser.close();
    }
})().catch(err => { console.error(err); process.exitCode = 1; });
