"""Dependency-free, responsive owner portal; all dynamic text is escaped by callers."""
from html import escape

CSS = """
:root{
  color-scheme:dark;
  --bg:#090b10;
  --bg-glow:rgba(79,108,247,.16);
  --panel:#11151f;
  --raised:#171c29;
  --inset:#0b0e15;
  --line:rgba(255,255,255,.09);
  --line-strong:rgba(255,255,255,.19);
  --text:#f3f5fa;
  --muted:#9aa3b5;
  --accent:#8ea6ff;
  --accent-bg:#f2f4fa;
  --accent-fg:#0d1018;
  --ok:#34d399;
  --ok-bg:rgba(16,185,129,.14);
  --ok-line:rgba(52,211,153,.35);
  --warn:#fbbf24;
  --warn-bg:rgba(245,158,11,.13);
  --warn-line:rgba(251,191,36,.35);
  --danger:#fda4af;
  --danger-bg:rgba(244,63,94,.14);
  --danger-line:rgba(251,113,133,.4);
  --info:#93c5fd;
  --info-bg:rgba(59,130,246,.14);
  --info-line:rgba(147,197,253,.35);
}
@media (prefers-color-scheme:light){
  :root{
    color-scheme:light;
    --bg:#f6f7fb;
    --bg-glow:rgba(69,92,233,.08);
    --panel:#ffffff;
    --raised:#f2f4f9;
    --inset:#eef1f7;
    --line:rgba(15,23,42,.09);
    --line-strong:rgba(15,23,42,.2);
    --text:#0f172a;
    --muted:#475569;
    --accent:#3552d6;
    --accent-bg:#0f172a;
    --accent-fg:#ffffff;
    --ok:#047857;
    --ok-bg:rgba(16,185,129,.12);
    --ok-line:rgba(5,150,105,.28);
    --warn:#b45309;
    --warn-bg:rgba(245,158,11,.14);
    --warn-line:rgba(217,119,6,.3);
    --danger:#be123c;
    --danger-bg:rgba(244,63,94,.11);
    --danger-line:rgba(225,29,72,.3);
    --info:#1d4ed8;
    --info-bg:rgba(59,130,246,.11);
    --info-line:rgba(37,99,235,.28);
  }
}
*{box-sizing:border-box}
body{
  margin:0;
  background:radial-gradient(ellipse 80% 420px at 50% 0,var(--bg-glow),transparent 70%),var(--bg);
  color:var(--text);
  font:15px/1.6 ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  min-height:100vh;
  -webkit-font-smoothing:antialiased;
}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.topbar{
  position:sticky;top:0;z-index:20;
  border-bottom:1px solid var(--line);
  background:color-mix(in srgb,var(--bg) 86%,transparent);
  backdrop-filter:blur(14px);
}
.topbar-inner,main,footer{width:min(980px,calc(100% - 32px));margin-inline:auto}
.topbar-inner{display:flex;justify-content:space-between;align-items:center;padding:14px 0;gap:16px;flex-wrap:wrap}
.brand{display:inline-flex;align-items:center;gap:11px;font-weight:700;font-size:15px;color:var(--text);letter-spacing:-.02em}
.brand:hover{text-decoration:none;opacity:.9}
.logo{width:34px;height:34px;flex-shrink:0}
.mode-tag{
  font:600 11px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
  text-transform:uppercase;letter-spacing:.08em;
  padding:4px 8px;border-radius:999px;
  border:1px solid var(--line-strong);color:var(--muted);background:var(--raised);
}
nav{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
nav a{
  font-size:13px;font-weight:500;color:var(--muted);
  padding:6px 11px;border-radius:8px;transition:background-color .15s,color .15s;
}
nav a:hover{text-decoration:none;color:var(--text);background:var(--raised)}
nav a[aria-current]{
  color:var(--text);font-weight:650;background:var(--raised);
  box-shadow:inset 0 0 0 1px var(--line-strong);
}
main{padding-top:10px}
.hero{padding:38px 0 22px}
.eyebrow{
  font:700 11px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;
  text-transform:uppercase;letter-spacing:.16em;color:var(--accent);
}
h1{font-size:clamp(28px,4.5vw,42px);line-height:1.12;letter-spacing:-.035em;margin:10px 0 12px;font-weight:700}
h2{font-size:18px;letter-spacing:-.02em;margin:0 0 10px;font-weight:650}
h3{font-size:15px;margin:0;font-weight:600}
p{color:var(--muted);margin:6px 0 16px}
.panel{
  background:var(--panel);border:1px solid var(--line);
  border-radius:16px;padding:24px;margin:18px 0;
  box-shadow:0 12px 36px rgba(0,0,0,.14);
}
.narrow{max-width:500px;margin:56px auto}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}
.stats-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:18px 0}
.stat-card{
  background:var(--panel);border:1px solid var(--line);
  border-radius:14px;padding:16px 18px;
}
.stat-label{font:600 11px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;text-transform:uppercase;letter-spacing:.08em;color:var(--muted)}
.stat-value{font-size:24px;font-weight:700;letter-spacing:-.03em;margin-top:6px;font-variant-numeric:tabular-nums}
.stat-note{font-size:12px;color:var(--muted);margin-top:2px}
.card{
  border:1px solid var(--line);border-radius:12px;padding:18px;
  background:var(--raised);margin-top:12px;
}
.card:first-child{margin-top:0}
.card p{font-size:13px;margin-bottom:8px}
button,.button{
  display:inline-flex;align-items:center;justify-content:center;gap:8px;
  border:1px solid transparent;border-radius:9px;
  background:var(--accent-bg);color:var(--accent-fg);
  padding:10px 16px;font:600 13.5px/1.2 inherit;cursor:pointer;text-decoration:none;
  transition:opacity .15s,background-color .15s,border-color .15s;
}
button:hover,.button:hover{opacity:.9;text-decoration:none}
.secondary{color:var(--text);background:var(--raised);border-color:var(--line-strong)}
.secondary:hover{opacity:1;border-color:var(--accent)}
.danger{color:var(--danger);background:var(--danger-bg);border-color:var(--danger-line)}
.danger:hover{opacity:.92}
form{margin:12px 0}
input{
  width:100%;background:var(--inset);color:var(--text);
  border:1px solid var(--line-strong);padding:10px 12px;border-radius:9px;
  font:inherit;margin:6px 0 12px;
}
input:focus{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px var(--info-bg)}
input[type=checkbox]{width:auto;margin:0;accent-color:var(--accent)}
label{display:block;font-size:13px;color:var(--muted);font-weight:500}
code,pre{
  font-family:ui-monospace,SFMono-Regular,Menlo,monospace;
  background:var(--inset);border:1px solid var(--line);border-radius:9px;
  color:var(--text);overflow-wrap:anywhere;
}
code{padding:2px 6px;font-size:12.5px}
pre{padding:16px;white-space:pre-wrap;overflow:auto;max-height:420px;font-size:12.5px;line-height:1.55}
.row{
  display:flex;align-items:center;justify-content:space-between;
  gap:12px;flex-wrap:wrap;padding:13px 0;border-bottom:1px solid var(--line);
}
.row:last-child{border-bottom:0}
.row>div{min-width:0}
.pill{
  display:inline-flex;align-items:center;gap:6px;
  font:600 11.5px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;
  color:var(--accent);background:var(--info-bg);border:1px solid var(--info-line);
  padding:4px 10px;border-radius:999px;text-decoration:none;
}
.pill-ok{color:var(--ok);background:var(--ok-bg);border-color:var(--ok-line)}
.pill-warn{color:var(--warn);background:var(--warn-bg);border-color:var(--warn-line)}
.pill-danger{color:var(--danger);background:var(--danger-bg);border-color:var(--danger-line)}
.pill-info{color:var(--info);background:var(--info-bg);border-color:var(--info-line)}
.pill-neutral{color:var(--muted);background:var(--raised);border-color:var(--line-strong)}
.pill-list{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}
.filter-bar{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.filter-bar a[aria-current]{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.banner{
  border-radius:12px;padding:14px 16px;margin:14px 0;font-size:13.5px;
  border:1px solid var(--info-line);background:var(--info-bg);color:var(--text);
}
.banner-warn{border-color:var(--warn-line);background:var(--warn-bg)}
.banner-danger{border-color:var(--danger-line);background:var(--danger-bg)}
.small{font-size:12px;color:var(--muted)}
details{margin-top:10px;border:1px solid var(--line);border-radius:10px;padding:10px 14px;background:var(--inset)}
summary{cursor:pointer;color:var(--accent);font-size:13px;font-weight:600;user-select:none}
progress{width:100%;height:7px;margin:8px 0;border-radius:999px;accent-color:var(--accent)}
.pager{display:flex;gap:12px;margin-top:14px}
footer{
  border-top:1px solid var(--line);margin-top:48px;padding:22px 0 36px;
  display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;
  font-size:12px;color:var(--muted);
}
footer .links{display:flex;gap:16px;flex-wrap:wrap}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
@media (max-width:640px){
  .panel{padding:18px}
  .hero{padding:26px 0 16px}
}
"""
LOGO = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">'
    '<rect width="96" height="96" rx="22" fill="#e11d48"/>'
    '<path d="M38 28 70 48 38 68Z" fill="white"/>'
    '<path d="M22 30v36" stroke="white" stroke-width="5.5" stroke-linecap="round"/>'
    "</svg>"
)


