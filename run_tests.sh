#!/usr/bin/env bash
# =============================================================================
# run_tests.sh — Run all Omen Flow tests and generate an HTML report
# =============================================================================
# Usage:  bash run_tests.sh
# Output: test-reports/test-report-<timestamp>.html
# =============================================================================

set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPORT_DIR="$ROOT_DIR/test-reports"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
REPORT_FILE="$REPORT_DIR/test-report-${TIMESTAMP}.html"

PYTHON_CMD="python3"
if ! command -v python3 &>/dev/null; then
  PYTHON_CMD="python"
fi

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

echo -e "${CYAN}============================================${NC}"
echo -e "${CYAN}  Omen Flow — Test Runner${NC}"
echo -e "${CYAN}============================================${NC}"
echo ""

rm -rf "$REPORT_DIR"
mkdir -p "$REPORT_DIR"

# ── Helper: activate virtualenv if present ───────────────────────
activate_venv() {
  local dir="$1"
  for venv_dir in ".venv" "venv"; do
    local venv_path="$dir/$venv_dir"
    if [ -f "$venv_path/bin/activate" ]; then
      source "$venv_path/bin/activate"; return 0
    elif [ -f "$venv_path/Scripts/activate" ]; then
      source "$venv_path/Scripts/activate"; return 0
    fi
  done
  return 1
}

# ── Python components (pytest) ───────────────────────────────────
python_components=("auth-gateway" "workflow-builder-backend")

for comp in "${python_components[@]}"; do
  echo -e "${YELLOW}────────────────────────────────────────────${NC}"
  echo -e "${YELLOW}  Testing: ${comp}  (Python / pytest)${NC}"
  echo -e "${YELLOW}────────────────────────────────────────────${NC}"

  comp_dir="$ROOT_DIR/$comp"
  if [ ! -d "$comp_dir/tests" ]; then
    echo -e "  ${RED}[SKIP] No tests/ directory${NC}"; echo ""; continue
  fi

  cd "$comp_dir"
  activate_venv "$comp_dir" && echo -e "  ${GREEN}venv activated${NC}" || true

  pip install pytest-cov --quiet 2>/dev/null || true

  $PYTHON_CMD -m pytest \
    --junitxml="$REPORT_DIR/${comp}-junit.xml" \
    --cov=app \
    --cov-report="json:$REPORT_DIR/${comp}-coverage.json" \
    --tb=short \
    -v \
    2>&1 | tee "$REPORT_DIR/${comp}-output.txt" || true

  echo ""
done

# ── TypeScript components (vitest) ───────────────────────────────
ts_components=("workflow-builder-frontend" "chat-frontend")

for comp in "${ts_components[@]}"; do
  echo -e "${YELLOW}────────────────────────────────────────────${NC}"
  echo -e "${YELLOW}  Testing: ${comp}  (TypeScript / vitest)${NC}"
  echo -e "${YELLOW}────────────────────────────────────────────${NC}"

  comp_dir="$ROOT_DIR/$comp"
  if [ ! -d "$comp_dir" ]; then
    echo -e "  ${RED}[SKIP] Directory not found${NC}"; echo ""; continue
  fi

  cd "$comp_dir"

  echo "  npm install (ensures @vitest/coverage-v8 from package.json)..."
  npm install 2>&1 | tee -a "$REPORT_DIR/${comp}-npm.txt" || true

  if npx vitest run \
    --reporter=json \
    --outputFile="$REPORT_DIR/${comp}-vitest.json" \
    --coverage \
    --coverage.provider=v8 \
    --coverage.reporter=json-summary \
    --coverage.reportsDirectory="$REPORT_DIR/${comp}-coverage" \
    2>&1 | tee "$REPORT_DIR/${comp}-output.txt"
  then
    :
  else
    echo -e "  ${YELLOW}Coverage run failed; retrying tests without coverage...${NC}"
    npx vitest run \
      --reporter=json \
      --outputFile="$REPORT_DIR/${comp}-vitest.json" \
      2>&1 | tee "$REPORT_DIR/${comp}-output.txt" || true
  fi

  echo ""
done

# ── Generate HTML report ─────────────────────────────────────────
echo -e "${CYAN}Generating HTML report...${NC}"

