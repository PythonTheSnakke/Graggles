import re
#!/usr/bin/env python3
"""Flat-vector explainer renderer: SVG scenes driven frame-by-frame in headless Chromium, piped to FFmpeg."""
from __future__ import annotations

import os
import subprocess
import sys
import traceback

from common import (
    HEIGHT, OUTPUT_DIR, PALETTES, SCRIPT_PATH, TIMING_PATH, VOICEOVER_PATH, WIDTH,
    fail, load_json, mux_clips, require_binary,
)

FPS = int(os.environ.get("FPS", "30"))

HTML = r"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
html,body{margin:0;padding:0;width:1080px;height:1920px;overflow:hidden;background:#000}
svg{display:block}
</style></head>
<body>
<svg id="stage" xmlns="http://www.w3.org/2000/svg" width="1080" height="1920" viewBox="0 0 1080 1920">
<defs>
<linearGradient id="bg" x1="0" y1="0" x2="0.3" y2="1"><stop id="bg0" offset="0" stop-color="#000"/><stop id="bg1" offset="1" stop-color="#000"/></linearGradient>
<radialGradient id="glow"><stop offset="0" stop-color="#ffffff" stop-opacity="0.45"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>
</defs>
<rect width="1080" height="1920" fill="url(#bg)"/>
<g id="cam"><g id="stars"></g><g id="shapes"></g><g id="waves"></g><g id="hero"></g><g id="orbiters"></g></g>
<g id="headline"></g>
<rect id="fade" width="1080" height="1920" fill="#000" opacity="0"/>
</svg>
<script>
(function(){
const W=1080,H=1920;
const FONT="Poppins, 'Segoe UI', 'DejaVu Sans', 'Liberation Sans', Arial, sans-serif";
const $=id=>document.getElementById(id);
const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
const ease=t=>t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2;
const easeOutBack=t=>{const c1=1.70158,c3=c1+1;return 1+c3*Math.pow(t-1,3)+c1*Math.pow(t-1,2)};
function rng(seed){let a=seed>>>0;return()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
function hex2rgb(h){h=h.replace('#','');return[parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)]}
function mix(a,b,t){const x=hex2rgb(a),y=hex2rgb(b);const m=i=>Math.round(x[i]+(y[i]-x[i])*t);return'#'+[0,1,2].map(i=>m(i).toString(16).padStart(2,'0')).join('')}
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function wrap(text,max){const w=String(text).toUpperCase().split(/\s+/).filter(Boolean);const lines=[];let cur="";for(const x of w){if((cur+" "+x).trim().length>max&&cur){lines.push(cur);cur=x}else cur=(cur+" "+x).trim()}if(cur)lines.push(cur);return lines.slice(0,3)}

const ICONS={
atom:(t,P)=>{let s='';[0,60,120].forEach((r,i)=>{const th=t*2.2+i*2.1;s+=`<g transform="rotate(${r})"><ellipse rx="92" ry="32" fill="none" stroke="${P.light}" stroke-width="6" opacity=".9"/><circle cx="${92*Math.cos(th)}" cy="${32*Math.sin(th)}" r="10" fill="${[P.a1,P.a2,P.a3][i]}"/></g>`});return s+`<circle r="20" fill="${P.a3}"/><circle r="11" fill="${P.a1}"/>`},
planet:(t,P)=>`<g transform="rotate(-20)"><ellipse rx="100" ry="26" fill="none" stroke="${P.a2}" stroke-width="12" opacity=".9"/><circle r="58" fill="${P.a1}"/><path d="M-52 -26 Q0 -10 52 -26" stroke="${P.a3}" stroke-width="9" fill="none" opacity=".85"/><path d="M-57 10 Q0 26 57 10" stroke="${P.a3}" stroke-width="9" fill="none" opacity=".6"/><circle cx="-22" cy="30" r="8" fill="${P.light}" opacity=".35"/><path d="M-100 0 A100 26 0 0 0 100 0" fill="none" stroke="${P.a2}" stroke-width="12"/></g>`,
star:(t,P)=>{let pts='';for(let i=0;i<10;i++){const r=i%2?40:95,a=-Math.PI/2+i*Math.PI/5;pts+=`${r*Math.cos(a)},${r*Math.sin(a)} `}return`<circle r="110" fill="url(#glow)"/><g transform="rotate(${t*20})"><polygon points="${pts}" fill="${P.a3}" stroke="${P.light}" stroke-width="5" stroke-linejoin="round"/></g><circle r="22" fill="${P.light}" opacity=".6"/>`},
drop:(t,P)=>{const k=(t*0.8)%1;return`<path d="M0 -92 C42 -36 62 -6 62 26 A62 62 0 0 1 -62 26 C-62 -6 -42 -36 0 -92Z" fill="${P.a2}"/><path d="M-30 20 Q-30 50 -6 58" stroke="${P.light}" stroke-width="9" stroke-linecap="round" fill="none" opacity=".7"/><ellipse cy="96" rx="${40+60*k}" ry="${10+14*k}" fill="none" stroke="${P.light}" stroke-width="5" opacity="${1-k}"/>`},
brain:(t,P)=>{const b=1+0.03*Math.sin(t*4);return`<g transform="scale(${b})"><circle cx="-34" cy="-8" r="52" fill="${P.a1}"/><circle cx="34" cy="-8" r="52" fill="${P.a1}"/><circle cx="-20" cy="-48" r="38" fill="${P.a1}"/><circle cx="22" cy="-48" r="38" fill="${P.a1}"/><circle cx="-22" cy="34" r="40" fill="${P.a1}"/><circle cx="22" cy="34" r="40" fill="${P.a1}"/><path d="M0 -84 L0 72" stroke="${P.dark}" stroke-width="6" opacity=".55"/><path d="M-70 -10 Q-48 -34 -26 -10 M-62 30 Q-40 8 -16 30 M26 -10 Q48 -34 70 -10 M16 30 Q40 8 62 30 M-30 -60 Q-12 -76 -6 -56 M30 -60 Q12 -76 6 -56" stroke="${P.dark}" stroke-width="6" fill="none" stroke-linecap="round" opacity=".5"/><circle cx="-34" cy="-8" r="7" fill="${P.a3}" opacity="${.5+.5*Math.sin(t*6)}"/><circle cx="40" cy="20" r="7" fill="${P.a3}" opacity="${.5+.5*Math.sin(t*6+2)}"/></g>`},
clock:(t,P)=>{let ticks='';for(let i=0;i<12;i++)ticks+=`<line x1="0" y1="-70" x2="0" y2="${i%3===0?-52:-60}" transform="rotate(${i*30})" stroke="${P.dark}" stroke-width="${i%3===0?7:4}" stroke-linecap="round"/>`;return`<circle cx="-62" cy="-70" r="16" fill="${P.a3}"/><circle cx="62" cy="-70" r="16" fill="${P.a3}"/><circle r="88" fill="${P.light}" stroke="${P.a1}" stroke-width="12"/>${ticks}<line y2="-58" stroke="${P.a1}" stroke-width="7" stroke-linecap="round" transform="rotate(${t*60})"/><line y2="-36" stroke="${P.dark}" stroke-width="9" stroke-linecap="round" transform="rotate(${t*5})"/><circle r="9" fill="${P.a3}"/>`},
bulb:(t,P)=>{let rays='';for(let i=0;i<8;i++){const g=0.6+0.4*Math.sin(t*5+i);rays+=`<line x1="0" y1="-84" x2="0" y2="${-84-22*g}" transform="translate(0 -14) rotate(${i*45})" stroke="${P.a3}" stroke-width="9" stroke-linecap="round"/>`}return`${rays}<circle cy="-14" r="62" fill="${P.a3}"/><path d="M-30 36 L30 36 L24 56 L-24 56Z" fill="${P.a3}"/><path d="M-14 28 L-14 2 L0 16 L14 2 L14 28" stroke="${P.a1}" stroke-width="6" fill="none" stroke-linejoin="round"/><rect x="-26" y="56" width="52" height="14" rx="5" fill="${P.light}"/><rect x="-20" y="72" width="40" height="12" rx="5" fill="${P.light}" opacity=".8"/><circle cx="-26" cy="-34" r="9" fill="${P.light}" opacity=".6"/>`},
rocket:(t,P)=>{const f=1+0.25*Math.sin(t*30);return`<g transform="translate(0 ${Math.sin(t*5)*4}) rotate(18)"><polygon points="-14,52 0,${52+46*f} 14,52" fill="${P.a3}"/><polygon points="-8,52 0,${52+26*f} 8,52" fill="${P.light}"/><path d="M-34 10 L-62 52 L-30 44Z M34 10 L62 52 L30 44Z" fill="${P.a1}"/><path d="M0 -92 C38 -52 38 14 28 54 L-28 54 C-38 14 -38 -52 0 -92Z" fill="${P.light}"/><path d="M0 -92 C20 -70 28 -50 30 -30 L-30 -30 C-28 -50 -20 -70 0 -92Z" fill="${P.a1}"/><circle cy="-6" r="16" fill="${P.a2}" stroke="${P.dark}" stroke-width="5"/></g>`},
gear:(t,P)=>{let teeth='';for(let i=0;i<8;i++)teeth+=`<rect x="-14" y="-88" width="28" height="30" rx="5" fill="${P.a2}" transform="rotate(${i*45})"/>`;return`<g transform="rotate(${t*30})">${teeth}<circle r="68" fill="${P.a2}"/><circle r="40" fill="${P.dark}" opacity=".35"/><circle r="22" fill="${P.light}"/></g>`},
wave:(t,P)=>{let s='';[[P.a2,0,1],[P.a1,1.2,.8],[P.a3,2.4,.6]].forEach(([c,ph,am],k)=>{let d='';for(let x=-100;x<=100;x+=5){const y=Math.sin(x/22+t*3+ph)*28*am+(k-1)*34;d+=(x===-100?'M':'L')+x+' '+y+' '}s+=`<path d="${d}" fill="none" stroke="${c}" stroke-width="16" stroke-linecap="round"/>`});return s},
earth:(t,P)=>{const off=(t*14)%220;const blob=dx=>`<g transform="translate(${dx} 0)"><path d="M-60 -30 Q-40 -60 -5 -45 Q15 -20 -10 0 Q-30 15 -50 5Z" fill="${P.a3}"/><path d="M30 10 Q60 0 70 30 Q60 60 30 50Z" fill="${P.a3}"/><path d="M-20 40 Q0 30 10 55 Q-5 70 -25 62Z" fill="${P.a3}"/></g>`;return`<defs><clipPath id="ec"><circle r="80"/></clipPath></defs><circle r="80" fill="${P.a2}"/><g clip-path="url(#ec)">${blob(-off)}${blob(220-off)}</g><circle r="80" fill="none" stroke="${P.light}" stroke-width="5" opacity=".6"/><path d="M-50 -50 Q-20 -70 20 -66" stroke="${P.light}" stroke-width="8" stroke-linecap="round" fill="none" opacity=".5"/>`},
cell:(t,P)=>{const w=(a,k)=>a+3*Math.sin(t*3+k);return`<circle r="${w(86,0)}" fill="${P.a1}" opacity=".35" stroke="${P.a1}" stroke-width="7"/><circle cx="12" cy="-4" r="32" fill="${P.a2}"/><circle cx="12" cy="-4" r="12" fill="${P.dark}" opacity=".5"/><ellipse cx="-42" cy="30" rx="18" ry="11" fill="${P.a3}" transform="rotate(${20+10*Math.sin(t*2)} -42 30)"/><circle cx="-34" cy="-42" r="11" fill="${P.a3}"/><circle cx="48" cy="44" r="9" fill="${P.a3}"/><ellipse cx="46" cy="-40" rx="14" ry="8" fill="${P.light}" opacity=".7"/>`},
question:(t,P)=>`<circle r="86" fill="${P.a1}"/><text y="4" text-anchor="middle" dominant-baseline="central" font-family="${FONT}" font-weight="900" font-size="150" fill="${P.light}">?</text><circle cx="62" cy="-62" r="10" fill="${P.a3}" opacity="${.5+.5*Math.sin(t*5)}"/>`
};

function shapeSvg(sh,t,P){
  const x=sh.x+Math.sin(t*0.5+sh.ph)*sh.amp,y=sh.y+Math.cos(t*0.4+sh.ph)*sh.amp,rot=sh.rot+sh.spin*t,c=P[sh.c],s=sh.s;let g='';
  switch(sh.k){
    case 0:g=`<circle r="${s}" fill="${c}"/>`;break;
    case 1:g=`<circle r="${s}" fill="none" stroke="${c}" stroke-width="${s*0.18}"/>`;break;
    case 2:g=`<polygon points="0,${-s} ${s*0.87},${s*0.5} ${-s*0.87},${s*0.5}" fill="${c}"/>`;break;
    case 3:{let p='';for(let i=0;i<6;i++){const a=i*Math.PI/3;p+=`${s*Math.cos(a)},${s*Math.sin(a)} `}g=`<polygon points="${p}" fill="${c}"/>`;break}
    default:g=`<rect x="${-s*0.15}" y="${-s*0.5}" width="${s*0.3}" height="${s}" rx="${s*0.1}" fill="${c}"/><rect x="${-s*0.5}" y="${-s*0.15}" width="${s}" height="${s*0.3}" rx="${s*0.1}" fill="${c}"/>`;
  }
  return`<g transform="translate(${x} ${y}) rotate(${rot})" opacity="${sh.op}">${g}</g>`;
}
function wavePath(y0,amp,freq,ph){let d=`M0 ${H} L0 ${y0}`;for(let x=0;x<=W;x+=30)d+=` L${x} ${y0+Math.sin(x*freq+ph)*amp}`;return d+` L${W} ${H}Z`}

let S=null;
window.setScene=function(cfg){
  const P=Object.assign({},cfg.pal);P.dark=P.bg1;
  S={P:P,icon:cfg.icon,svg:cfg.svg||"",secondary:cfg.secondary||[],motion:cfg.motion,duration:cfg.duration,lines:wrap(cfg.headline||"",14)};
  $("bg0").setAttribute("stop-color",P.bg1);$("bg1").setAttribute("stop-color",P.bg2);
  const r=rng(cfg.seed);
  S.shapes=[];for(let i=0;i<16;i++)S.shapes.push({k:Math.floor(r()*5),x:r()*W,y:r()*1500,s:30+r()*110,rot:r()*360,spin:(r()-.5)*30,ph:r()*6.28,amp:10+r()*30,c:["a1","a2","a3","light"][Math.floor(r()*4)],op:.07+r()*.09});
  S.stars=[];for(let i=0;i<40;i++)S.stars.push({x:r()*W,y:r()*H,s:1.5+r()*3,ph:r()*6.28});
};

window.renderFrame=function(t,p){
  const P=S.P,e=ease(clamp(p,0,1));let sc=1,dx=0,dy=0;
  switch(S.motion){
    case"zoom_in":sc=1+0.16*e;break;
    case"zoom_out":sc=1.16-0.16*e;break;
    case"pan_left":sc=1.12;dx=40-80*e;break;
    case"pan_right":sc=1.12;dx=-40+80*e;break;
    case"pan_up":sc=1.12;dy=50-100*e;break;
    default:sc=1.05;
  }
  $("cam").setAttribute("transform",`translate(540 960) scale(${sc}) translate(-540 -960) translate(${dx} ${dy})`);
  $("stars").innerHTML=S.stars.map(s=>`<circle cx="${s.x}" cy="${s.y}" r="${s.s}" fill="${P.light}" opacity="${.25+.45*Math.abs(Math.sin(t*1.5+s.ph))}"/>`).join('');
  $("shapes").innerHTML=S.shapes.map(sh=>shapeSvg(sh,t,P)).join('');
  $("waves").innerHTML=`<path d="${wavePath(1720,18,0.006,t*0.8)}" fill="${mix(P.bg1,'#000000',0.35)}"/><path d="${wavePath(1790,14,0.008,t*1.1+2)}" fill="${mix(P.bg2,'#000000',0.45)}"/>`;
  const pop=easeOutBack(clamp(t/0.7,0,1)),bob=Math.sin(t*1.6)*14,rot=Math.sin(t*0.9)*3;
  const iconFn=ICONS[S.icon]||ICONS.question; const art=S.svg&&S.svg.length>40?S.svg:`<g transform="scale(2.8)">${art}</g>`; } catch(e) { $("hero").innerHTML=`<g transform="translate(540 ${820+bob}) scale(2.8)">${iconFn(t,P)}</g>`; }const art=S.svg&&S.svg.length>20?S.svg:`<g transform="scale(2.8)">${art}</g>`; } catch(e) { $("hero").innerHTML=`<g transform="translate(540 ${820+bob}) scale(2.8)">${iconFn(t,P)}</g>`; }
  const art=S.svg&&S.svg.length>20?S.svg:`<g transform="scale(2.8)">${art}</g>`; } catch(e) { $("hero").innerHTML=`<g transform="translate(540 ${820+bob}) scale(2.8)">${iconFn(t,P)}</g>`; }
  try { $("hero").innerHTML=`<circle cx="540" cy="800" r="${390*pop}" fill="${P.light}" opacity=".06"/><circle cx="540" cy="800" r="${280*pop}" fill="${P.a2}" opacity=".08"/><g transform="translate(540 ${800+bob}) rotate(${rot}) scale(${Math.max(pop,0.001)})">${art}</g>`; } catch(e) { $("hero").innerHTML=`<g transform="translate(540 ${820+bob}) scale(2.8)">${iconFn(t,P)}</g>`; }
  let orb='';
  S.secondary.slice(0,2).forEach((name,k)=>{
    const fn=ICONS[name];if(!fn)return;
    const a=t*0.8+k*Math.PI,pk=easeOutBack(clamp((t-0.3-0.2*k)/0.6,0,1));
    orb+=`<g transform="translate(${540+400*Math.cos(a)} ${820+150*Math.sin(a)}) scale(${0.95*Math.max(pk,0.001)})">${fn(t+k,P)}</g>`;
  });
  $("orbiters").innerHTML=orb;
  const lines=S.lines,fs=lines.length>2?88:104,ta=clamp((t-0.35)/0.5,0,1),a=easeOutBack(ta),op=clamp((t-0.35)/0.25,0,1);
  let h=`<g opacity="${op}" transform="translate(0 ${(1-a)*60})">`;
  lines.forEach((ln,i)=>{h+=`<text x="540" y="${1380+i*fs*1.12}" text-anchor="middle" font-family="${FONT}" font-weight="800" font-size="${fs}" fill="${P.light}" stroke="${P.bg1}" stroke-width="12" stroke-linejoin="round" paint-order="stroke">${esc(ln)}</text>`});
  h+=`<rect x="${540-110*a}" y="${1380+(lines.length-1)*fs*1.12+34}" width="${220*a}" height="12" rx="6" fill="${P.a3}"/></g>`;
  $("headline").innerHTML=h;
  $("fade").setAttribute("opacity",String(0.65*(1-clamp(t/0.25,0,1))));
};
window.__ready=true;
})();
</script></body></html>
"""


def render_scene(page, cfg: dict, n_frames: int, fps: int, out_path) -> None:
    page.evaluate("cfg => window.setScene(cfg)", cfg)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps),
        "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", str(fps), "-movflags", "+faststart", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n_frames):
            t = i / fps
            p = i / max(1, n_frames - 1)
            page.evaluate("([t, p]) => window.renderFrame(t, p)", [t, p])
            proc.stdin.write(page.screenshot(type="jpeg", quality=90))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    finally:
        if proc.poll() is None and proc.stdin and not proc.stdin.closed:
            try:
                proc.stdin.close()
            except OSError:
                pass
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed while encoding {out_path}:\n{err[-2000:]}")


def clean_svg(raw: str) -> str:
    s = re.sub(r"<script.*?>.*?</script>", "", str(raw or ""), flags=re.I | re.S)
    s = re.sub(r"on\w+\s*=", "", s, flags=re.I)
    return s.strip()

def main() -> None:
    script = load_json(SCRIPT_PATH)
    timing = load_json(TIMING_PATH)
    if script.get("style") != "kurzgesagt":
        fail("script.json was not generated with VIDEO_STYLE=kurzgesagt.")
    scenes, timed = script["scenes"], timing["scenes"]
    if len(scenes) != len(timed):
        fail("script.json and timing.json disagree on the number of scenes.")
    if not VOICEOVER_PATH.exists():
        fail(f"Missing {VOICEOVER_PATH}. Run scripts/generate_voice.py first.")
    require_binary("ffmpeg")
    require_binary("ffprobe")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        fail("Playwright is not installed. Run: pip install -r requirements.txt && playwright install --with-deps chromium")

    clip_dir = OUTPUT_DIR / "clips_kurzgesagt"
    clip_dir.mkdir(parents=True, exist_ok=True)
    clips = []

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--no-sandbox", "--disable-gpu", "--font-render-hinting=none"])
        except Exception as exc:  # noqa: BLE001
            fail(f"Could not launch Chromium (run 'playwright install --with-deps chromium'): {exc}")
        try:
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
            page.set_content(HTML)
            page.wait_for_function("window.__ready === true", timeout=30000)
            page.evaluate("document.fonts.ready")

            for i, (scene, tm) in enumerate(zip(scenes, timed)):
                f0, f1 = round(tm["start"] * FPS), round(tm["end"] * FPS)
                n_frames = max(1, f1 - f0)
                cfg = {
                    "pal": PALETTES[scene["palette"]],
                    "icon": scene["icon"], "svg": clean_svg(scene.get("svg_layers", "")), "svg": clean_svg(scene.get("svg_layers", "")), "svg": clean_svg(scene.get("svg_layers", "")),
                    "secondary": scene.get("secondary_icons", []),
                    "motion": scene["motion"],
                    "headline": scene.get("headline", ""),
                    "seed": i * 7919 + 13,
                    "duration": n_frames / FPS,
                }
                out = clip_dir / f"scene_{i + 1:02d}.mp4"
                print(f"[kurz] scene {i + 1}/{len(scenes)}: {n_frames} frames", flush=True)
                render_scene(page, cfg, n_frames, FPS, out)
                clips.append(out)
        finally:
            browser.close()

    mux_clips(clips, VOICEOVER_PATH, OUTPUT_DIR / "final_kurzgesagt.mp4")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        fail("Interrupted.", 130)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        fail(f"Unexpected error: {exc}")
