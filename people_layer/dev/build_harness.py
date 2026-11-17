"""Extract the real stylesheet and palettes from app.py (read-only) for the harness.
Writes dev/app_extract.css. Run: .venv/bin/python people_layer/dev/build_harness.py"""
import ast, pathlib
here = pathlib.Path(__file__).resolve().parent
src = (here.parent.parent / "app.py").read_text()
tree = ast.parse(src)
want = {"_STATUS_DARK", "_STATUS_LIGHT", "THEME_PALETTES", "_GLOBAL_CSS", "_BLUEPRINT_AREA", "TERM", "_BP_JS", "_TIP_PLACEMENT"}
ns = {}
for node in tree.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in want for t in node.targets):
        exec(compile(ast.Module([node], []), "app_extract", "exec"), ns)
out = []
for name, pal in ns["THEME_PALETTES"].items():
    body = "\n".join(f"  --ace-{k.replace('_', '-')}: {v};" for k, v in pal.items())
    term = "\n".join(f"  --term-{k.replace('_', '-')}: {v};" for k, v in ns["TERM"].items())
    out.append(f':root[data-theme="{name}"] {{\n{body}\n{term}\n  --ace-r: 2px;\n'
               "  --ace-mono: 'JetBrains Mono', 'Roboto Mono', ui-monospace, monospace;\n"
               "  --ace-display: 'Space Grotesk', 'Inter', sans-serif;\n}")
out.append(":root { --bp-w: 71.5%; --bp-z: 1; }")
out += [f".st-key-bp_plan > *:has(.st-key-clk_room_{z}) {{ grid-area: {a}; }}" for z, a in ns["_BLUEPRINT_AREA"].items()]
out.append(ns["_GLOBAL_CSS"])
(here / "app_extract.css").write_text("/* GENERATED from app.py by build_harness.py: do not edit */\n" + "\n".join(out))
(here / "app_bp.js").write_text("/* GENERATED from app.py (_BP_JS): do not edit */\n" + ns["_BP_JS"])
import json
(here / "app_tips.json").write_text(json.dumps(ns["_TIP_PLACEMENT"]))
print("ok", len("\n".join(out)))