export REPORT_DIR REPORT_FILE

$PYTHON_CMD - <<'PYEOF'
import json, os, sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from html import escape as esc

report_dir = Path(os.environ["REPORT_DIR"])
report_file = os.environ["REPORT_FILE"]

components = {}

# ── Parse pytest JUnit XML ───────────────────────────────────────
for xml_file in sorted(report_dir.glob("*-junit.xml")):
    comp = xml_file.stem.replace("-junit", "")
    try:
        tree = ET.parse(xml_file)
        root = tree.getroot()
        tests, total, passed, failed, errored, skipped = [], 0, 0, 0, 0, 0

        for suite in root.iter("testsuite"):
            for tc in suite.iter("testcase"):
                name = tc.get("name", "unknown")
                classname = tc.get("classname", "")
                t = float(tc.get("time", 0))
                status, msg = "passed", ""

                if tc.find("failure") is not None:
                    status, msg = "failed", (tc.find("failure").get("message") or "")
                    failed += 1
                elif tc.find("error") is not None:
                    status, msg = "failed", (tc.find("error").get("message") or "")
                    errored += 1
                elif tc.find("skipped") is not None:
                    status = "skipped"; skipped += 1
                else:
                    passed += 1
                total += 1
                tests.append(dict(name=name, module=classname, status=status, time=t, message=msg[:300]))

        cov_file = report_dir / f"{comp}-coverage.json"
        coverage = None
        if cov_file.exists():
            try:
                cov = json.loads(cov_file.read_text())
                coverage = round(float(cov["totals"]["percent_covered"]), 1)
            except Exception:
                pass

        components[comp] = dict(lang="Python", total=total, passed=passed,
                                failed=failed + errored, skipped=skipped,
                                coverage=coverage, tests=tests)
    except Exception as e:
        print(f"  Warning: {xml_file}: {e}", file=sys.stderr)

# ── Parse vitest JSON ────────────────────────────────────────────
for jf in sorted(report_dir.glob("*-vitest.json")):
    comp = jf.stem.replace("-vitest", "")
    try:
        data = json.loads(jf.read_text())
        tests, total, passed, failed, skipped = [], 0, 0, 0, 0

        for suite in data.get("testResults", []):
            sp = suite.get("name", "").replace("\\", "/")
            if comp in sp:
                sp = sp[sp.find(comp):]

            for tc in suite.get("assertionResults", []):
                name = tc.get("fullName", tc.get("title", "unknown"))
                st = tc.get("status", "passed")
                if st == "passed": passed += 1
                elif st == "failed": failed += 1
                else: st = "skipped"; skipped += 1
                total += 1
                msg = (tc.get("failureMessages") or [""])[0][:300]
                dur = (tc.get("duration") or 0) / 1000
                tests.append(dict(name=name, module=sp, status=st, time=dur, message=msg))

        coverage = None
        cov_summary = report_dir / f"{comp}-coverage" / "coverage-summary.json"
        if cov_summary.exists():
            try:
                cd = json.loads(cov_summary.read_text())
                coverage = round(float(cd["total"]["statements"]["pct"]), 1)
            except Exception:
                pass

        components[comp] = dict(lang="TypeScript", total=total, passed=passed,
                                failed=failed, skipped=skipped,
                                coverage=coverage, tests=tests)
    except Exception as e:
        print(f"  Warning: {jf}: {e}", file=sys.stderr)

# ── Global stats ─────────────────────────────────────────────────
g_total  = sum(c["total"]   for c in components.values())
g_passed = sum(c["passed"]  for c in components.values())
g_failed = sum(c["failed"]  for c in components.values())
g_skip   = sum(c["skipped"] for c in components.values())
pass_pct = (g_passed / g_total * 100) if g_total else 0
fail_pct = (g_failed / g_total * 100) if g_total else 0
covs = [c["coverage"] for c in components.values() if c["coverage"] is not None]
avg_cov  = round(sum(covs) / len(covs), 1) if covs else None
now_str  = datetime.now().strftime("%B %d, %Y at %H:%M:%S")

