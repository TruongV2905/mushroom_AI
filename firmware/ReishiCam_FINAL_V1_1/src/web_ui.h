#pragma once
static const char INDEX_HTML[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ReishiCam Live</title><style>
*{box-sizing:border-box}body{margin:0;background:#101819;color:#e9f2ef;font:15px system-ui,sans-serif}
main{max-width:1000px;margin:auto;padding:20px}h1{font-size:24px;margin:0 0 4px}small{color:#a2b5ad}
fieldset{border:1px solid #409c73;background:#152321;border-radius:10px;padding:12px 14px;margin:12px 0}
legend{font-weight:600;color:#8de1b2;padding:0 6px}
.bar{display:flex;flex-wrap:wrap;gap:9px;align-items:center;margin:10px 0}
button,select,input[type=text],input[type=password]{font:inherit;color:inherit;border:1px solid #476359;background:#263a33;border-radius:8px;padding:9px 12px}
input[type=text],input[type=password]{background:#101a18;min-width:180px}
button{cursor:pointer}button.primary{background:#247b57;border-color:#409c73;font-weight:600}
button.danger{background:#5a2626;border-color:#9e4747}
button:disabled,select:disabled{opacity:.45;cursor:wait}
.lanBanner{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;background:#162723;border:1px solid #35584b;border-radius:10px;padding:10px 14px;margin:12px 0}
.okBox{background:#153226;border:1px solid #409c73;border-radius:8px;padding:10px 12px;margin-top:8px;line-height:1.5}
#status{min-height:25px;color:#b4d6c6;overflow-wrap:anywhere}
#viewport{position:relative;overflow:hidden;width:100%;max-width:93.33vh;aspect-ratio:4/3;margin:12px auto;background:#060909;border-radius:12px;cursor:crosshair}
#cam{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;transform-origin:center;display:block}
#cam:not([src]){visibility:hidden}a{color:#8de1b2;font-weight:600}#fps{font-variant-numeric:tabular-nums;color:#a7dcca}
section{border-top:1px solid #30473d;margin-top:18px;padding-top:10px}label{display:flex;align-items:center;gap:8px}input[type=range]{accent-color:#4aa978}
</style></head><body><main>
<h1>ReishiCam Live</h1><small>OV5640 · S014-TF · V1.1 (Tapo-style Wi-Fi Onboarding)</small>

<div id="lanBanner" class="lanBanner" hidden>
  <span id="lanInfo"></span>
  <button class="danger" type="button" onclick="resetWifi()">Đổi / Reset Wi-Fi</button>
</div>

<form id="wifiForm" hidden><fieldset><legend>Bước 1: Kết nối ReishiCam vào Wi-Fi nhà (2.4 GHz)</legend>
<div class="bar">
  <label>Chọn Wi-Fi <select id="ssidList" onchange="pickSsid()"><option value="">-- Bấm Quét Wi-Fi --</option></select></label>
  <button type="button" id="scanBtn" onclick="scanWifi()">Quét Wi-Fi</button>
</div>
<div class="bar">
  <label>Tên Wi-Fi <input id="ssid" type="text" required maxlength="32" placeholder="Tên Wi-Fi 2.4 GHz" autocapitalize="none" spellcheck="false"></label>
  <label>Mật khẩu <input id="pass" type="password" maxlength="64" placeholder="Mật khẩu Wi-Fi" autocomplete="off"></label>
  <label><input type="checkbox" onchange="el('pass').type=this.checked?'text':'password'"> Hiện</label>
  <button class="primary" type="submit" id="joinBtn">Kết nối Wi-Fi nhà</button>
</div>
<div id="wifiMsg" role="status"></div>
<div id="joinedBox" class="okBox" hidden>
  <div>✅ Camera đã nối Wi-Fi nhà thành công!</div>
  <div>• Địa chỉ IP LAN: <a id="lanLink" href="#"></a></div>
  <div>• Địa chỉ cố định (mDNS): <a id="mdnsLink" href="#"></a></div>
  <div id="apCountdown" style="color:#ffd480;margin-top:4px"></div>
</div>
</fieldset></form>

<div class="bar">
<label>Video <select id="profile"><option value="preview_vga">VGA · 640 × 480</option><option value="preview_svga">SVGA · 800 × 600</option><option value="preview_hd">HD · 1280 × 720</option></select></label>
<button class="primary" onclick="preview()">Xem trực tiếp</button><button onclick="stopLive()">Dừng live</button><span id="fps">— FPS</span></div>
<div class="bar"><label>Zoom <input id="zoom" type="range" min="1" max="4" step="0.25" value="1" oninput="applyZoom()"><output id="zoomValue">1×</output></label>
<button onclick="resetZoom()">Về 1×</button><small id="crop">—</small></div>
<div class="bar">
  <label>Xoay dọc (SG90 · IO25) <input id="tilt" type="range" min="0" max="180" step="5" value="90" oninput="el('tiltVal').textContent=this.value+'°'" onchange="setTilt(this.value)"><output id="tiltVal">90°</output></label>
  <button type="button" onclick="setTilt(0)">0°</button>
  <button type="button" onclick="setTilt(45)">45°</button>
  <button type="button" onclick="setTilt(90)">90°</button>
  <button type="button" onclick="setTilt(135)">135°</button>
  <button type="button" onclick="setTilt(180)">180°</button>
  <button type="button" onclick="releaseTilt()">Thả lực</button>
</div>
<div id="viewport" title="Bấm vào vùng nấm hoặc QR để chọn tâm zoom"><img id="cam" alt="Ảnh camera" draggable="false"></div>
<div id="status" role="status">Sẵn sàng.</div>
<div class="bar"><button onclick="action('/af')">AF một lần</button><button onclick="action('/af_continuous')">AF liên tục</button><button onclick="action('/af_off')">Khóa AF</button><button onclick="action('/recover',true)">Khởi tạo lại</button></div>
<section><div class="bar"><label>Ảnh <select id="size"><option value="5MP">5 MP · 2560 × 1920</option><option value="UXGA">2 MP · 1600 × 1200</option><option value="HD">HD · 1280 × 720</option></select></label>
<label>JPEG <select id="quality"><option>10</option><option>12</option><option>8</option><option>16</option></select></label>
<button class="primary" onclick="shot()">Lấy nét &amp; chụp</button><a id="download" hidden download="reishi.jpg">Lưu ảnh gốc</a></div></section>
<script>
const el=id=>document.getElementById(id),cam=el('cam'),view=el('viewport'),msg=el('status'),dl=el('download');
const profiles={preview_vga:[640,480],preview_svga:[800,600],preview_hd:[1280,720]};
let scannedOnce=false;

async function scanWifi(){
  const btn=el('scanBtn'),list=el('ssidList');
  btn.disabled=true;el('wifiMsg').textContent='Đang quét mạng Wi-Fi 2.4 GHz quanh camera…';
  try{
    const data=await(await fetch('/wifi/scan',{cache:'no-store'})).json();
    list.innerHTML='<option value="">-- Chọn mạng Wi-Fi hoặc tự nhập --</option>';
    for(const n of (data.networks||[])){
      const opt=document.createElement('option');
      opt.value=n.ssid;
      opt.textContent=n.ssid+' ('+n.rssi+' dBm)'+(n.open?' [Mở]':'');
      list.appendChild(opt);
    }
    if((data.networks||[]).length){
      if(!el('ssid').value){list.selectedIndex=1;el('ssid').value=list.value;}
      el('wifiMsg').textContent='Tìm thấy '+data.networks.length+' mạng Wi-Fi 2.4 GHz.';
    }else el('wifiMsg').textContent='Chưa thấy mạng 2.4 GHz nào. Bạn có thể tự nhập tên Wi-Fi.';
  }catch{el('wifiMsg').textContent='Không quét được Wi-Fi. Thử bấm Quét Wi-Fi lại.';}
  finally{btn.disabled=false;}
}
function pickSsid(){if(el('ssidList').value)el('ssid').value=el('ssidList').value;}

async function wifiStatus(){
  const state=await(await fetch('/wifi',{cache:'no-store'})).json();
  el('wifiForm').hidden=!state.setup;
  const onLan=!state.setup && !!state.ip;
  el('lanBanner').hidden=!onLan;
  if(onLan){
    el('lanInfo').textContent='📶 Đã kết nối Wi-Fi: '+(state.connected_ssid||state.saved_ssid||'LAN')+' · IP: '+state.ip+' · http://'+(state.hostname||'reishicam.local');
  }
  if(state.setup && !scannedOnce){scannedOnce=true;scanWifi().catch(()=>{});}
  const joined=!!state.ip;
  el('joinedBox').hidden=!joined;
  if(joined){
    const ipUrl='http://'+state.ip;
    const mdnsUrl='http://'+(state.hostname||'reishicam.local');
    el('lanLink').href=ipUrl;el('lanLink').textContent=ipUrl;
    el('mdnsLink').href=mdnsUrl;el('mdnsLink').textContent=mdnsUrl;
    const sec=Math.ceil((state.ap_off_in_ms||0)/1000);
    el('apCountdown').textContent=sec>0
      ? ('Sóng Wi-Fi cài đặt của camera sẽ tự tắt sau ~'+sec+'s. Hãy chuyển máy tính/điện thoại về Wi-Fi nhà rồi mở địa chỉ trên.')
      : 'Hãy chuyển máy tính/điện thoại về Wi-Fi nhà rồi mở địa chỉ trên.';
  }
  const labels={
    joining:'⏳ Camera đang thử kết nối vào Wi-Fi nhà…',
    failed:'❌ Kết nối thất bại. Kiểm tra đúng Wi-Fi 2.4 GHz và mật khẩu rồi thử lại.',
    storage:'⚠️ Camera chưa lưu được cấu hình vào bộ nhớ Flash.'
  };
  if(labels[state.state])el('wifiMsg').textContent=labels[state.state];
}

el('wifiForm').onsubmit=async e=>{
  e.preventDefault();
  const encode=new TextEncoder(),ssid=encode.encode(el('ssid').value.trim()),pass=encode.encode(el('pass').value);
  if(!ssid.length || ssid.length>32 || pass.length>64 || (pass.length && pass.length<8)){
    el('wifiMsg').textContent='Tên Wi-Fi cần 1–32 byte, mật khẩu 8–64 ký tự (hoặc để trống nếu Wi-Fi không mật khẩu).';return;
  }
  el('joinBtn').disabled=true;
  try{
    const response=await fetch('/wifi',{method:'POST',headers:{'X-Reishi-Setup':'1'},body:new Uint8Array([ssid.length,...ssid,...pass])});
    if(!response.ok)throw Error(response.status);
    el('pass').value='';
    await wifiStatus();
  }catch{el('wifiMsg').textContent='Hãy kết nối vào Wi-Fi ReishiCam-FINAL (192.168.4.1) rồi thử lại.';}
  finally{el('joinBtn').disabled=false;}
};

async function resetWifi(){
  if(!confirm('Xóa Wi-Fi nhà hiện tại và bật lại sóng Wi-Fi cài đặt ReishiCam-FINAL (192.168.4.1)?'))return;
  try{
    await fetch('/wifi/reset',{method:'POST',headers:{'X-Reishi-Setup':'1'}});
    msg.textContent='Đã bật lại chế độ cài đặt! Hãy nối vào Wi-Fi ReishiCam-FINAL và mở http://192.168.4.1';
  }catch(e){msg.textContent='Lỗi reset Wi-Fi: '+e.message;}
}

wifiStatus().catch(()=>{});
setInterval(()=>{if(!el('wifiForm').hidden)wifiStatus().catch(()=>{});},2500);

let blobUrl=null,busy=false,live=false,w=640,h=480,tx=.5,ty=.5,cx=.5,cy=.5,pollBusy=false,viewEpoch=0;
function clamp(v,a,b){return Math.max(a,Math.min(b,v))}
function dimensions(a,b){w=a;h=b;view.style.aspectRatio=a+'/'+b;view.style.maxWidth=(70*a/b)+'vh';applyZoom()}
function applyZoom(){const z=Number(el('zoom').value),r=.5/z;cx=clamp(tx,r,1-r);cy=clamp(ty,r,1-r);
cam.style.transform='translate('+((.5-cx)*z*100)+'%, '+((.5-cy)*z*100)+'%) scale('+z+')';
el('zoomValue').textContent=z.toFixed(2).replace(/\.?0+$/,'')+'×';el('crop').textContent='Vùng ảnh: '+Math.floor(w/z)+' × '+Math.floor(h/z)+' px'}
function resetZoom(){tx=ty=.5;el('zoom').value=1;applyZoom()}
view.onclick=e=>{if(!cam.hasAttribute('src'))return;const rect=view.getBoundingClientRect(),z=Number(el('zoom').value);
tx=clamp(cx+((e.clientX-rect.left)/rect.width-.5)/z,0,1);ty=clamp(cy+((e.clientY-rect.top)/rect.height-.5)/z,0,1);applyZoom()}
function stopLocal(){++viewEpoch;live=false;cam.removeAttribute('src');el('fps').textContent='— FPS';if(blobUrl){URL.revokeObjectURL(blobUrl);blobUrl=null;}dl.hidden=true}
async function call(url,method='POST'){const r=await fetch(url,{method,cache:'no-store'});if(!r.ok)throw Error((await r.text())||r.status);return r}
async function run(fn){if(busy)return;busy=true;document.querySelectorAll('button,select').forEach(b=>b.disabled=true);
try{await fn()}catch(e){msg.textContent='Lỗi: '+e.message}finally{busy=false;document.querySelectorAll('button,select').forEach(b=>b.disabled=false)}}
function preview(){run(async()=>{stopLocal();msg.textContent='Đang chuyển chế độ...';const p=el('profile').value;
await call('/mode?value='+p);dimensions(...profiles[p]);live=true;cam.src='http://'+location.hostname+':81/stream?t='+Date.now();msg.textContent='Live '+w+' × '+h;})}
function stopLive(){run(async()=>{stopLocal();await call('/stream_stop');msg.textContent='Đã dừng live.'})}
cam.onerror=()=>{if(live){live=false;el('fps').textContent='— FPS';msg.textContent='Stream đã ngắt. Bấm Xem trực tiếp để mở lại.'}}
function shot(){run(async()=>{stopLocal();msg.textContent='Đang lấy nét và chụp ảnh...';const r=await call('/shot?size='+el('size').value+'&quality='+el('quality').value+'&focus=1');
dimensions(Number(r.headers.get('X-Image-Width')),Number(r.headers.get('X-Image-Height')));resetZoom();
blobUrl=URL.createObjectURL(await r.blob());cam.src=blobUrl;dl.href=blobUrl;dl.hidden=false;msg.textContent=w+' × '+h+' | AF: '+r.headers.get('X-AF-State');})}
function action(path,close=false){run(async()=>{if(close)stopLocal();msg.textContent='Đang xử lý...';msg.textContent=await(await call(path)).text();})}
async function setTilt(angle){
  const a=Math.max(0,Math.min(180,Math.round(Number(angle)||0)));
  el('tilt').value=a;el('tiltVal').textContent=a+'°';
  try{
    msg.textContent='Đang xoay góc '+a+'°...';
    const r=await(await call('/servo?angle='+a+'&hold=1')).json();
    msg.textContent='Servo SG90 (GPIO '+r.pin+'): '+r.angle+'° (đang giữ góc)';
  }catch(e){msg.textContent='Lỗi servo: '+e.message;}
}
async function releaseTilt(){
  try{
    await call('/servo?hold=0');
    msg.textContent='Đã thả xung servo (nghỉ mô-tơ).';
  }catch(e){msg.textContent='Lỗi thả servo: '+e.message;}
}
async function poll(){if(pollBusy||busy)return;pollBusy=true;const epoch=viewEpoch;try{const s=await(await call('/status','GET')).json();if(epoch!==viewEpoch||busy)return;
if(typeof s.servo_angle==='number' && document.activeElement!==el('tilt')){el('tilt').value=s.servo_angle;el('tiltVal').textContent=s.servo_angle+'°';}
if(live && (!s.preview || s.width!==w || s.height!==h)){stopLocal();msg.textContent='Camera đã chuyển mode. Mở live lại nếu cần.'}
if(live){el('fps').textContent=Number(s.stream_fps||0).toFixed(1)+' FPS';}
}catch(e){if(live)el('fps').textContent='Mất kết nối';}finally{pollBusy=false}}
dimensions(640,480);setInterval(poll,2000);
</script></main></body></html>)HTML";
