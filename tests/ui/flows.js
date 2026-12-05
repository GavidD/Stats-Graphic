// STATGFX_HOME=<home> node flows.js <port> <W> <H> <shotPrefix>  -- drives every required editor flow, fails loudly
const {chromium}=require('playwright');
const [PORT,W,H,PFX]=[process.argv[2]||8899,+process.argv[3]||1280,+process.argv[4]||720,process.argv[5]||'shots/after'];
const FIX=require('path').resolve(__dirname,'../fixtures')+'/';const HOME=process.env.STATGFX_HOME;
let fails=0;const ok=(c,m)=>{console.log((c?'PASS ':'FAIL ')+m);if(!c)fails++};
(async()=>{
 const b=await chromium.launch();const p=await b.newPage({viewport:{width:W,height:H}});const errs=[];
 p.on('console',m=>{if(m.type()==='error')errs.push(m.text())});p.on('pageerror',e=>errs.push(String(e)));
 p.on('dialog',d=>{errs.push('NATIVE DIALOG: '+d.message());d.dismiss()});
 await p.goto('http://127.0.0.1:'+PORT);await p.waitForTimeout(1500);
 const shot=n=>p.screenshot({path:`${PFX}_${W}x${H}_${n}.png`});
 const E=(f,a)=>p.evaluate(f,a);const wait=ms=>p.waitForTimeout(ms||400);
 const center=async n=>E(n=>{const r=$('handles').children[n].getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]},n);
 const toastHas=async t=>{for(let i=0;i<16;i++){if(await E(t=>[...document.querySelectorAll('.toast')].some(x=>x.textContent.includes(t)),t))return true;await p.waitForTimeout(250)}return false};const _th=async t=>E(t=>[...document.querySelectorAll('.toast')].some(x=>x.textContent.includes(t)),t);
 await shot('none');
 // --- selection ---
 let c=await center(0);await p.mouse.click(c[0],c[1]);await wait();ok((await E(()=>ids()))[0]==='t1','click selects');
 c=await center(2);await p.keyboard.down('Shift');await p.mouse.click(c[0],c[1]);await p.keyboard.up('Shift');await wait();
 ok((await E(()=>ids().length))===2,'shift-click adds');ok(await E(()=>$('multi').style.display!=='none'),'multi panel shown');
 const st=await E(()=>{const r=$('pv').getBoundingClientRect();return [r.x,r.y,r.width,r.height]});
 await p.mouse.click(st[0]+st[2]*0.55,st[1]+8);await wait();ok((await E(()=>ids().length))===0,'empty click deselects');
 await p.mouse.move(st[0]+st[2]*0.45,st[1]+st[3]*0.62);await p.mouse.down();await p.mouse.move(st[0]+st[2]*0.99,st[1]+st[3]*0.98,{steps:8});
 ok(await E(()=>$('marq').style.display==='block'),'marquee visible');await shot('marquee');await p.mouse.up();await wait();
 ok((await E(()=>ids().length))>=4,'marquee selects several');
 // --- group resize via SE grip ---
 const sz0=await E(()=>selItems().map(i=>i.size||i.w));
 let g=await E(()=>{const q=[...$('selui').querySelectorAll('.grip')];const r=q[4].getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]});
 await p.mouse.move(g[0],g[1]);await p.mouse.down();await p.mouse.move(g[0]-40,g[1]-20,{steps:6});
 ok(await E(()=>!!$('selui').querySelector('.rd')),'resize readout shown (group)');await shot('group_resize');await p.mouse.up();await wait(600);
 const sz1=await E(()=>selItems().map(i=>i.size||i.w));ok(sz1.some((v,i)=>v<sz0[i]),'group resize shrinks items');
 // --- align / center ---
 await p.click('[data-al="l"]');await wait(500);
 const lefts=await E(()=>{const g=cur();return selItems().filter(i=>i.kind!=='photo').map(i=>boxes[g.items.indexOf(i)][0])});
 ok(new Set(lefts).size<=2,'align left lines items up ('+lefts.join(',')+')');
 await p.click('#multi .cenH');await wait(500);ok(true,'center group horizontally clicked');
 // --- single resize + drag with snap ---
 await E(()=>setSel(['p1']));await wait(300);const w0=await E(()=>item().w);
 g=await E(()=>{const r=$('selui').querySelectorAll('.grip')[4].getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]});
 await p.mouse.move(g[0],g[1]);await p.mouse.down();await p.mouse.move(g[0]+30,g[1]+30,{steps:5});
 ok((await E(()=>$('selui').querySelector('.rd').textContent)).startsWith('W '),'single resize readout W x H');await p.mouse.up();await wait(500);
 ok((await E(()=>item().w))>w0,'single grip resize grows photo');
 await E(()=>setSel(['t4']));await wait(300);c=await center(3);
 await p.mouse.move(c[0],c[1]);await p.mouse.down();
 const cw=await E(()=>{const r=$('pv').getBoundingClientRect();return r.x+r.width/2});
 await p.mouse.move(cw+2,c[1]-25,{steps:8});ok(await E(()=>$('selui').querySelectorAll('.guide').length>0),'snap guide appears while dragging');
 ok((await E(()=>$('selui').querySelector('.rd').textContent)).startsWith('X '),'drag readout X/Y');await shot('drag_snap');await p.mouse.up();await wait(500);
 // --- keyboard ---
 const x0=await E(()=>item().x);await p.keyboard.press('Shift+ArrowRight');ok((await E(()=>item().x))===x0+10,'Shift+Arrow nudges 10');
 await p.keyboard.press('Escape');ok((await E(()=>ids().length))===0,'Esc deselects');
 await p.keyboard.press('Control+a');ok((await E(()=>ids().length))===10,'Ctrl+A selects all');await p.keyboard.press('Escape');
 // --- add items ---
 const n0=await E(()=>cur().items.length);
 await p.click('#tAdd');await p.click('#tAddPh');await p.click('#tAddLogo');await wait(500);
 ok((await E(()=>cur().items.length))===n0+3,'add text/headshot/logo');ok((await E(()=>$('iKind').textContent))==='Opponent logo','logo inspector title');
 await p.keyboard.press('Escape');
 // --- sources: math + season ---
 await E(n0=>setSel([cur().items[n0].id]),n0);await wait(300);
 await p.selectOption('#i_src','CALC');await wait(200);ok(await E(()=>$('calcBox').style.display!=='none'),'Math shows formula box');
 await p.fill('#i_formula','U:attack.k / U:attack.ta');await wait(900);
 ok((await E(()=>$('note').textContent)).startsWith('Result right now'),'formula result shown: '+await E(()=>$('note').textContent));
 ok(await E(()=>$('noteSlotCalc').contains($('note'))),'result sits right under the formula');
 await shot('formula');
 await p.fill('#i_formula','U:attack.k / U:nope');await wait(900);ok(await E(()=>$('note').className.includes('warn')),'formula error styled as warning: '+await E(()=>$('note').textContent));
 await p.selectOption('#i_src','PS');await wait(300);ok((await E(()=>$('i_stat').options.length))>=20,'season source lists PDF columns');
 ok((await E(n0=>cur().items[n0].stat,n0)).startsWith('PS:'),'stat stored as PS:…');await shot('season');
 // --- opponent logo from header ---
 await p.selectOption('#h_opp','none');await wait(1200);ok((await E(()=>S.project.opp_logo))==='none','header logo -> none');
 await p.selectOption('#h_opp','auto');await wait(800);
 // --- folders: create / rename / delete via popovers ---
 await p.click('#gFolder');await wait(200);ok(await E(()=>!$('pop').hidden),'folder popover opens');await shot('pop_folder');
 await p.keyboard.type('Lower thirds');await p.keyboard.press('Enter');await wait(200);
 ok(await E(()=>!$('popE').hidden),'duplicate folder name rejected inline');
 await p.fill('#popB input','Replays');await p.click('#popOk');await wait(300);ok((await E(()=>S.project.folders)).includes('Replays'),'folder created');
 await E(()=>[...document.querySelectorAll('.fh')].find(h=>h.textContent.includes('Replays')).querySelector('.x').click());await wait(200);
 await p.fill('#popB input','Replays 2');await p.keyboard.press('Enter');await wait(300);ok((await E(()=>S.project.folders)).includes('Replays 2'),'folder renamed');
 await E(()=>[...document.querySelectorAll('.fh')].find(h=>h.textContent.includes('Replays 2')).querySelector('.x.del').click());await wait(200);
 ok((await E(()=>document.activeElement.id))==='popNo','delete confirm focuses Cancel');await shot('pop_delete');
 await p.click('#popOk');await wait(300);ok(!(await E(()=>S.project.folders)).includes('Replays 2'),'folder deleted');
 // --- graphics: new / rename / delete ---
 const gn=await E(()=>S.project.graphics.length);await p.click('#gNew');await wait(300);ok((await E(()=>S.project.graphics.length))===gn+1,'new graphic');
 await p.fill('#gname','Test card');await p.press('#gname','Tab');await wait(200);ok((await E(()=>cur().name))==='Test card','rename graphic');
 await p.click('#gDel');await wait(200);await p.click('#popNo');ok((await E(()=>S.project.graphics.length))===gn+1,'delete cancelled keeps graphic');
 await p.click('#gDel');await wait(200);await p.click('#popOk');await wait(300);ok((await E(()=>S.project.graphics.length))===gn,'graphic deleted');
 // --- make a card for every player (cancel) ---
 await p.click('#gAll');await wait(200);ok(/Creates \d+ graphics/.test(await E(()=>$('popB').textContent)),'every-player popover explains: '+await E(()=>$('popB').textContent));await p.keyboard.press('Escape');await wait(100);
 ok(await E(()=>$('pop').hidden),'Esc closes popover');ok((await E(()=>S.project.graphics.length))===gn,'cancel creates nothing');
 // --- settings drawer: uploads ---
 await p.click('#btnSettings');await wait(400);ok(await E(()=>document.body.classList.contains('set-open')),'settings drawer opens');
 const cvW=await E(()=>$('pv').getBoundingClientRect().right<=$('settings').getBoundingClientRect().left+1);ok(cvW,'drawer does not cover the canvas');
 await p.setInputFiles('#fileLogo',HOME+'/logos/BDN.png');ok(await toastHas('logo file(s) added'),'logo upload toast');
 await p.selectOption('#ss_side','O');await p.setInputFiles('#fileSeason',FIX+'2026_Season_Stats_ubco_mvb.pdf');
 ok(await toastHas('Loaded 14 players'),'season upload toast: '+await E(()=>$('toasts').textContent));await shot('settings');
 await p.keyboard.press('Escape');await wait(200);ok(!(await E(()=>document.body.classList.contains('set-open'))),'Esc closes drawer');
 // --- NDI pill ---
 await E(()=>{gi=0;buildAll()});await wait(500);
 await p.click('#glist .g.act .ndi');await wait(2600);
 ok(await E(()=>$('glist').querySelector('.g.act .ndi').classList.contains('err')),'NDI pill shows error state');
 ok(await E(()=>$('gndiinfo').className.includes('err')&&$('gndiinfo').textContent.length>10),'NDI error text in panel');
 ok(await E(()=>!$('ndiBadge').hidden),'header NDI badge visible');await shot('ndi');
 await p.click('#glist .g.act .ndi');await wait(300);
 // --- pause / resume ---
 const r0=await E(()=>S.project.running);await p.click('#btnRun');ok((await E(()=>S.project.running))===!r0,'pause/resume toggles');
 await wait(2500);ok((await E(()=>$('hState').textContent))===(r0?'Paused':'Live'),'health shows '+await E(()=>$('hState').textContent));
 await p.click('#btnRun');await wait(300);
 // --- feed error ---
 const feed=await E(()=>S.project.feed_url);
 await p.click('#btnSettings');await p.fill('#s_feed','file:///nope/missing.xml');await p.keyboard.press('Escape');await p.click('#btnSettings');
 await wait(800);await p.click('#btnNow');await wait(3500);
 ok((await E(()=>$('hState').textContent))==='Feed error','health shows Feed error');ok(await E(()=>$('health').classList.contains('bad')),'health chip red');
 ok((await E(()=>$('status').textContent)).includes('Feed file not found'),'error message visible: '+await E(()=>$('status').textContent));await shot('feederror');
 await p.click('#btnSettings');await p.fill('#s_feed',feed);await p.click('#btnSetClose');await wait(800);await p.click('#btnNow');await wait(3000);
 ok((await E(()=>$('hState').textContent))!=='Feed error','feed error clears');
 // --- save failure ---
 await p.route('**/api/project',r=>r.fulfill({status:500,body:'{"ok":false,"error":"disk full"}'}));
 await E(()=>{cur().items[0].x+=1;changed()});await wait(900);
 ok(await E(()=>$('saved').classList.contains('err')&&$('saved').textContent.includes('SAVE FAILED')),'SAVE FAILED chip');
 ok(await E(()=>getComputedStyle($('saved')).backgroundColor==='rgb(255, 107, 107)'),'SAVE FAILED is red');ok(await toastHas('SAVE FAILED'),'save failure toast');
 await shot('savefail');await p.unroute('**/api/project');await p.click('#saved');await wait(900);
 ok((await E(()=>$('saved').textContent)).includes('Saved'),'retry saves');ok(!(await E(()=>!!document.querySelector('.toast[data-tag=save]'))),'save-failed toast cleared after retry');
 // --- undo / redo ---
 await E(()=>{gi=0;buildAll()});await wait(600);await E(()=>setSel(['t1']));await wait(200);await p.focus('#btnUndo').catch(()=>{});await E(()=>document.activeElement.blur());
 const ux=await E(()=>item().x);await p.keyboard.press('Shift+ArrowRight');await wait(600);
 ok(await E(()=>!$('btnUndo').disabled),'undo enabled after an edit');
 await p.keyboard.press('Control+z');await wait(400);ok((await E(()=>cur().items.find(i=>i.id==='t1').x))===ux,'Ctrl+Z undoes the nudge');
 await p.keyboard.press('Control+Shift+z');await wait(400);ok((await E(()=>cur().items.find(i=>i.id==='t1').x))===ux+10,'Ctrl+Shift+Z redoes it');
 const gcount=await E(()=>S.project.graphics.length);await p.click('#gDel');await wait(200);await p.click('#popOk');await wait(600);
 await p.click('#btnUndo');await wait(500);ok((await E(()=>S.project.graphics.length))===gcount,'Undo button brings back a deleted graphic');
 await E(()=>setSel(['t1']));await wait(200);await p.click('#i_prefix');await p.keyboard.type('X');await p.keyboard.press('Control+z');await wait(500);
 ok((await E(()=>S.project.graphics.length))===gcount,'Ctrl+Z inside a text field stays a text undo');
 const run0=await E(()=>S.project.running);await p.click('#btnRun');await wait(500);await p.keyboard.press('Escape');await p.keyboard.press('Control+z');await wait(400);
 ok((await E(()=>S.project.running))===!run0,'Pause/Resume is not undone');await p.click('#btnRun');await wait(300);
 // --- auto-hide ---
 await E(()=>setSel(['t1']));await wait(300);await p.selectOption('#i_pl','A:@last');await p.selectOption('#i_hide','empty');await wait(1000);
 ok((await E(()=>$('note').textContent)).startsWith('Hidden on air'),'hidden item note: '+await E(()=>$('note').textContent));
 ok(await E(()=>$('handles').children[0].classList.contains('hid')),'hidden item outlined');ok(await E(()=>$('hideAllRow').style.display!=='none'),'whole-graphic option appears');
 await p.check('#i_hideall');await wait(1000);ok((await E(()=>$('cstate').textContent)).includes('Hidden on air'),'canvas bar says whole graphic hidden');await shot('autohide');
 await p.uncheck('#i_hideall');await p.selectOption('#i_hide','');await wait(800);ok((await E(()=>$('cstate').textContent))==='','hide off again');
 // --- pop-up ---
 await p.check('#gpop');await wait(300);ok(await E(()=>$('popOpts').style.display!=='none'),'pop-up options shown');
 ok(await E(()=>!!$('glist').querySelector('.g.act .gtag')),'POP tag in list');
 await p.fill('#gpopsecs','3');await wait(700);await p.click('#gpoptest');let live=false;
 for(let i=0;i<12&&!live;i++){await wait(400);live=await E(()=>!!$('glist').querySelector('.g.act .gtag.live'))}
 ok(live,'Test now puts the pop-up on air');ok((await E(()=>$('gpopinfo').textContent)).startsWith('On air'),'pop-up info says on air');await shot('popup');
 let off=false;for(let i=0;i<20&&!off;i++){await wait(400);off=await E(()=>!$('glist').querySelector('.g.act .gtag.live'))}
 ok(off,'pop-up goes off air after its seconds');ok((await E(()=>$('cstate').textContent)).includes('Pop-up'),'canvas bar explains pop-up is transparent');
 await p.uncheck('#gpop');await wait(300);
 // --- from a team website (local copies of real SIDEARM pages) ---
 const http=require('http'),zlib=require('zlib'),fs=require('fs');
 const pageOf=f=>zlib.gunzipSync(fs.readFileSync(FIX+f));
 const site=http.createServer((q,r)=>{let b=null;if(q.url.includes('/roster'))b=pageOf('web_ufv_mvb_roster.html.gz');else if(q.url.includes('/stats'))b=pageOf('web_brandon_mvb_stats_2026.html.gz');
  else if(q.url.startsWith('/images/'))b=fs.readFileSync(HOME+'/web_test.jpg');r.writeHead(b?200:404);r.end(b||'')});
 await new Promise(res=>site.listen(0,'127.0.0.1',res));const SITE='http://127.0.0.1:'+site.address().port+'/sports/mens-volleyball/roster';
 await p.click('#btnSettings');await wait(300);await p.selectOption('#w_side','O');
 ok((await E(()=>$('w_team').value))==='BDN','opponent team ID filled in from the feed');
 await p.fill('#w_url',SITE);await p.fill('#w_team','UFV');await p.click('#w_hs');
 ok(await toastHas('Saved 14 headshots'),'headshots downloaded toast');ok((await E(()=>$('w_result').textContent)).includes('Saved (14)'),'headshot result list');
 ok(fs.existsSync(HOME+'/headshots/UFV/14.jpg'),'photo saved as headshots/UFV/14.jpg');
 await p.click('#w_hs');ok(await toastHas('already there, kept'),'second run keeps existing photos');
 await p.click('#w_stats');ok(await toastHas('possible mistake'),'season stats from the web, mistakes flagged');
 ok(await E(()=>!!$('ssInfo').querySelector('ul.chk')),'mistakes listed under the team');ok((await E(()=>$('ssInfo').textContent)).includes('from the web'),'season source says web');
 await shot('web_import');
 await p.fill('#w_url','https://example.com/nope');await p.click('#w_stats');ok(await toastHas("doesn't look like a team page"),'bad link explained');
 await p.selectOption('#w_side','O');const [fc]=await Promise.all([p.waitForEvent('filechooser'),p.click('#w_pdf')]);await fc.setFiles(FIX+'2026_Season_Stats_tru_wbb.pdf');
 ok(await toastHas('for the opponent'),'opponent season PDF uploaded from the web section');
 ok((await E(()=>S.status.season.columns.map(c=>c[0]))).includes('pts_avg'),'basketball PDF gives PTS AVG');
 await p.click('#btnSetClose');
 // --- headshot cropping ---
 await E(()=>{gi=0;buildAll()});await wait(600);await E(()=>setSel(['p1']));await wait(400);
 ok(await E(()=>$('cropHint').style.display!=='none'),'crop hint shown for a headshot');
 await p.fill('#i_zoom','200');await wait(500);ok((await E(()=>item().zoom))===200,'zoom stored on the item');
 await p.fill('#i_zoom','');await wait(400);ok((await E(()=>item().zoom))===undefined,'blank zoom = default (field removed)');
 await p.click('#btnSettings');await wait(300);await p.click('#btnHsCrop');await wait(1200);
 ok(await E(()=>!$('cropper').hidden),'crop editor opens');await p.selectOption('#crFolder','UFV');await wait(800);
 ok((await E(()=>$('crGrid').querySelectorAll('button').length))===14,'14 UFV thumbnails');
 await p.click('#crGrid button:nth-child(2)');await wait(800);
 await p.selectOption('#crAspect','1');await wait(200);
 const g2=await E(()=>{const r=$('crBox').querySelector('[data-c="se"]').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]});
 await p.mouse.move(g2[0],g2[1]);await p.mouse.down();await p.mouse.move(g2[0]-60,g2[1]-60,{steps:5});await p.mouse.up();
 const rect=await E(()=>[CR.rect,Math.abs(CR.rect[2]*$('crImg').naturalWidth-CR.rect[3]*$('crImg').naturalHeight)]);ok(rect[0][2]<1&&rect[1]<3,'square crop box: '+rect[0].map(v=>v.toFixed(2)));
 const b0=await E(()=>$('crBox').getBoundingClientRect().x);const bc=await E(()=>{const r=$('crBox').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]});
 await p.mouse.move(bc[0],bc[1]);await p.mouse.down();await p.mouse.move(bc[0]+20,bc[1]+10,{steps:4});await p.mouse.up();
 ok((await E(()=>$('crBox').getBoundingClientRect().x))>b0,'crop box moves');
 await shot('cropper');await p.click('#crSave');ok(await toastHas('cropped'),'crop saved toast');
 ok(fs.existsSync(HOME+'/headshots/UFV/_original/3.jpg'),'original kept in _original');
 ok(await E(()=>!!$('crGrid').querySelector('button.act .ct')),'thumbnail marked CROPPED');
 await p.click('#crReset');ok(await toastHas('back to the original'),'reset to original');
 await p.click('#crAll');await wait(200);await p.click('#popOk');ok(await toastHas('14 photos cropped'),'same crop for the whole team');
 // --- Photoshop background removal (fake osascript/Photoshop in tests) ---
 await p.click('#crBg');ok(await toastHas('Backgrounds removed: 14 of 14'),'Photoshop removed 14 backgrounds');await wait(1500);
 ok((await E(()=>$('crGrid').querySelectorAll('.ct.cut').length))===14,'thumbnails marked NO BG');
 ok(fs.existsSync(HOME+'/headshots/UFV/14.png')&&fs.existsSync(HOME+'/headshots/UFV/_with_background/14.jpg'),'14.png made, original kept');
 await shot('nobg');
 await p.click('#crBgUndo');await wait(200);await p.click('#popOk');ok(await toastHas('back to the original'),'backgrounds put back');
 ok(fs.existsSync(HOME+'/headshots/UFV/14.jpg')&&!fs.existsSync(HOME+'/headshots/UFV/14.png'),'original photo restored');
 await p.keyboard.press('Escape');await wait(200);ok(await E(()=>$('cropper').hidden),'Esc closes the crop editor');
 await wait(300);await p.check('#w_replace');await p.check('#w_bg');await p.fill('#w_url',SITE);await p.fill('#w_team','UFV');
 await p.click('#w_hs');ok(await toastHas('Backgrounds removed: 14 of 14'),'automatic background removal after Get headshots');
 await p.uncheck('#w_replace');await p.uncheck('#w_bg');site.close();
 await wait(2500);await p.selectOption('#s_opphs','UFV');await wait(600);ok((await E(()=>S.project.opp_headshots))==='UFV','opponent photo folder chosen');
 ok((await E(()=>$('w_team').value))==='UFV','web import saves to the chosen opponent folder');
 await p.selectOption('#s_opphs','');await wait(600);ok((await E(()=>S.project.opp_headshots))===undefined,'Auto removes the setting');
 await p.click('#btnSetClose');
 // --- quick player switch (type a number + Enter) ---
 await E(()=>{gi=0;buildAll()});await wait(800);await E(()=>document.activeElement.blur());await p.click('#gqU');await E(()=>document.activeElement.blur());
 const png=HOME+'/output/Lower_thirds/Player_card.png',m0=fs.existsSync(png)?fs.statSync(png).mtimeMs:0;
 await p.keyboard.press('1');ok((await E(()=>document.activeElement.id))==='gquick','typing a digit jumps to the player box');
 await p.keyboard.press('0');ok((await E(()=>$('gqmsg').textContent)).includes('#10'),'shows who #10 is before Enter: '+await E(()=>$('gqmsg').textContent));
 const t0=Date.now();await p.keyboard.press('Enter');ok((await E(()=>cur().player))==='U:10','Enter puts #10 on the graphic');
 let fresh=false;for(let i=0;i<40&&!fresh;i++){await wait(50);fresh=fs.existsSync(png)&&fs.statSync(png).mtimeMs>m0}
 ok(fresh,'output PNG rewritten in '+(Date.now()-t0)+' ms');ok(Date.now()-t0<1500,'player switch reaches the PNG fast');
 await p.keyboard.type('o8');await p.keyboard.press('Enter');ok((await E(()=>cur().player))==='O:8','o8 = opponent #8');
 await p.click('#gqO');await p.fill('#gquick','99');await p.keyboard.press('Enter');
 ok((await E(()=>cur().player))==='O:8'&&(await E(()=>$('gqmsg').className)).includes('err'),'unknown number refused, player unchanged');
 await shot('quickplayer');await p.keyboard.press('Escape');await p.click('#gqU');
 await p.keyboard.press('Control+z');await wait(300);
 // --- shortcuts + empty state ---
 await p.click('#btnKeys');await wait(200);ok((await E(()=>$('popB').querySelectorAll('kbd').length))>10,'shortcuts popover');await shot('shortcuts');await p.keyboard.press('Escape');
 await E(()=>{gi=S.project.graphics.findIndex(g=>!g.background);buildAll()});await wait(700);await shot('empty');
   // --- tab reachability ---
 const tabbed=new Set();await p.focus('#btnSettings');for(let i=0;i<40;i++){await p.keyboard.press('Tab');tabbed.add(await E(()=>document.activeElement.className||document.activeElement.id))}
 ok([...tabbed].some(x=>/^g( |$)/.test(x)),'graphics rows reachable by Tab');ok([...tabbed].some(x=>/ndi/.test(x)),'NDI pills reachable by Tab');
 const noLabel=await E(()=>[...document.querySelectorAll('input:not([type=file]),select,textarea')].filter(e=>!e.labels.length&&!e.getAttribute('aria-label')&&!e.closest('#pop')).map(e=>e.id));
 ok(!noLabel.length,'every input has a label '+noLabel);
 const noName=await E(()=>[...document.querySelectorAll('button')].filter(b=>!(b.textContent.trim()||b.getAttribute('aria-label'))).map(b=>b.id||b.className));
 ok(!noName.length,'every button has a name '+noName);
 const hs=await E(()=>document.documentElement.scrollWidth<=innerWidth);ok(hs,'no horizontal scroll');
 const real=errs.filter(e=>!/status of 500/.test(e));ok(!real.length,'no console errors '+JSON.stringify(real));
 console.log(fails?fails+' FAILED':'ALL PASSED');await b.close();process.exit(fails?1:0)})();