# ── Static CSS ───────────────────────────────────────────────────
CSS = """
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#0f172a;color:#e2e8f0;line-height:1.6}
.wrap{max-width:1200px;margin:0 auto;padding:2rem}
header{text-align:center;margin-bottom:2rem;padding:2rem;background:linear-gradient(135deg,#1e293b,#334155);border-radius:12px;border:1px solid #475569}
header h1{font-size:1.8rem;color:#f8fafc;margin-bottom:.3rem}
header p{color:#94a3b8;font-size:.9rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:1rem;margin-bottom:2rem}
.card{background:#1e293b;border:1px solid #334155;border-radius:10px;padding:1.4rem;text-align:center}
.card .lbl{font-size:.75rem;color:#94a3b8;text-transform:uppercase;letter-spacing:.06em;margin-bottom:.4rem}
.card .val{font-size:2rem;font-weight:700}
.val.ok{color:#4ade80}.val.ko{color:#f87171}.val.nu{color:#60a5fa}.val.cv{color:#a78bfa}
.bar{background:#334155;border-radius:999px;height:8px;margin-top:.65rem;overflow:hidden}
.bar .fill{height:100%;border-radius:999px}
.fill-g{background:linear-gradient(90deg,#22c55e,#4ade80)}
.fill-r{background:linear-gradient(90deg,#ef4444,#f87171)}
.fill-p{background:linear-gradient(90deg,#7c3aed,#a78bfa)}
.comp{background:#1e293b;border:1px solid #334155;border-radius:10px;margin-bottom:1.25rem;overflow:hidden}
.comp-hd{display:flex;justify-content:space-between;align-items:center;padding:1rem 1.5rem;cursor:pointer;user-select:none}
.comp-hd:hover{background:#334155}
.comp-hd h2{font-size:1.05rem;color:#f8fafc;display:flex;align-items:center;gap:.5rem}
.badge{display:inline-block;padding:.12rem .55rem;border-radius:999px;font-size:.68rem;font-weight:600;text-transform:uppercase}
.badge-py{background:#1e3a5f;color:#60a5fa}
.badge-ts{background:#1a3340;color:#22d3ee}
.comp-st{display:flex;gap:1rem;font-size:.82rem;flex-wrap:wrap}
.comp-st span{display:flex;align-items:center;gap:.3rem}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block}
.dot-g{background:#4ade80}.dot-r{background:#f87171}.dot-y{background:#fbbf24}
.cov-badge{font-size:.82rem;font-weight:600;padding:.15rem .5rem;border-radius:6px;background:#1e1b4b;color:#a78bfa}
.tests{padding:0 1.5rem 1rem;display:none}
.tests.open{display:block}
table{width:100%;border-collapse:collapse;font-size:.82rem}
th{text-align:left;padding:.55rem .7rem;border-bottom:2px solid #334155;color:#94a3b8;font-weight:600;font-size:.72rem;text-transform:uppercase;letter-spacing:.05em}
td{padding:.45rem .7rem;border-bottom:1px solid #252f3f}
tr:hover td{background:#334155}
.st{font-weight:600;font-size:.78rem}
.st-p{color:#4ade80}.st-f{color:#f87171}.st-s{color:#fbbf24}
.chv{transition:transform .2s;font-size:1.1rem;color:#64748b}
.chv.open{transform:rotate(90deg)}
.mod{color:#64748b;font-size:.78rem;max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.msg{color:#94a3b8;font-size:.72rem;max-width:400px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
footer{text-align:center;color:#475569;font-size:.8rem;margin-top:2rem;padding-top:1rem;border-top:1px solid #1e293b}
@media(max-width:700px){.comp-hd{flex-direction:column;align-items:flex-start;gap:.5rem}.cards{grid-template-columns:1fr 1fr}}
"""

# ── Static JS ────────────────────────────────────────────────────
JS = """
function toggle(el){
  var list=el.nextElementSibling,chv=el.querySelector('.chv');
  list.classList.toggle('open');chv.classList.toggle('open');
}
"""

# ── Build HTML ───────────────────────────────────────────────────
cov_display = f"{avg_cov}%" if avg_cov is not None else "N/A"
cov_bar = ""
if avg_cov is not None:
    cov_bar = f'<div class="bar"><div class="fill fill-p" style="width:{avg_cov}%"></div></div>'
