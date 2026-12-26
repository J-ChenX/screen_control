// Exercise the assembled viewer with a local video track, without opening a lease.
const {chromium} = require("@playwright/test");
const assert = require("node:assert/strict");
const path = require("node:path");
const root = path.resolve(process.argv[2]);
const origin = "http://localhost:8445";

async function verify(browser, width, touch) {
    const page = await browser.newPage({viewport:{width, height:810}, hasTouch:touch, serviceWorkers:"block"});
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/*", route => {
        const url = new URL(route.request().url());
        assert.equal(url.origin, origin);
        assert(!url.pathname.startsWith("/api/"));
        return route.fulfill({path:path.join(root, url.pathname),
            ...(url.pathname.endsWith("/desktop") ? {contentType:"text/html"} : {})});
    });
    await page.goto(origin + (touch ? "/devices/echova/main-screen.html" : "/devices/jiang-chenx/desktop"));
    const toggle = page.locator("#toolbar-toggle");
    const fullscreen = page.locator("#fullscreen");
    // On a bookmark the connect form must not cover wrapped toolbar buttons.
    await fullscreen.click();
    await page.waitForFunction(() => document.fullscreenElement?.id === "viewer");
    await page.locator("#start").click({trial:true});
    await toggle.click();
    await page.locator("#start").click({trial:true});
    await fullscreen.click();
    await toggle.waitFor({state:"hidden"});
    await page.evaluate(touch => {
        const viewer = document.getElementById("viewer");
        viewer.dataset.state = "live";
        if (touch) viewer.requestFullscreen = () => Promise.reject(new Error("Unavailable"));
        document.getElementById("switch-monitor").hidden = touch;
        document.getElementById("rate-toggle").hidden = false;
        const canvas = document.createElement("canvas");
        canvas.width = 640;
        canvas.height = 360;
        const ctx = canvas.getContext("2d");
        let frame = 0;
        setInterval(() => {
            ctx.fillStyle = frame++ % 2 ? "#457182" : "#507f95";
            ctx.fillRect(0, 0, canvas.width, canvas.height);
        }, 50);
        document.querySelector("video").srcObject = canvas.captureStream(20);
    }, touch);
    const checkFit = async () => {
        const time = await page.locator("video").evaluate(video => video.currentTime);
        await page.waitForFunction(time => {
            const stage = document.getElementById("stage");
            const video = document.querySelector("video");
            const scale = Math.min(stage.clientWidth / 640, stage.clientHeight / 360);
            return video.currentTime > time && scale > 0 && Math.abs(video.clientWidth - 640 * scale) < 1 &&
                Math.abs(video.clientHeight - 360 * scale) < 1;
        }, time);
    };
    await checkFit();
    assert(await toggle.isHidden());
    await fullscreen.click();
    if (!touch) await page.waitForFunction(() => document.fullscreenElement?.id === "viewer");
    await checkFit();
    assert.equal(await page.locator("#switch-monitor").isVisible(), !touch);
    assert.equal(await fullscreen.innerText(), "退出全屏");
    assert(await page.locator("#stop").isHidden());
    const compact = await toggle.boundingBox();
    await page.getByRole("button", {name:"展开顶栏", expanded:false}).click();
    await checkFit();
    const expanded = await toggle.boundingBox();
    assert(Math.abs(expanded.x - compact.x) < 12 && Math.abs(expanded.y - compact.y) < 12);
    for (const selector of ["#viewer-back", "#fit-btn", ".commands a.legacy", "#smooth-mode", "#stop", "#fullscreen"]) {
        assert(await page.locator(selector).isVisible(), selector);
    }
    assert(await page.locator(".command").evaluate(bar => bar.scrollWidth <= bar.clientWidth));
    await page.locator("#rate-toggle").click();
    assert(await page.locator("#rate-panel").isVisible());
    if (touch) {
        await page.locator("#tool-toggle").tap();
        await page.locator("#type-button").tap();
        assert(await page.locator("#mobile-keys").isVisible());
    }
    await page.getByRole("button", {name:"收起顶栏", expanded:true}).click();
    await checkFit();
    for (const selector of ["#rate-panel", "#tools", "#mobile-keys", "#stop"]) {
        assert(await page.locator(selector).isHidden(), selector);
    }
    assert(await page.locator("#stage").evaluate(stage => stage.clientHeight === innerHeight));
    await toggle.press("Enter");
    assert(await page.locator("#stop").isVisible());
    if (touch) await page.keyboard.press("Escape");
    else await page.evaluate(() => document.exitFullscreen());
    await toggle.waitFor({state:"hidden"});
    assert.equal(await fullscreen.innerText(), "进入全屏");
    assert(await page.locator("#stop").isVisible());
    await fullscreen.click();
    await page.getByRole("button", {name:"展开顶栏", expanded:false}).waitFor();
    await fullscreen.click();
    await toggle.waitFor({state:"hidden"});
    assert.deepEqual(errors, []);
    await page.close();
}

(async () => {
    const browser = await chromium.launch();
    try {
        await verify(browser, 1440, false);
        await verify(browser, 360, true);
    } finally {
        await browser.close();
    }
})().catch(error => {console.error(error); process.exitCode = 1;});
