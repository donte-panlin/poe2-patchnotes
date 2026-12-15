"""Pull the official 1.0 ascendancy trees from poe2db into data/ascendancies.json.

Run by hand when an ascendancy changes (not part of the 3-hourly build):
    python build/ascendancies.py Knight Master_at_Arms Assassin Infiltrator

For each ascendancy page it reads:
  - the tree SVG poe2db draws (background art, connection paths, node positions,
    node frame type, node icon);
  - the passive list (stats, "Requires" prerequisites, choose-one options);
  - each notable's official tooltip (flavour text);
  - each granted skill's official tooltip (type, tags, level, description, stats,
    quality);
and embeds every image as a small WebP data URI.
"""
import base64, html, io, json, os, re, sys, time, urllib.parse, urllib.request
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'ascendancies.json')
UA = 'Mozilla/5.0 (compatible; poe2-patchnotes-fan-page/1.0)'
BASE = 'https://poe2db.tw/us/'
# keyword notes worth explaining under a passive (looked up from poe2db's keyword tooltips)
KEYWORDS = {"Killstreak", "Reaper's Touch", "Necrotic Poison", "Darkness", "Shadowcloak", "Stolen Sight",
            "Neurotoxin", "Spectral Impale", "Valour", "Honourbound", "Glory", "Redblade-Forged",
            "Weapon Set Skill Points", "Deathtouched"}

_cache = {}
def get(url):
    if url not in _cache:
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=40) as r:
            _cache[url] = r.read()
        time.sleep(0.4)  # be polite to poe2db
    return _cache[url]

def hover(key):
    key = html.unescape(key)
    url = key if key.startswith('http') else BASE + 'hover' + key
    return get(url).decode('utf-8', 'replace')

_imgs = {}
def img_uri(src, size, quality=82):
    k = (src, size)
    if k not in _imgs:
        im = Image.open(io.BytesIO(get(src))).convert('RGBA')
        im.thumbnail((size, size), Image.LANCZOS)
        b = io.BytesIO(); im.save(b, 'WEBP', quality=quality, method=6)
        _imgs[k] = 'data:image/webp;base64,' + base64.b64encode(b.getvalue()).decode()
    return _imgs[k]

def text(h):
    """HTML fragment -> clean text; drops poe2db's internal 'secondary' stat lines."""
    h = re.sub(r'<span class="secondary[^"]*">.*?</span>', '', h, flags=re.S)
    h = re.sub(r'<br\s*/?>', '\n', h)
    h = re.sub(r'<[^>]+>', '', h)
    h = html.unescape(h).replace('â€”', '-')
    lines = [re.sub(r'[ \t\xa0]+', ' ', l).strip() for l in h.split('\n')]
    return '\n'.join(l for l in lines if l)

def divs(h, cls):
    """Contents of every <div class="cls"> (handles one level of nested divs)."""
    out = []
    for m in re.finditer(r'<div class="%s">' % cls, h):
        i, depth, j = m.end(), 1, m.end()
        while depth and j < len(h):
            a, b = h.find('<div', j), h.find('</div>', j)
            if b < 0: break
            if 0 <= a < b: depth += 1; j = a + 4
            else: depth -= 1; j = b + 6
        out.append(h[i:j - 6])
    return out

