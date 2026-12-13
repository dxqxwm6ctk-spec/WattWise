const { chromium } = require('playwright');
(async () => {
  const [,, part, t0, t1, out] = process.argv; const fps = 30;
  const n = Math.round((+t1 - +t0) * fps);
  const b = await chromium.launch();
  const work = async (w, W) => {
    const p = await b.newPage({viewport:{width:1920,height:1080}});
    await p.goto('file:///home/user/WattWise/docs/video/intro_outro/video.html?part=' + part); await p.waitForTimeout(800);
    for (let i = w; i < n; i += W) {
      await p.evaluate(t => render(t), +t0 + i / fps);
      await p.screenshot({path: `${out}/f${String(i).padStart(5,'0')}.jpg`, type:'jpeg', quality:92});
    }
  };
  await Promise.all([0,1].map(w => work(w, 2)));
  await b.close(); console.log('frames', n);
})();
