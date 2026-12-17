// node tests/file-reconnect.cjs <assembled fleet directory> with Playwright.
// No portal, real file agent or user directory is contacted.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("@playwright/test");

function installFiles() {
    window.panes = {};
    window.commands = [];
    window.CreateAgentRedirect = (_, client) => ({
        Start(id) {
            this.id = id;
            window.panes[id] = this;
            this.onStateChanged(this, 3);
        },
        Stop() { this.onStateChanged(this, 0); },
        sendText(cmd) {
            window.commands.push({ device: this.id, ...cmd });
            if (cmd.action !== "ls") return;
            const name = this.id + ".txt";
            const dir = [{ n: name, t: 3, s: 6 }];
            // Hold the last page so the attempted path cannot become a recovery target.
            if (cmd.path === "partial" && cmd.page === 1) return;
            client.ProcessData(JSON.stringify({ ...cmd, dir, more: cmd.path === "partial" }));
        },
    });
}

async function check(browser, root, width) {
    const page = await browser.newPage({ viewport: { width, height: 840 }, serviceWorkers: "block" });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    page.setDefaultTimeout(8000);
    const devices = ["lerrem", "jiang-chenx", "nix"].map(id => ({
        id, name: id, state: "online", platform: id === "jiang-chenx" ? "Windows" : "Ubuntu",
    }));
    const starts = [];
    let copying = false;
    let jobs = 0;
    let fail = 0;
    await page.addInitScript(installFiles);
    await page.route("**/*", route => {
        const req = route.request();
        const { origin, pathname } = new URL(req.url());
        assert.equal(origin, "http://localhost:8445");
        if (!pathname.startsWith("/api/")) return route.fulfill({
            path: path.join(root, pathname),
            ...(pathname.endsWith("/files") ? { contentType: "text/html; charset=utf-8" } : {}),
        });
        const ok = data => route.fulfill({ json: { data } });
        if (pathname.includes("/vendor/")) return route.fulfill({ contentType: "text/javascript", body: "" });
        if (pathname.endsWith("/identity/device")) return ok({ deviceId: "jiang-chenx" });
        if (pathname.endsWith("/control/snapshot")) return ok({ devices });
        if (pathname.includes("/favorites/")) return ok({ paths: [] });
        if (pathname.endsWith("/files/sessions")) {
            const id = req.postDataJSON().targetDeviceId;
            starts.push(id);
            if (id === "lerrem" && fail) {
                const status = fail;
                fail = 0;
                return route.fulfill({ status, json: { error: { message: "模拟会话失败" } } });
            }
            return ok({ fileSessionId: String(starts.length), nodeId: id, relayPath: "/test" });
        }
        if (pathname.endsWith("/end")) return ok({});
        if (pathname.endsWith("/file-copies")) {
            assert.equal(req.method(), "POST");
            jobs++;
            copying = true;
            return route.fulfill({ json: { id: "test" } });
        }
        if (pathname.endsWith("/file-copies/test")) {
            return route.fulfill({ json: { state: copying ? "running" : "done", completed: copying ? 0 : 1 } });
        }
        throw new Error("Unexpected request " + pathname);
    });

    const pane = i => page.locator(".file-browser").nth(i);
    const open = async (i, value) => {
        const input = pane(i).locator(".file-address input");
        await input.fill(value);
        await input.press("Enter");
    };
    const ready = async (i, value) => {
        await pane(i).locator(".file-icon-item:enabled").first().waitFor();
        assert.equal(await pane(i).locator(".file-address input").inputValue(), value);
    };
    const disconnect = (...ids) => page.evaluate(ids => {
        for (const id of ids) window.panes[id].Stop();
    }, ids);
    const left = "home/lerrem/工作 空间", right = "D:/共享";
    await page.goto("http://localhost:8445/devices/lerrem/files");
    await open(0, left);
    await open(1, right);
    await ready(0, left);
    await ready(1, right);
    await open(0, "partial");
    await page.waitForFunction(() => window.commands.some(cmd => cmd.path === "partial" && cmd.page === 1));
    fail = 503;
    await disconnect("lerrem", "jiang-chenx");
    await page.getByText("正在自动重连", { exact: false }).nth(1).waitFor();
    await ready(0, left);
    await ready(1, right);
    assert.equal(starts.length, 5);
    assert.deepEqual(await page.evaluate(() => window.commands.slice(-2).map(c => c.path).sort()), [left, right].sort());

    await pane(0).locator(".file-icon-item").first().click();
    await page.locator(".pair-transfer-actions button").first().click();
    await page.getByRole("button", { name: "取消任务" }).waitFor();
    await disconnect("lerrem", "jiang-chenx");
    await page.getByText("传输结束后", { exact: false }).nth(1).waitFor();
    await page.waitForTimeout(1400);
    assert.equal(starts.length, 5);
    copying = false;
    await ready(0, left);
    await ready(1, right);
    assert.equal(starts.length, 7);
    assert.equal(jobs, 1);

    await pane(0).locator('input[type="file"]').setInputFiles({
        name: "sample.txt", mimeType: "text/plain", buffer: Buffer.from("sample"),
    });
    await pane(0).locator(".file-transfer").waitFor();
    await disconnect("jiang-chenx");
    await pane(1).getByText("传输结束后", { exact: false }).waitFor();
    await page.waitForTimeout(1400);
    assert.equal(starts.length, 7);
    await disconnect("lerrem");
    await pane(0).getByRole("button", { name: "重新连接" }).waitFor();
    await ready(1, right);
    assert.equal(starts.length, 8);
    await pane(0).getByRole("button", { name: "重新连接" }).click();
    await ready(0, left);
    assert.deepEqual(await page.evaluate(() => window.commands.filter(c => c.action !== "ls").map(c => c.action)), ["upload"]);

    // A browser network outage must not use up retries or reconnect the healthy pane.
    await page.context().setOffline(true);
    await disconnect("jiang-chenx");
    await pane(1).getByText("设备和网络恢复后", { exact: false }).waitFor();
    await page.waitForTimeout(1400);
    assert.equal(starts.length, 9);
    await page.context().setOffline(false);
    await ready(1, right);
    assert.equal(starts.at(-1), "jiang-chenx");

    fail = 403;
    await disconnect("lerrem");
    await pane(0).getByText("模拟会话失败").waitFor();
    await page.waitForTimeout(2300);
    assert.equal(starts.length, 11);
    await ready(1, right);

    // Replacing a device while its timer is armed discards the old recovery path.
    await disconnect("jiang-chenx");
    await pane(1).getByText("正在自动重连", { exact: false }).waitFor();
    const picker = page.locator(".device-picker").nth(1);
    await picker.locator(".custom-dropdown-trigger").click();
    await picker.getByRole("option", { name: /nix/ }).click();
    await ready(1, "home/nix");
    await page.waitForTimeout(1300);
    assert.deepEqual(starts.slice(11), ["nix"]);

    // Neither an unfinished download nor an unanswered overwrite prompt may be replayed.
    await pane(0).getByRole("button", { name: "重新连接" }).click();
    await ready(0, left);
    await pane(0).locator(".file-icon-item").first().click({ button: "right" });
    await pane(0).getByRole("menuitem", { name: "下载", exact: true }).click();
    await pane(0).locator(".file-transfer").waitFor();
    await disconnect("lerrem");
    await pane(0).getByRole("button", { name: "重新连接" }).click();
    await ready(0, left);
    await pane(0).locator('input[type="file"]').setInputFiles({
        name: "lerrem.txt", mimeType: "text/plain", buffer: Buffer.from("sample"),
    });
    await pane(0).locator(".file-confirm").waitFor();
    await disconnect("lerrem");
    await pane(0).getByRole("button", { name: "重新连接" }).click();
    await ready(0, left);
    assert.equal(await page.locator(".file-confirm").count(), 0);
    assert.deepEqual(await page.evaluate(() => window.commands.filter(c => c.action !== "ls").map(c => c.action)), ["upload", "download"]);
    assert.deepEqual(errors, []);
    await page.close();
    console.log(width, "file recovery passed");
}

(async () => {
    const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL });
    try {
        await Promise.all([1440, 390].map(width => check(browser, path.resolve(process.argv[2]), width)));
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