def parse_skill(key):
    h = hover(key)
    name = text(re.search(r'<div class="itemName">\s*<span class="lc">(.*?)</span>', h, re.S).group(1))
    typ = re.search(r'<div class="itemName typeLine">\s*<span class="lc">(.*?)</span>\s*</div>', h, re.S)
    icon = re.search(r'<img[^>]*class="gemSkill" src="([^"]+)"', h)
    first = h.split('<div class="hybridHeader gemTabs">')[0]
    props = [text(p) for p in divs(first, 'property')] + [text(p) for p in divs(first, 'requirements')]
    tags = props[0] if props and ':' not in props[0] else ''
    meta = [p for p in props if p != tags]
    desc = ' '.join(text(d) for d in divs(first, 'secDescrText'))
    sections = []
    for part in h.split('<div class="hybridHeader gemTabs">')[1:]:
        title = re.search(r'<span class="ItemType[^"]*">(.*?)</span>', part, re.S)
        stats = [t for t in (text(d) for d in divs(part, 'explicitMod')) if t]
        quality = [t for t in (text(d) for d in divs(part, 'qualityMod')) if t]
        if stats or quality:
            sections.append({'title': text(title.group(1)) if title else '', 'stats': stats, 'quality': quality})
    return {'name': name, 'type': text(typ.group(1)) if typ else '', 'tags': tags, 'meta': meta, 'desc': desc,
            'sections': sections, 'icon': img_uri(icon.group(1), 64) if icon else None}

def old_passives(page):
    """name -> text lines of every passive in a saved (pre-1.0) ascendancy page."""
    out = {}
    for m in re.finditer(r'<div class="flex-grow-1 ms-2"><div><a class="PassiveSkills" data-hover="[^"]+" href="[^"]+">([^<]+)</a></div>'
                         r'(.*?)(?:<div class="text-secondary">|</div></div></div></div>)', page, re.S):
        name, body = html.unescape(m.group(1)).strip(), m.group(2) + '</div>'  # the end marker ate the last line's </div>
        lines = []
        for d in divs(body, 'implicitMod'):
            r = re.search(r'Requires\s*<a[^>]*>([^<]+)</a>', d)
            if r:
                lines.append('Requires ' + html.unescape(r.group(1)))
                continue
            t = text(d)
            if t: lines.extend(t.split('\n'))
        ul = re.search(r'<ul>(.*?)</ul>', body, re.S)
        if ul:
            for k, li in enumerate(re.findall(r'<li>(.*?)</li>', ul.group(1), re.S), 1):
                lines.append('Option %d: %s' % (k, text(li).replace('\n', ' / ')))
        out.setdefault(name, lines)
    return out

