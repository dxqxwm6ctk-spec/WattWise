const { chromium } = require('playwright');
(async () => {
  const [,, part, out, ...ts] = process.argv;
  const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1920,height:1080}});
  await p.goto('file:///home/user/WattWise/docs/video/intro_outro/video.html?part=' + part);
  await p.waitForTimeout(800);
  for (const t of ts) { await p.evaluate(t => render(+t), t); await p.screenshot({path:`${out}_${t}.jpg`, type:'jpeg', quality:70}); }
  await b.close();
})();
