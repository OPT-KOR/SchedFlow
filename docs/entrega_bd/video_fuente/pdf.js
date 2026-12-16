const { chromium } = require('playwright-core');
(async () => {
  const [src, out] = process.argv.slice(2);
  const b = await chromium.launch({ executablePath: process.env.LOCALAPPDATA + '/ms-playwright/chromium-1234/chrome-win64/chrome.exe' });
  const p = await b.newPage(); await p.goto('file:///' + src.replace(/\\/g, '/'), { waitUntil: 'networkidle' });
  await p.pdf({ path: out, format: 'Letter', printBackground: true, displayHeaderFooter: true,
    headerTemplate: '<div></div>',
    footerTemplate: '<div style="font-size:8px;width:100%;padding:0 2cm;color:#64748b;display:flex;justify-content:space-between;font-family:Segoe UI"><span>SchedFlow · Evidencia final de la base de datos · Equipo OPT-KOR</span><span class="pageNumber"></span></div>',
    margin: { top: '2cm', bottom: '2cm', left: '2cm', right: '2cm' } });
  await b.close();
})();