def parse_page(slug):
    page = get(BASE + slug).decode('utf-8', 'replace')
    s0 = page.find("class='ascendancySVG'")
    svg = page[page.rfind('<svg', 0, s0): page.find('</svg>', s0)]
    vb = [float(x) for x in re.search(r"viewBox='([^']+)'", svg).group(1).split()]
    frames = {m.group(1): {'w': float(m.group(2)), 'h': float(m.group(3)), 'src': m.group(4)}
              for m in re.finditer(r'<image id="(\w+)" width="([\d.]+)" height="([\d.]+)" xlink:href="([^"]+)"', svg)}
    bg = re.search(r'<image x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)" xlink:href="([^"]+BaseClassIllustrations[^"]+)"', svg)
    # connections: arcs (<path>) and straight <line>s; each is drawn as a wide stroke
    # plus a thin 'black' line on top, exactly like poe2db / the game
    conns = []
    conn_block = svg[svg.find('class="connections"'): svg.find('class="nodes"')]
    for m in re.finditer(r"<(path|line)( class='black')? ([^>]*?)/>", conn_block):
        attrs = dict(re.findall(r"(\w+)='([^']*)'", m.group(3)))
        cid = attrs.pop('id', '')
        conns.append({'tag': m.group(1), 'black': bool(m.group(2)), 'attrs': attrs, 'ends': cid[1:].split('-')})
    nodes, last_img = [], None
    nodes_block = svg[svg.find('class="nodes"'):]
    for m in re.finditer(r'<image class="circle-image" x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)" xlink:href="([^"]+)"'
                         r'|<a xlink:href="([^"]*)">\s*<use x="([-\d.]+)" y="([-\d.]+)" id="n(\d+)" data-hover="([^"]+)" xlink:href="#(\w+)"', nodes_block):
        if m.group(1) is not None:  # the node icon always comes right before its frame
            last_img = {'x': float(m.group(1)), 'y': float(m.group(2)), 'w': float(m.group(3)), 'src': m.group(5)}
            continue
        f = frames[m.group(11)]
        fx, fy = float(m.group(7)), float(m.group(8))
        icon = last_img
        cx = icon['x'] + icon['w'] / 2 if icon else fx + f['w'] / 2
        cy = icon['y'] + icon['w'] / 2 if icon else fy + f['h'] / 2
        nodes.append({'id': m.group(9), 'slug': urllib.parse.unquote(m.group(6)).rstrip('#'), 'hover': m.group(10),
                      'frame': m.group(11), 'fx': fx, 'fy': fy, 'cx': round(cx, 1), 'cy': round(cy, 1),
                      'r': round(f['w'] / 2, 1), 'icon_src': icon['src'] if icon else None,
                      'ix': icon['x'] if icon else 0, 'iy': icon['y'] if icon else 0, 'iw': icon['w'] if icon else 0})
        last_img = None

    # passive list: name, stats, requires, options, granted skills (keyed by tooltip key and by page slug)
    entries, by_slug = {}, {}
    for m in re.finditer(r'<div class="flex-grow-1 ms-2"><div><a class="PassiveSkills" data-hover="([^"]+)" href="([^"]+)">([^<]+)</a></div>(.*?)<div class="text-secondary">', page, re.S):
        key, body = m.group(1), m.group(4)
        mods, requires, options, skills = [], [], [], []
        for d in divs(body, 'implicitMod'):
            r = re.search(r'Requires\s*<a[^>]*>([^<]+)</a>', d)
            if r:
                requires.append(html.unescape(r.group(1)))
                continue
            for g in re.finditer(r'<a class="gemitem" data-hover="([^"]+)" href="([^"]+)"[^>]*>([^<]+)</a>', d):
                skills.append(g.group(1))
            t = text(d)
            if t: mods.extend(t.split('\n'))
        ul = re.search(r'<ul>(.*?)</ul>', body, re.S)
        if ul:
            for li in re.findall(r'<li>(.*?)</li>', ul.group(1), re.S):
                ic = re.search(r'<img[^>]*src="([^"]+)"', li)
                g = re.search(r'<a class="gemitem" data-hover="([^"]+)"', li)
                if g: skills.append(g.group(1))
                options.append({'text': text(li), 'icon': img_uri(ic.group(1), 40) if ic else None})
        kws = sorted({html.unescape(k) for k in re.findall(r'<span class="KeywordPopups" data-hover="[^"]+"[^>]*>([^<]+)</span>', body)} & KEYWORDS)
        kw_keys = {html.unescape(n): k for k, n in re.findall(r'<span class="KeywordPopups" data-hover="([^"]+)"[^>]*>([^<]+)</span>', body)}
        entries[key] = {'name': html.unescape(m.group(3)).strip(), 'mods': mods, 'requires': requires,
                        'options': options, 'skill_keys': skills, 'kw': [(k, kw_keys[k]) for k in kws]}
        by_slug[urllib.parse.unquote(m.group(2))] = entries[key]  # the node's tooltip key can differ from the list's

    asc_name = slug.replace('_', ' ')
    out_nodes, skills_cache = [], {}
    for n in nodes:
        e = entries.get(n['hover']) or by_slug.get(n['slug']) or {}
        if not e:
            print('  WARNING: no passive text for node', n['slug'])
        name = e.get('name') or n['slug'].replace('_', ' ')
        notable = n['frame'].startswith(('notable', 'keystone'))
        start = name == asc_name
        flavour = ''
        if notable and not start:
            fh = hover(n['hover'])
            fm = re.search(r'<div class="FlavourText">(.*?)</div>', fh, re.S)
            flavour = text(fm.group(1)).replace('\n', ' ') if fm else ''
        sk = []
        for k in e.get('skill_keys', []):
            if k not in skills_cache:
                skills_cache[k] = parse_skill(k)
            if skills_cache[k] not in sk:
                sk.append(skills_cache[k])
        kw = []
        for kname, kkey in e.get('kw', []):
            kt = text(re.sub(r'<div class="itemHeader.*?</div>\s*</div>', '', hover(kkey), count=1, flags=re.S))
            kw.append({'name': kname, 'text': kt})
        out_nodes.append({'id': n['id'], 'name': name, 'type': 'start' if start else ('notable' if notable else 'small'),
                          'frame': n['frame'], 'fx': n['fx'], 'fy': n['fy'], 'cx': n['cx'], 'cy': n['cy'], 'r': n['r'],
                          'ix': n['ix'], 'iy': n['iy'], 'iw': n['iw'],
                          'icon': img_uri(n['icon_src'], 64 if notable else 44) if n['icon_src'] else None,
                          'stats': e.get('mods', []), 'requires': e.get('requires', []), 'options': e.get('options', []),
                          'skills': sk, 'keywords': kw, 'flavour': flavour})
    # the start point: the one connection end that is not a drawn node
    ids = {n['id'] for n in nodes}
    pos = {n['id']: (n['cx'], n['cy']) for n in nodes}
    start = None
    for c in conns:
        missing = [e for e in c['ends'] if e not in ids]
        known = [e for e in c['ends'] if e in ids]
        if len(missing) == 1 and known:
            a = c['attrs']
            if c['tag'] == 'line':
                pts = [(float(a['x1']), float(a['y1'])), (float(a['x2']), float(a['y2']))]
            else:
                nums = [float(x) for x in re.findall(r'-?[\d.]+', a['d'])]
                pts = [(nums[0], nums[1]), (nums[-2], nums[-1])]
            kx, ky = pos[known[0]]
            start = max(pts, key=lambda p: (p[0] - kx) ** 2 + (p[1] - ky) ** 2)
            break
    # frames used by this tree
    frame_uris = {k: {'w': f['w'], 'h': f['h'], 'uri': img_uri(f['src'], 160)} for k, f in frames.items()
                  if any(n['frame'] == k for n in nodes)}
    por = re.search(r'class="itemboximage">\s*<img[^>]*src="([^"]+)"', page)
    return {'name': asc_name, 'portrait': img_uri(por.group(1), 112) if por else None,
            'viewBox': vb, 'bg': {'x': float(bg.group(1)), 'y': float(bg.group(2)),
            'w': float(bg.group(3)), 'h': float(bg.group(4)), 'uri': img_uri(bg.group(5), 640, 68)},
            'conns': conns, 'frames': frame_uris, 'nodes': out_nodes, 'start': start}

