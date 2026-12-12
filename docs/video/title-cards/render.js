const { chromium } = require('playwright');
(async () => { const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1920,height:1080}});
await p.goto('file://' + process.argv[2] + '/cards.html'); await p.waitForTimeout(1500);
for (const el of await p.$$('.card')) { const id = await el.getAttribute('id'); await el.screenshot({path: process.argv[3] + '/' + id + '.png'}); }
await b.close();})();
