"""Pull the base item types of weapon classes new in 1.0 into data/bases.json.

Run by hand when needed (not part of the 3-hourly build):
    python build/bases.py One_Hand_Swords Two_Hand_Swords Daggers Traps

For every base on poe2db's class page it fetches the official tooltip:
level / attribute requirements, damage, crit chance, attacks per second,
range and implicit modifiers (e.g. the skill a Trap grants).
"""
import base64, html, io, json, os, re, sys, time, urllib.request
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'bases.json')
UA = 'Mozilla/5.0 (compatible; poe2-patchnotes-fan-page/1.0)'

def get(url):
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                d = r.read()
            time.sleep(0.6)
            return d
        except Exception as e:
            if attempt == 4:
                raise
            print('   retry', url, e)
            time.sleep(5 * (attempt + 1))

def text(h):
    h = re.sub(r'<span class="secondary[^"]*">.*?</span>', '', h, flags=re.S)
    h = re.sub(r'<br\s*/?>', '\n', h)
    h = html.unescape(re.sub(r'<[^>]+>', '', h)).replace('—', '-')
    return '\n'.join(l for l in (re.sub(r'[ \t\xa0]+', ' ', x).strip() for x in h.split('\n')) if l)

def img_uri(src, size=56):
    im = Image.open(io.BytesIO(get(src))).convert('RGBA')
    bb = im.getbbox()
    if bb: im = im.crop(bb)
    im.thumbnail((size, size), Image.LANCZOS)
    b = io.BytesIO(); im.save(b, 'WEBP', quality=80, method=6)
    return 'data:image/webp;base64,' + base64.b64encode(b.getvalue()).decode()

data = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
for slug in sys.argv[1:]:
    page = get('https://poe2db.tw/us/' + slug).decode('utf-8', 'replace')
    tab = re.search(r'id="(\w+Item)" class="tab-pane', page)
    seg = page[tab.start():]
    nxt = seg.find('class="tab-pane', 60)
    seg = seg[:nxt] if nxt > 0 else seg
    bases = []
    for m in re.finditer(r'<div class="flex-shrink-0"><a class="whiteitem [^"]*"(?: data-hover="([^"]+)")? href="([^"]+)"><img[^>]*src="([^"]+)"', seg):
        hover, href, src = m.group(1), m.group(2), m.group(3)
        tip = get(html.unescape(hover) if hover and hover.startswith('http') else
                  'https://poe2db.tw/us/hover' + html.unescape(hover) if hover else
                  'https://poe2db.tw/us/' + href).decode('utf-8', 'replace')
        name = re.search(r'<div class="itemName[^"]*">\s*<span class="lc">(.*?)</span>', tip, re.S)
        req = re.search(r'<div class="requirements">(.*?)</div>', tip, re.S)
        props = [text(p) for p in re.findall(r'<div class="property">(.*?)</div>', tip, re.S)]
        imps = [t for t in (text(x) for x in re.findall(r'<div class="implicitMod">(.*?)</div>', tip, re.S)) if t]
        reqt = re.sub(r'^Requires:\s*', '', text(req.group(1))).replace(' ,', ',') if req else ''
        lvl = re.search(r'Level (\d+)', reqt)
        if not any(re.search(r'Damage:', p) for p in props):
            print('   skipped (no damage, skill-made):', href)
            continue
        # items poe2db tags "not_for_sale" (demigod items, skill-summoned blades) are not normal drops
        item_page = html.unescape(re.sub(r'<[^>]+>', ' ', get('https://poe2db.tw/us/' + href).decode('utf-8', 'replace')))
        if any('not_for_sale' in t for t in re.findall(r'Tags\s+([a-z0-9_, ]+)', item_page)):
            print('   skipped (not_for_sale):', href)
            continue
        # The game's item path tells special bases apart: ".../FourTwoHandSwordUnique1" exists only for a unique,
        # ".../FourTwoHandSwordVerisium2" is a Runeforged / Runemastered result. Neither drops as a normal base.
        paths = re.findall(r'Type\s+(Metadata/Items/\S+)', item_page)
        if paths and all(re.search(r'Unique\d*$|Verisium', p) for p in paths):
            print('   skipped (unique-only or runeforged base):', href, paths)
            continue
        # starter bases have no requirement line at all: they're level 1
        bases.append({'name': text(name.group(1)) if name else href.replace('_', ' '), 'level': int(lvl.group(1)) if lvl else 1,
                      'req': reqt, 'props': [p for p in props if ':' in p], 'implicits': imps, 'icon': img_uri(src)})
        print('  ', slug, bases[-1]['level'], bases[-1]['name'])
    bases.sort(key=lambda b: (b['level'], b['name']))
    data[slug.replace('_', ' ')] = bases
    print(slug, len(bases), 'bases')
json.dump(data, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
print('wrote', OUT)