if __name__ == '__main__':
    data = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
    args = sys.argv[1:]
    if args and args[0] == '--old':
        # one-off: record pre-1.0 passive text from saved launch-day pages:
        #   python build/ascendancies.py --old <dir with Slug.html files> Slug ...
        old_p = os.path.join(ROOT, 'data', 'ascendancies_old.json')
        old = json.load(open(old_p, encoding='utf-8')) if os.path.exists(old_p) else {}
        for slug in args[2:]:
            fn = os.path.join(args[1], slug + '.html')
            if os.path.exists(fn):
                old[slug.replace('_', ' ')] = old_passives(open(fn, encoding='utf-8', errors='replace').read())
                print('old', slug, len(old[slug.replace('_', ' ')]), 'passives')
            else:
                print('old', slug, ': no saved page')
        json.dump(old, open(old_p, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
        sys.exit(0)
    for slug in args:
        print('pulling', slug, flush=True)
        a = parse_page(slug)
        data[a['name']] = a
        nt = [n for n in a['nodes'] if n['type'] == 'notable']
        print('  nodes %d (notables %d, with icon %d), connections %d, skills %d' % (
            len(a['nodes']), len(nt), sum(1 for n in a['nodes'] if n['icon']), len(a['conns']),
            sum(len(n['skills']) for n in a['nodes'])))
    json.dump(data, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False)
    print('wrote', OUT, os.path.getsize(OUT) // 1024, 'KB')
