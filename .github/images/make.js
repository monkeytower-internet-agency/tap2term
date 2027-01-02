// Draws screens.png (README) and site/og.png (link preview) from the real page and website, with made-up data.
// npm i --no-save playwright && node .github/images/make.js
const {chromium} = require(process.env.PLAYWRIGHT || 'playwright'), fs = require('fs'), path = require('path');
const root = path.join(__dirname, '../..'), type = f => ({html: 'text/html', png: 'image/png', woff2: 'font/woff2'})[f.split('.').pop()];
const login = (id, label, who, up = true) => ({id, label, up, cooldown: 0, login: who, site: label, can: [], accounts: [{id: who, name: who, active: true}], link: null});
const server = (id, label, up) => ({id, label: 'Restart ' + label, up, cooldown: 0});
const answers = {
  status: {version: '1.4', update: null, latest: true, user: 'you@example.com', host: 'studio', start_dir: 'Projects/shop', favorites: [{label: 'shop', path: 'Projects/shop'}, {label: 'api', path: 'Projects/api'}], colors: {'Projects/shop': 'purple', 'Projects/api': 'yellow'},
    buttons: [server('vite', 'Vite · shop', true), server('api', 'FastAPI · api', false), login('claude', 'Claude', 'you@example.com'), login('github', 'GitHub', 'octocat'),
      login('gcloud', 'gcloud', 'you@example.com', false), login('aws', 'AWS', 'you'), login('expo', 'Expo', 'octocat'), login('stripe', 'Stripe', 'Shop (test)')]},
  attach: {id: '0123456789abcdef', name: 'screenshot.png'},
  dirs: {path: 'Projects/shop', parent: 'Projects', dirs: ['assets', 'docs', 'functions', 'site', 'tests']},
  keys: {files: [{path: 'Projects/shop', file: '.env', label: '.env', new: false, names: ['STRIPE_SECRET_KEY', 'STRIPE_WEBHOOK_SECRET', 'SITE_URL'].map((name, i) => ({name, set: i > 1}))}], known: [], guess: {}},
  files: {more: 0, max: 5e7, files: [['hero.png', '117 KB', true], ['logo.png', '9 KB', true], ['invoice.pdf', '84 KB'], ['orders.csv', '12 KB']].map(([name, size, picture]) => ({name, size, picture: !!picture, bytes: 9999, time: 1798200000, type: ''}))},
};
(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM ? {executablePath: process.env.CHROMIUM} : {});
  const serve = async (page, dir, index) => page.route('http://t2t.test/**', r => {
    const name = new URL(r.request().url()).pathname.slice(1) || index;
    if (name === 'file') return r.fulfill({body: fs.readFileSync(path.join(root, 'site', /hero/.test(r.request().url()) ? 'og.png' : 'icon-512.png')), contentType: 'image/png'});
    if (answers[name]) return r.fulfill({json: answers[name]});
    const f = path.join(root, dir, name); return fs.existsSync(f) ? r.fulfill({body: fs.readFileSync(f), contentType: type(f)}) : r.fulfill({status: 404});
  });
  const context = await browser.newContext({viewport: {width: 390, height: 780}, deviceScaleFactor: 2, reducedMotion: 'reduce'}), app = await context.newPage(), shots = [];
  await context.addInitScript(() => localStorage.setItem('models', JSON.stringify({'Projects/shop': 'Oh', 'Projects/api': 'Sh'})));
  await serve(app, '', 'page.html');
  const shot = async caption => { await app.evaluate(() => document.activeElement.blur()); await app.waitForTimeout(150); shots.push([caption, (await app.screenshot()).toString('base64')]); };
  await app.goto('http://t2t.test/'); await app.waitForSelector('#key:enabled'); await shot('Start a session');
  await app.click('#favs .more'); await app.fill('#wprompt', 'Work on ticket 42: the date picker is empty in Safari. Read docs/dates.md first.');
  await app.setInputFiles('#winput', {name: 'safari.png', mimeType: 'image/png', buffer: fs.readFileSync(path.join(root, 'site/og.png'))}); await app.waitForSelector('#wgo:enabled'); await shot('Prompt and model'); await app.click('#wclose');
  await app.click('#bar'); await shot('Restart and log in');
  await app.click('#grip'); await app.click('#key'); await app.waitForSelector('#kform');
  await app.fill('#kname', 'STRIPE_SECRET_KEY'); await app.fill('#kvalue', 'sk_test_' + 'x'.repeat(24)); await shot('Add a key');
  await app.click('#kback'); await app.waitForSelector('#keys', {state: 'hidden'}); await app.click('#fopen'); await app.waitForSelector('#flist'); await app.waitForTimeout(400); await shot('Move files');

  const font = fs.readFileSync(path.join(root, 'site/fonts/gabarito.woff2')).toString('base64');
  const strip = await (await browser.newContext({viewport: {width: 1790, height: 760}, deviceScaleFactor: 1.5})).newPage();
  await strip.setContent(`<style>@font-face{font-family:G;src:url(data:font/woff2;base64,${font});font-weight:400 900}
    body{margin:0;height:760px;display:flex;justify-content:center;gap:40px;background:linear-gradient(#ff7f45,#ffb25c 70%,#ffd07a);font:800 30px G;color:#2a0f1c;text-align:center}
    figure{margin:38px 0 0}figcaption{margin-bottom:18px}img{display:block;width:290px;border:10px solid #120a10;border-radius:42px;box-shadow:0 24px 40px #2a0f1c70}</style>` +
    shots.map(([t, b]) => `<figure><figcaption>${t}</figcaption><img src="data:image/png;base64,${b}"></figure>`).join(''));
  await strip.evaluate(() => document.fonts.ready); await strip.screenshot({path: path.join(__dirname, 'screens.png')});

  const site = await (await browser.newContext({viewport: {width: 1200, height: 630}, reducedMotion: 'reduce'})).newPage();
  await serve(site, 'site', 'index.html'); await site.goto('http://t2t.test/'); await site.click('.t2t');
  await site.addStyleTag({content: `nav a,.cta,.wake{display:none!important}.hero{height:630px;padding-top:92px!important}.hero .in{align-items:start}.hero h1{font-size:44px;margin-top:0}.free{margin-top:8px!important}
    .hero ul{list-style:none;margin:12px 0 0;padding:0;font-size:23px;font-weight:700;line-height:1.45}.hero li:before{content:"✓";margin-right:.5em}`});
  await site.evaluate(() => { document.activeElement.blur(); const l = document.querySelector('.hero .lead'), u = document.createElement('ul');
    for (const t of ['Pick the model and first prompt', 'Restart dev servers', 'Renew logins', 'Add API keys to a .env', 'Move files both ways']) u.append(Object.assign(document.createElement('li'), {textContent: t})); l.replaceWith(u); });
  await site.evaluate(() => document.fonts.ready); await site.waitForTimeout(200); await site.screenshot({path: path.join(root, 'site/og.png')});
  await browser.close();
})();
