// Exercise the shipped desktop pages without opening a real desktop or sending input.
const {chromium} = require("@playwright/test");
const assert = require("node:assert/strict");
const path = require("node:path");
const root = path.resolve(process.argv[2]);
const origin = "http://localhost:8445";

async function verify(browser, device, width) {
    const page = await browser.newPage({viewport:{width,height:820},serviceWorkers:"block"});
    page.setDefaultTimeout(6000);
    const errors = [], events = [];
    let legacy = false, reject = false, defaultVideoMbps = null;
    page.on("pageerror", error => errors.push(error.message));
    await page.addInitScript(() => {
        // Drive sampling explicitly, including counter resets and stale tracks.
        const original = window.setInterval;
        window.setInterval = (fn, ...args) => fn.name === "updateStats" ? 0 : original(fn,...args);
        HTMLVideoElement.prototype.requestVideoFrameCallback = f => setTimeout(f,20);
        Object.defineProperty(HTMLVideoElement.prototype, "videoWidth", {get:()=>2560});
        Object.defineProperty(HTMLVideoElement.prototype, "videoHeight", {get:()=>1440});
        window.RTCPeerConnection = class {
            iceGatheringState = "complete";
            addTransceiver() {}
            async createOffer() {return {sdp:"local"};}
            async setLocalDescription(d) {this.localDescription=d;}
            async setRemoteDescription() {
                this.connectionState="connected";
                const c = document.createElement("canvas");
                this.ontrack({track:c.captureStream(1).getVideoTracks()[0]});
                this.onconnectionstatechange();
            }
            async getStats() {
                return new Map([
                    ["video", {...(window.inbound || {type:"inbound-rtp",kind:"video",timestamp:0})}],
                    ["t",{type:"transport",selectedCandidatePairId:"pair"}],
                    ["pair",{remoteCandidateId:"host",currentRoundTripTime:0.012}],
                    ["host",{protocol:"udp"}]
                ]);
            }
            close(){this.connectionState="closed";}
        };
    });
    const base = "/api/v1/wayland/" + device + "/session";
    await page.route("**/*", route => {
        const req = route.request();
        const url = new URL(req.url());
        assert.equal(url.origin,origin);
        const p = url.pathname;
        if (p === base) return route.fulfill({json:{id:"lease",capability:"fixture",leaseSeconds:300}});
        if (p.startsWith(base+"/lease")) {
            assert.equal(req.headers().authorization,"Bearer fixture");
            if (p.endsWith("/offer")) {
                const monitor = req.postDataJSON().monitor;
                assert.equal(req.postDataJSON().adaptiveVideo, true);
                return route.fulfill({json:{type:"answer",sdp:"mock",selected:monitor||"one",
                    stream:monitor?"second":null,monitors:[{id:"one"},{id:"two"}],smoothMode:true,
                    defaultVideoMbps,videoRatesMbps:legacy?undefined:[10,15,20]}});
            }
            if (p.endsWith("/input")) {
                const input = req.postDataJSON();
                if ((input.event || input).type === "quality") {
                    events.push(input);
                    if (reject) return route.fulfill({status:409});
                }
            }
            return route.fulfill({status:204});
        }
        assert(!p.startsWith("/api/"));
        return route.fulfill({path:path.join(root,p),...(p.endsWith("/desktop")?{contentType:"text/html"}:{})});
    });
    const url = origin+"/devices/"+device+(device==="echova"?"/main-screen.html":"/desktop");
    await page.goto(url);
    const connect = async () => {
        await page.locator("#start").click();
        await page.waitForFunction(()=>inputReady() && !smoothBtn.disabled);
    };
    const settled = () => page.waitForFunction(()=>!smoothBtn.disabled);
    const choose = async value => {
        await page.locator('#rate-options button[value="'+value+'"]').click();
        await settled();
    };
    await connect();
    await page.locator("#rate-toggle").click();
    await choose(20);
    assert.deepEqual(events.at(-1),{type:"quality",smooth:false,mbps:20});
    assert.equal(await page.locator("#rate-toggle").textContent(),"20 Mbps");
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth &&
        [...document.querySelectorAll(".command button:not([hidden]),#rate-options button")]
            .every(b=>b.getBoundingClientRect().right<=innerWidth+1)));
    await page.evaluate(async()=>{
        window.inbound = {id:"v",type:"inbound-rtp",kind:"video",ssrc:1,timestamp:1000,
            bytesReceived:0,retransmittedBytesReceived:0,packetsReceived:0,packetsLost:0,
            framesDecoded:0,totalDecodeTime:0};
        await updateStats();
        Object.assign(inbound,{timestamp:2000,bytesReceived:2550000,retransmittedBytesReceived:50000,
            packetsReceived:1999,packetsLost:1,framesDecoded:30,totalDecodeTime:0.15});
        await updateStats();
    });
    assert.match(await page.locator("#rate-stats").innerText(),/20\.0 Mbps.*12 ms.*0\.05%.*2\.0%.*5\.0 ms/);
    assert(await page.evaluate(()=>!videoDelta({...inbound,ssrc:2,timestamp:3000},inbound) &&
        !videoDelta({...inbound,bytesReceived:0,timestamp:3000},inbound) &&
        !videoDelta({...inbound,timestamp:10000},inbound)));
    const timer = await page.evaluate(()=>idleTimer);
    const sample = async (n,loss,packets=1000) => {
        await page.evaluate(([n,loss,packets])=>{
            for (let i=0;i<n;i++) adaptRate({ms:1000,packets,loss},12);
        },[n,loss,packets]);
        await settled();
    };
    await sample(2,3);
    assert.equal(events.length,1);
    await sample(1,3);
    assert.deepEqual(events.at(-1),{type:"quality",smooth:false,automatic:true,mbps:15});
    await sample(12,0,1);
    assert.equal(events.length,2);
    await sample(10,0);
    assert.equal(events.at(-1).mbps,20);
    assert.equal(await page.evaluate(()=>idleTimer),timer);
    await page.locator("#smooth-mode").click();
    await settled();
    assert.deepEqual(events.at(-1),{type:"quality",smooth:true});
    await page.locator("#smooth-mode").click();
    await settled();
    assert.equal(events.at(-1).mbps,20);
    reject=true;
    await choose(15);
    assert.equal(await page.locator("#rate-toggle").textContent(),"20 Mbps");
    reject=false;
    await page.locator("#switch-monitor").click();
    await page.waitForFunction(()=>session?.stream==="second" && inputReady() && !smoothBtn.disabled);
    assert.deepEqual(events.at(-1),{stream:"second",event:{type:"quality",smooth:false,mbps:20}});
    await page.locator("#rate-toggle").click();
    await choose(0);
    assert.deepEqual(events.at(-1).event,{type:"quality",smooth:false});
    await page.locator("#stop").click();
    await page.waitForFunction(()=>!session);
    assert(await page.locator("#rate-panel").isHidden());
    events.length = 0;
    defaultVideoMbps = 20;
    await connect();
    assert.equal(await page.locator("#rate-toggle").textContent(),"20 Mbps");
    assert.equal(events.length,0); // The host already started at the advertised rate.
    await page.locator("#rate-toggle").click();
    await choose(0);
    await page.locator("#switch-monitor").click();
    await page.waitForFunction(()=>session?.stream==="second" && inputReady() && !smoothBtn.disabled);
    assert.deepEqual(events.at(-1),{stream:"second",event:{type:"quality",smooth:false}});
    assert.equal(await page.locator("#rate-toggle").textContent(),"码率");
    await page.locator("#stop").click();
    await page.waitForFunction(()=>!session);
    defaultVideoMbps = null;
    legacy=true;
    await connect();
    assert(await page.locator("#rate-toggle").isHidden());
    assert(await page.locator("#smooth-mode").isEnabled());
    await page.locator("#stop").click();
    await page.waitForFunction(()=>!session);
    assert.deepEqual(errors,[]);
    await page.close();
}

(async()=>{
    const browser=await chromium.launch();
    try {
        await verify(browser,"echova",1440);
        await verify(browser,"jiang-chenx",360);
    } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
