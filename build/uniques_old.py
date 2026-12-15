"""One-off: record pre-1.0 unique items from a saved poe2db Unique_item page (launch day).

usage: python build/uniques_old.py <saved Unique_item.html>
writes data/uniques_old.json: name -> {base, cls, req, implicits, explicits}
"""
import html, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'uniques_old.json')

def text(h):
    h = re.sub(r'<span class="secondary[^"]*">.*?</span>', '', h, flags=re.S)
    h = re.sub(r'<br\s*/?>', '\n', h)
    h = html.unescape(re.sub(r'<[^>]+>', '', h)).replace('—', '-')
    return '\n'.join(l for l in (re.sub(r'[ \t\xa0]+', ' ', x).strip() for x in h.split('\n')) if l)

page = open(sys.argv[1], encoding='utf-8', errors='replace').read()
out = {}
for block in page.split('<div class="col">')[1:]:
    m = re.search(r'<span class="uniqueName">([^<]+)</span>\s*<span class="uniqueTypeLine">([^<]*)</span></a></div><div>([^<]+)</div>', block)
    if not m:
        continue
    name = html.unescape(m.group(1)).strip()
    rest = block[m.end():]
    req = re.search(r'<div class="requirements">(.*?)</div>', rest, re.S)
    item = {'base': html.unescape(m.group(2)).strip(), 'cls': m.group(3).strip(),
            'req': re.sub(r'^Requires:\s*', '', text(req.group(1))).replace(' ,', ',') if req else '',
            'implicits': [t for t in (text(x) for x in re.findall(r'<div class="implicitMod">(.*?)</div>', rest, re.S)) if t],
            'explicits': [t for t in (text(x) for x in re.findall(r'<div class="explicitMod">(.*?)</div>', rest, re.S)) if t]}
    out.setdefault(name, item)
json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=0, sort_keys=True)
print('pre-1.0 uniques recorded:', len(out))