NAV = (("Workspace", "/portal"), ("Jobs", "/portal/jobs"), ("Media", "/portal/media"),
       ("Keys", "/portal/keys"), ("Setup", "/portal/docs"))


def pill(text, tone="neutral"):
    cls = f"pill pill-{tone}" if tone in ("ok", "warn", "danger", "info", "neutral") else "pill"
    return f'<span class="{cls}">{text}</span>'


def stat_card(label, value, note=""):
    note_html = f'<div class="stat-note">{escape(str(note))}</div>' if note else ""
    return (
        f'<div class="stat-card"><div class="stat-label">{escape(label)}</div>'
        f'<div class="stat-value">{escape(str(value))}</div>{note_html}</div>'
    )


def page(title, body, mode=""):
    links = "".join(
        f'<a href="{path}"' + (' aria-current="page"' if name == title else "") + f">{name}</a>"
        for name, path in NAV
    )
    badge = f'<span class="mode-tag">{escape(mode)}</span>' if mode else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)} · YouTube MCP</title>"
        '<link rel="icon" href="/portal/logo.svg"><link rel="stylesheet" href="/portal/style.css">'
        '</head><body><header class="topbar"><div class="topbar-inner">'
        '<a class="brand" href="/"><img class="logo" alt="" src="/portal/logo.svg">'
        f"<span>YouTube MCP</span>{badge}</a>"
        '<nav aria-label="Main">' + links + "</nav></div></header>"
        "<main>" + body + "</main>"
        '<footer><span>Local-first YouTube creator infrastructure</span>'
        '<div class="links"><a href="/portal/privacy">Privacy</a>'
        '<a href="/portal/terms">Terms</a><a href="/portal/docs">Documentation</a>'
        "</div></footer></body></html>"
    )


def hidden(name, value):
    return f'<input type="hidden" name="{escape(name)}" value="{escape(str(value), quote=True)}">'


def form(action, csrf, target, label, confirmation):
    return (f'<form method="post" action="{escape(action)}">{hidden("csrf", csrf)}'
            f'{hidden("target", target)}<label>Type {escape(confirmation)} to confirm'
            '<input name="confirm" required autocomplete="off"></label>'
            f'<button class="secondary" type="submit">{escape(label)}</button></form>')
