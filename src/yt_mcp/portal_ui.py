"""Dependency-free, responsive owner portal; all dynamic text is escaped by callers."""
from html import escape

CSS = """
:root{color-scheme:dark;--bg:#0b0d12;--panel:#141720;--line:#292e3a;--muted:#a0a6b4;--text:#f4f5f8;--red:#ff555f}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 50% 0,#202635 0,var(--bg) 55%);color:var(--text);font:15px/1.6 system-ui,sans-serif;min-height:100vh}
a{color:#c8d2ff;text-decoration:none}a:hover{text-decoration:underline}main,header,footer{width:min(920px,calc(100% - 32px));margin:auto}
header{display:flex;justify-content:space-between;align-items:center;padding:24px 0;gap:16px}header a{color:var(--text)}.brand{display:flex;align-items:center;gap:12px;font-weight:650}.logo{width:38px;height:38px}
nav{display:flex;flex-wrap:wrap;gap:16px;font-size:13px}.hero{padding:54px 0 26px}.eyebrow{font-size:11px;text-transform:uppercase;letter-spacing:.16em;color:#aeb8e7;font-weight:700}
h1{font-size:clamp(30px,5vw,48px);line-height:1.14;letter-spacing:-.045em;margin:12px 0 16px}h2{font-size:20px;letter-spacing:-.025em;margin:0 0 12px}
p{color:var(--muted);margin:8px 0 18px}.panel{background:var(--panel);border:1px solid var(--line);border-radius:20px;padding:28px;margin:18px 0;box-shadow:0 18px 55px #0003}.narrow{max-width:540px;margin:48px auto}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}.card{border:1px solid var(--line);border-radius:14px;padding:18px;background:#11141b}.card p{font-size:13px;margin-bottom:0}
button,.button{display:inline-flex;align-items:center;justify-content:center;border:1px solid transparent;border-radius:10px;background:#eff1f7;color:#11131a;padding:12px 18px;font:600 14px system-ui;cursor:pointer;text-decoration:none}
button:hover,.button:hover{background:#dbe0eb;text-decoration:none}.secondary{color:var(--text);background:#252936;border-color:#3b4150}.danger{color:#ffb1b5;background:#361d24;border-color:#713440}
form{margin:12px 0}input{width:100%;background:#0d1016;color:var(--text);border:1px solid var(--line);padding:12px;border-radius:9px;font:inherit;margin:6px 0 12px}input[type=checkbox]{width:auto;accent-color:#b5c6ff}label{font-size:13px;color:var(--muted)}code,pre{background:#0d1016;border:1px solid var(--line);border-radius:10px;color:#dbe0ed;overflow-wrap:anywhere}code{padding:3px 6px}pre{padding:16px;white-space:pre-wrap;overflow:auto;max-height:420px}
.row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:14px 0;border-bottom:1px solid var(--line)}.row:last-child{border-bottom:0}.pill{font-size:12px;color:#b5c6ff;border:1px solid #3c476b;padding:4px 9px;border-radius:30px}.small{font-size:12px;color:var(--muted)}footer{border-top:1px solid var(--line);margin-top:44px;padding:24px 0;display:flex;gap:20px;flex-wrap:wrap;font-size:12px;color:var(--muted)}[aria-current]{color:var(--text);font-weight:650;border-color:#b5c6ff}h3{font-size:15px;margin:0}summary{cursor:pointer;color:#c8d2ff;font-size:13px}.row>div{min-width:0}progress{width:100%;accent-color:#b5c6ff}
:focus-visible{outline:2px solid #b5c6ff;outline-offset:3px}
"""
LOGO = '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96"><rect width="96" height="96" rx="25" fill="#f04450"/><path d="M37 27 70 48 37 69Z" fill="white"/><path d="M18 28v40" stroke="white" stroke-width="5" stroke-linecap="round"/></svg>'


NAV = (("Workspace", "/portal"), ("Jobs", "/portal/jobs"), ("Media", "/portal/media"),
       ("Keys", "/portal/keys"), ("Setup", "/portal/docs"))


def page(title, body):
    links = "".join(f'<a href="{path}"' + (' aria-current="page"' if name == title else "") + f'>{name}</a>'
                    for name, path in NAV)
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)} · YouTube MCP</title>'
            '<link rel="icon" href="/portal/logo.svg"><link rel="stylesheet" href="/portal/style.css">'
            '</head><body><header><a class="brand" href="/"><img class="logo" alt="" '
            'src="/portal/logo.svg">YouTube MCP</a><nav aria-label="Main">' + links + '</nav></header><main>'
            + body + '</main><footer>Local-first creator infrastructure'
            '<a href="/portal/privacy">Privacy</a><a href="/portal/terms">Terms</a>'
            '<a href="/portal/docs">Documentation</a></footer></body></html>')


def hidden(name, value):
    return f'<input type="hidden" name="{escape(name)}" value="{escape(str(value), quote=True)}">'


def form(action, csrf, target, label, confirmation):
    return (f'<form method="post" action="{escape(action)}">{hidden("csrf", csrf)}'
            f'{hidden("target", target)}<label>Type {escape(confirmation)} to confirm'
            '<input name="confirm" required autocomplete="off"></label>'
            f'<button class="secondary" type="submit">{escape(label)}</button></form>')