pass_cls = "ok" if pass_pct >= 70 else "ko"

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Test Report — Omen Flow</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Omen Flow — Test Report</h1>
    <p>Generated on {now_str}</p>
  </header>

  <div class="cards">
    <div class="card"><div class="lbl">Total Tests</div><div class="val nu">{g_total}</div></div>
    <div class="card"><div class="lbl">Passed</div><div class="val ok">{g_passed}</div>
      <div class="bar"><div class="fill fill-g" style="width:{pass_pct:.1f}%"></div></div></div>
    <div class="card"><div class="lbl">Failed</div><div class="val ko">{g_failed}</div>
      <div class="bar"><div class="fill fill-r" style="width:{fail_pct:.1f}%"></div></div></div>
    <div class="card"><div class="lbl">Skipped</div><div class="val nu">{g_skip}</div></div>
    <div class="card"><div class="lbl">Pass Rate</div><div class="val {pass_cls}">{pass_pct:.1f}%</div></div>
    <div class="card"><div class="lbl">Avg Coverage</div><div class="val cv">{cov_display}</div>{cov_bar}</div>
  </div>
"""

# Per-component sections
for comp_name in sorted(components):
    d = components[comp_name]
    cpr = (d["passed"] / d["total"] * 100) if d["total"] else 0
    cov_s = f'{d["coverage"]}%' if d["coverage"] is not None else "N/A"
    badge_cls = "badge-py" if d["lang"] == "Python" else "badge-ts"

    html += f"""
  <div class="comp">
    <div class="comp-hd" onclick="toggle(this)">
      <h2><span class="chv">&#9654;</span> {esc(comp_name)} <span class="badge {badge_cls}">{d['lang']}</span></h2>
      <div class="comp-st">
        <span><span class="dot dot-g"></span>{d['passed']} passed</span>
        <span><span class="dot dot-r"></span>{d['failed']} failed</span>
        <span><span class="dot dot-y"></span>{d['skipped']} skipped</span>
        <span class="cov-badge">Coverage: {cov_s}</span>
      </div>
    </div>
    <div class="tests">
      <table><thead><tr><th>Status</th><th>Test Name</th><th>Module / File</th><th>Time</th></tr></thead><tbody>
"""
    sorted_tests = sorted(d["tests"],
                          key=lambda t: (0 if t["status"] == "failed" else 1 if t["status"] == "skipped" else 2))
    for t in sorted_tests:
        st_cls = {"passed": "st-p", "failed": "st-f", "skipped": "st-s"}.get(t["status"], "st-p")
        st_lbl = t["status"].upper()
        mod = esc(t["module"])
        tname = esc(t["name"])
        title_attr = f' title="{esc(t["message"])}"' if t["message"] else ""

        html += (f'        <tr{title_attr}>'
                 f'<td><span class="st {st_cls}">{st_lbl}</span></td>'
                 f'<td>{tname}</td>'
                 f'<td class="mod">{mod}</td>'
                 f'<td>{t["time"]:.3f}s</td></tr>\n')

    html += """      </tbody></table>
    </div>
  </div>
"""

html += f"""
  <footer>{len(components)} components &middot; {g_total} tests &middot; {now_str}</footer>
</div>
<script>{JS}</script>
</body>
</html>
"""

Path(report_file).write_text(html, encoding="utf-8")

print(f"\n  Report: {report_file}")
print(f"  Total: {g_total}  |  Passed: {g_passed}  |  Failed: {g_failed}  |  Skipped: {g_skip}")
if avg_cov is not None:
    print(f"  Average coverage: {avg_cov}%")
PYEOF

echo ""
echo -e "${GREEN}============================================${NC}"
echo -e "${GREEN}  Done! Report saved to:${NC}"
echo -e "${GREEN}  ${REPORT_FILE}${NC}"
echo -e "${GREEN}============================================${NC}"

# Try to open the report in the default browser
if command -v xdg-open &>/dev/null; then
  xdg-open "$REPORT_FILE" 2>/dev/null &
elif command -v open &>/dev/null; then
  open "$REPORT_FILE" 2>/dev/null &
elif command -v start &>/dev/null; then
  start "" "$REPORT_FILE" 2>/dev/null &
fi
