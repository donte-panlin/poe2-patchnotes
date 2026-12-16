"""Icons and unique-item slots from poe2db, with a persistent cache.

usage: python enrich.py <work/src/model.json> <data dir> <work/src out dir>

Cache files in the data dir (committed to the repo, so each run only asks
poe2db about names it has not resolved yet):
  poe2db.json    name -> {"src", "color", "cls", "ts"}   (resolved facts)
  icon_uris.json image src -> small webp data URI
  lists_ts.txt   when the big poe2db list pages were last read
Writes icons.json and slots.json for render.py into the out dir.
"""
import base64, hashlib, html, io, json, os, re, sys, time, urllib.parse, urllib.request
from PIL import Image

MODEL, DATA, OUTDIR = sys.argv[1], sys.argv[2], sys.argv[3]
UA = 'Mozilla/5.0 (compatible; poe2-patchnotes-fan-page/1.0)'
DAY = 24 * 3600
NOW = time.time()
model = json.load(open(MODEL, encoding='utf-8'))
names = dict(model['names'])  # name -> kind hint
# renamed uniques / gems ("Has been renamed to X") also need their new name looked up
for sec in model['sections']:
    kind = 'Unique item' if 'Unique' in sec['title'] else 'any'
    for new in re.findall(r'renamed to ([A-Z][^.<]+?)\.', json.dumps(sec, ensure_ascii=False)):
        names.setdefault(new.strip(), kind)

def gem_variants(n):
    """'Armour Break I, II, III' -> each gem; 'Ambush Support' -> 'Ambush'."""
    m = re.match(r'^(.*?) ((?:I|II|III|IV|V)(?:(?:,\s*|\s+and\s+|,\s*and\s+)(?:I|II|III|IV|V))+)$', n)
    if m:
        return ['%s %s' % (m.group(1), r) for r in re.findall(r'\b(?:IV|V|III|II|I)\b', m.group(2))]
    if n.endswith(' Support'):
        return [n[:-8]]
    return []
for n, k in list(names.items()):
    if 'unique' not in k.lower():
        for v in gem_variants(n):
            names.setdefault(v, 'Support')

def jload(p, d):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return d

cache_p, uris_p, lists_p = (os.path.join(DATA, f) for f in ('poe2db.json', 'icon_uris.json', 'lists_ts.txt'))
cache, uris = jload(cache_p, {}), jload(uris_p, {})

def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        data = r.read()
    time.sleep(0.4)  # be polite to poe2db
    return data

def norm(s):
    return re.sub(r'[^a-z0-9]', '', html.unescape(s).lower().replace('’', "'"))

def slug(name):
    s = name.replace('’', "'").replace("'", '')
    return re.sub(r'[^A-Za-z0-9 \-]', '', s).strip().replace(' ', '_')

def entry(name):
    return cache.setdefault(name, {})

# ------------------------------------------------- 1. big list pages (daily)
lists_age = NOW - float(open(lists_p).read()) if os.path.exists(lists_p) else 1e12
if lists_age > DAY * 0.9:
    A_IMG = re.compile(r'<a class="([^"]*)"[^>]*href="(?:/us/)?([^"]+)"[^>]*><img[^>]*src="(https://cdn\.poe2db\.tw/[^"]+)"')
    A_NAME = re.compile(r'<a class="([^"]*)"[^>]*href="(?:/us/)?([^"#?]+)"[^>]*>(?:<span class="uniqueName">)?([^<]{2,60})<')
    UNI = re.compile(r'<span class="uniqueName">([^<]+)</span>\s*<span class="uniqueTypeLine">([^<]*)</span></a></div><div>([^<]+)</div>')
    slug_img, slug_col, name_slug, uni_cls, uni_tip, gem_tip = {}, {}, {}, {}, {}, {}
    for page in ('Skill_Gems', 'Support_Gems', 'Spirit_Gems', 'Unique_item'):
        try:
            c = get('https://poe2db.tw/us/' + page).decode('utf-8', 'replace')
        except Exception as e:
            print('  list page failed', page, e)
            continue
        for cls, sl, src in A_IMG.findall(c):
            slug_img.setdefault(norm(sl), src)
            m = re.search(r'gem_(\w+)', cls)
            if m: slug_col.setdefault(norm(sl), m.group(1))
        for cls, sl, nm in A_NAME.findall(c):
            name_slug.setdefault(norm(nm), norm(sl))
            m = re.search(r'gem_(\w+)', cls)
            if m: slug_col.setdefault(norm(sl), m.group(1))
        for nm, base, cl in UNI.findall(c):
            uni_cls.setdefault(norm(nm), cl.strip())
        for tip, nm in re.findall(r'<a class="UniqueItem" data-hover="(https://cdn\.poe2db\.tw/cache2/[^"]+)" href="/us/[^"]+"><span class="uniqueName">([^<]+)</span>', c):
            uni_tip.setdefault(norm(nm), tip)
        for tip, nm in re.findall(r'<a class="gem_\w+" data-hover="([^"]+)" href="/us/[^"]+">([^<]+)</a>', c):
            gem_tip.setdefault(norm(nm), html.unescape(tip))
        for tip, nm in re.findall(r'<a class="GemItem" href="[^"]+" data-hover="([^"]+)">([^<]+)</a>', c):
            gem_tip.setdefault(norm(nm), html.unescape(tip))
    hits = 0
    for name in names:
        k = norm(name)
        sl = name_slug.get(k, k)
        src = slug_img.get(sl) or slug_img.get(k)
        e = entry(name)
        if src:
            e['src'], e['color'] = src, slug_col.get(sl) or slug_col.get(k)
            hits += 1
        if 'unique' not in names[name].lower() and (gem_tip.get(k) or gem_tip.get(sl)):
            e['gem_hover'] = gem_tip.get(k) or gem_tip.get(sl)
        for cand in (k, 'the' + k, k[3:] if k.startswith('the') else None,
                     norm(name.replace("'s ", ' ')) if "'s " in name else None):
            if cand and cand in uni_cls:
                e['cls'] = uni_cls[cand]
                if cand in uni_tip:
                    e['tip_url'] = uni_tip[cand]
                break
    open(lists_p, 'w').write(str(NOW))
    print('  list pages read; icons matched', hits)

# ------------------------------------------- 2. item pages for unresolved names
CLASSES = ['Two Hand Swords', 'One Hand Swords', 'Two Hand Maces', 'One Hand Maces', 'Quarterstaves', 'Crossbows',
           'Bows', 'Wands', 'Staves', 'Sceptres', 'Spears', 'Talismans', 'Daggers', 'Claws', 'Flails', 'Traps',
           'Body Armours', 'Helmets', 'Gloves', 'Boots', 'Belts', 'Amulets', 'Rings', 'Shields', 'Bucklers', 'Foci',
           'Quivers', 'Jewels', 'Charms', 'Life Flasks', 'Mana Flasks']
SING = {c: (c[:-1] if c.endswith('s') else c) for c in CLASSES}
SING.update({'Quarterstaves': 'Quarterstaff', 'Staves': 'Staff', 'Foci': 'Focus', 'Gloves': 'Gloves', 'Boots': 'Boots'})
FOLDER = [('Gloves', 'Gloves'), ('Boots', 'Boots'), ('Helmets', 'Helmets'), ('BodyArmours', 'Body Armours'),
          ('Shields', 'Shields'), ('Bucklers', 'Bucklers'), ('Foci', 'Foci'), ('Belts', 'Belts'), ('Amulets', 'Amulets'),
          ('Rings', 'Rings'), ('Jewels', 'Jewels'), ('Quivers', 'Quivers'), ('Flasks', 'Life Flasks'), ('Charms', 'Charms'),
          ('Bows', 'Bows'), ('Crossbows', 'Crossbows'), ('Wands', 'Wands'), ('Staves', 'Staves'), ('Sceptres', 'Sceptres'),
          ('Spears', 'Spears'), ('Quarterstaves', 'Quarterstaves'), ('Daggers', 'Daggers'), ('Claws', 'Claws'),
          ('OneHandMaces', 'One Hand Maces'), ('TwoHandMaces', 'Two Hand Maces'), ('OneHandSwords', 'One Hand Swords'),
          ('TwoHandSwords', 'Two Hand Swords'), ('Talismans', 'Talismans')]

def page_text(v):
    m = re.search(r'<main.*?</main>', v, re.S) or re.search(r'<body.*', v, re.S)
    t = re.sub(r'<script.*?</script>|<style.*?</style>', '', m.group(0) if m else v, flags=re.S)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', t)))

asked = 0
for name, kind in names.items():
    e = entry(name)
    unique = 'unique' in kind.lower()
    if e.get('src') and (e.get('cls') or not unique):
        continue
    if ',' in name or len(name) > 40 or NOW - e.get('ts', 0) < DAY:
        continue
    e['ts'] = NOW
    asked += 1
    try:
        v = get('https://poe2db.tw/us/' + urllib.parse.quote(slug(name))).decode('utf-8', 'replace')
    except Exception:
        continue
    if not e.get('src'):
        pats = [r'src="(https://cdn\.poe2db\.tw/image/Art/2DItems/[^"]*/Uniques/[^"]+)"'] if unique else \
               [r'src="(https://cdn\.poe2db\.tw/image/Art/2DArt/SkillIcons/[^"]+)"',
                r'src="(https://cdn\.poe2db\.tw/image/Art/2DItems/[^"]*/Uniques/[^"]+)"']
        for p in pats:
            m = re.search(p, v)
            if m:
                e['src'] = m.group(1)
                break
    if unique and not e.get('cls'):
        t = page_text(v)
        i = t.find('Unique ' + name)
        if i >= 0:
            seg = t[i + len('Unique ' + name): i + len(name) + 160]
            best = None
            for cl in CLASSES:
                for form in (cl, SING[cl]):
                    j = seg.find(' ' + form + ' ')
                    if j >= 0 and (best is None or j < best[0]):
                        best = (j, cl)
            if best:
                e['cls'] = best[1]
        if not e.get('cls'):
            for m in re.finditer(r'/2DItems/([^"]*?)/Uniques/([^"/]+)\.webp', v):
                if norm(m.group(2)) == norm(name):
                    for key, cl in FOLDER:
                        if '/' + key.lower() + '/' in ('/' + m.group(1) + '/').lower():
                            e['cls'] = cl
                            break
                    break
print('  item pages asked', asked)

# ------------------ 2a. full current tooltip of each unique (poe2db, content-hashed URL)
def tip_text(h):
    h = re.sub(r'<span class="secondary[^"]*">.*?</span>', '', h, flags=re.S)
    h = re.sub(r'<br\s*/?>', '\n', h)
    h = html.unescape(re.sub(r'<[^>]+>', '', h)).replace('—', '-')
    return '\n'.join(l for l in (re.sub(r'[ \t\xa0]+', ' ', x).strip() for x in h.split('\n')) if l)

def parse_tip(h):
    g = lambda p: [t for t in (tip_text(x) for x in re.findall(p, h, re.S)) if t]
    name = re.search(r'<div class="itemName">\s*<span class="lc">(.*?)</span>', h, re.S)
    base = re.search(r'<div class="itemName typeLine">\s*<span class="lc">(.*?)</span>', h, re.S)
    req = re.search(r'<div class="requirements">(.*?)</div>', h, re.S)
    fl = re.search(r'<div class="FlavourText">(.*?)</div>', h, re.S)
    props = g(r'<div class="property">(.*?)</div>')
    return {'name': tip_text(name.group(1)) if name else '', 'base': tip_text(base.group(1)) if base else '',
            'cls': props[0] if props and ':' not in props[0] else '',
            'props': [p for p in props if ':' in p],
            'req': re.sub(r'^Requires:\s*', '', tip_text(req.group(1))).replace(' ,', ',') if req else '',
            'implicits': g(r'<div class="implicitMod">(.*?)</div>'),
            'explicits': g(r'<div class="explicitMod">(.*?)</div>'),
            'flavour': tip_text(fl.group(1)).replace('\n', ' ') if fl else ''}

tips = 0
for name, kind in names.items():
    e = cache.get(name) or {}
    url = e.get('tip_url')
    if not url or e.get('tip_from') == url:
        continue
    try:
        e['tip'] = parse_tip(get(url).decode('utf-8', 'replace'))
        e['tip_from'] = url
        tips += 1
    except Exception as ex:
        print('  tooltip failed', name, ex)
print('  unique tooltips fetched', tips)

# 2c. uniques not on poe2db's unique list yet (e.g. ones GGG disabled at launch): read the tooltip from the
# item's own page. Only for uniques new in 1.0 (no pre-1.0 record), so it can't be an older version.
UOLD = jload(os.path.join(DATA, 'uniques_old.json'), {})
page_tips = 0
for name, kind in names.items():
    e = entry(name)
    if 'unique' not in kind.lower() or name in UOLD or e.get('tip_url') or ',' in name or len(name) > 40:
        continue
    if NOW - e.get('tip_page_ts', 0) < DAY:
        continue
    e['tip_page_ts'] = NOW
    try:
        v = get('https://poe2db.tw/us/' + urllib.parse.quote(slug(name))).decode('utf-8', 'replace')
    except Exception:
        continue
    for m in re.finditer(r'<div class="newItemPopup UniquePopup', v):
        end = v.find('<div class="itemboximage">', m.start())
        t = parse_tip(v[m.start(): end if end > 0 else m.start() + 30000])
        if norm(t['name']) == norm(name):
            if not t['base']:
                break   # a name-only placeholder: nothing published yet
            if not t['implicits'] and not t['explicits']:
                t['partial'] = True   # poe2db has the base item only, not this unique's modifiers
            e['tip'], e['tip_from'] = t, 'page'
            page_tips += 1
            break
print('  unique tooltips from item pages', page_tips)

# ------------------- 2g. official gem tooltips (skills / supports), refreshed weekly
def nkey_eq(a, b):
    return norm(a) == norm(b)

def gdivs(h, cls):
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

def parse_gem(h):
    name = re.search(r'<div class="itemName">\s*<span class="lc">(.*?)</span>', h, re.S)
    typ = re.search(r'<div class="itemName typeLine">\s*<span class="lc">(.*?)</span>\s*</div>', h, re.S)
    first = h.split('<div class="hybridHeader gemTabs">')[0]
    props = [tip_text(p) for p in gdivs(first, 'property')] + [tip_text(p) for p in gdivs(first, 'requirements')]
    tags = props[0] if props and ':' not in props[0] else ''
    sections = []
    # single-part gems keep their stats before any tab header
    s0 = [t for t in (tip_text(d) for d in gdivs(first, 'explicitMod')) if t]
    q0 = [t for t in (tip_text(d) for d in gdivs(first, 'qualityMod')) if t]
    if s0 or q0:
        sections.append({'title': '', 'stats': s0, 'quality': q0})
    for part in h.split('<div class="hybridHeader gemTabs">')[1:]:
        title = re.search(r'<span class="ItemType[^"]*">(.*?)</span>', part, re.S)
        stats = [t for t in (tip_text(d) for d in gdivs(part, 'explicitMod')) if t]
        quality = [t for t in (tip_text(d) for d in gdivs(part, 'qualityMod')) if t]
        if stats or quality:
            sections.append({'title': tip_text(title.group(1)) if title else '', 'stats': stats, 'quality': quality})
    if not name and typ:
        # skill-only pages (a skill granted by something else, e.g. Summon Raging Spirit): name + description only
        name, typ = typ, None
        return {'name': tip_text(name.group(1)), 'type': 'Skill', 'tags': '', 'meta': [],
                'desc': ' '.join(tip_text(d) for d in gdivs(first, 'secDescrText')), 'sections': sections}
    return {'name': tip_text(name.group(1)) if name else '', 'type': tip_text(typ.group(1)) if typ else '',
            'tags': tags, 'meta': [p for p in props if p != tags],
            'desc': ' '.join(tip_text(d) for d in gdivs(first, 'secDescrText')), 'sections': sections}

gems_done = 0
for name in names:
    e = cache.get(name) or {}
    key = e.get('gem_hover')
    if not key or (e.get('gem_from') == key and NOW - e.get('gem_ts', 0) < 7 * DAY):
        continue
    try:
        url = key if key.startswith('http') else 'https://poe2db.tw/us/hover' + key
        e['gem'] = parse_gem(get(url).decode('utf-8', 'replace'))
        e['gem_from'], e['gem_ts'] = key, NOW
        gems_done += 1
    except Exception as ex:
        print('  gem tooltip failed', name, ex)
print('  gem tooltips fetched', gems_done)

# gems not on the list pages (e.g. the new Duelist / Shadow skills): read the tooltip from the gem's own page
page_done = 0
for name, kind in names.items():
    e = entry(name)
    if 'unique' in kind.lower() or e.get('gem') or ',' in name or len(name) > 40:
        continue
    if NOW - e.get('gem_page_ts', 0) < 7 * DAY:
        continue
    e['gem_page_ts'] = NOW
    try:
        v = get('https://poe2db.tw/us/' + urllib.parse.quote(slug(name))).decode('utf-8', 'replace')
    except Exception:
        continue
    i = v.find('<div class="newItemPopup GemPopup')
    if i < 0:
        continue
    end = v.find('<div class="itemboximage">', i)
    pop = v[i:end if end > 0 else i + 60000]
    g = parse_gem(pop)
    if nkey_eq(g.get('name', ''), name):
        e['gem'] = g
        ic = re.search(r'class="gemSkill" src="([^"]+)"', v[i:i + 600])
        if ic and not e.get('src'):
            e['src'] = ic.group(1)
        page_done += 1
print('  gem tooltips from gem pages', page_done)

# ------------------------- 2b. unique requirements (item pages are 1.0-current)
REQ = re.compile(r'Requires: (Level \d+(?: , \d+ (?:Str|Dex|Int))*)')
req_asked = 0
for name, kind in names.items():
    if 'unique' not in kind.lower():
        continue
    e = entry(name)
    if 'req' in e or NOW - e.get('req_ts', 0) < DAY or ',' in name or len(name) > 40:
        continue
    e['req_ts'] = NOW
    req_asked += 1
    try:
        t = page_text(get('https://poe2db.tw/us/' + urllib.parse.quote(slug(name))).decode('utf-8', 'replace'))
    except Exception:
        continue
    # "Deferred ... Unique NAME" = the 1.0 version of the item; "NAME NAME base" = older data
    i, current = t.find('Unique ' + name), True
    if i < 0:
        i, current = t.find(name + ' ' + name), False
    if i < 0:
        continue  # page doesn't describe this unique yet: try again tomorrow
    m = REQ.search(t, i, i + 900)
    e['req'] = m.group(1).replace(' , ', ', ') if m else ''
    e['req_current'] = current
print('  requirement pages asked', req_asked)

# ------------------------------------------------ 3. images -> small data URIs
made = 0
for name, e in cache.items():
    src = e.get('src')
    if not src or src in uris:
        continue
    try:
        im = Image.open(io.BytesIO(get(src))).convert('RGBA')
        bb = im.getbbox()
        if bb: im = im.crop(bb)
        im.thumbnail((96, 96), Image.LANCZOS)
        b = io.BytesIO(); im.save(b, 'WEBP', quality=82, method=6)
        uris[src] = 'data:image/webp;base64,' + base64.b64encode(b.getvalue()).decode()
        made += 1
    except Exception as ex:
        print('  image failed', name, ex)
print('  new images', made)

json.dump(cache, open(cache_p, 'w', encoding='utf-8'), ensure_ascii=False, indent=0, sort_keys=True)
json.dump(uris, open(uris_p, 'w', encoding='utf-8'), sort_keys=True)

# ------------------------------------------------ 4. outputs for render.py
icons, slots, reqs, utips, gems = {}, {}, {}, {}, {}
for name in names:
    e = cache.get(name, {})
    if e.get('tip'):
        utips[name] = e['tip']
    if e.get('gem') and e['gem'].get('name'):
        gems[name] = e['gem']
    if e.get('req'):
        reqs[name] = {'req': e['req'], 'current': e.get('req_current', False)}
    if e.get('src') in uris:
        icons[name] = {'uri': uris[e['src']], 'color': e.get('color'),
                       'shape': 'item' if '/2DItems/' in e['src'] else 'skill'}
    if e.get('cls'):
        slots[norm(name)] = {'cls': e['cls']}
json.dump(icons, open(os.path.join(OUTDIR, 'icons.json'), 'w', encoding='utf-8'))
json.dump(slots, open(os.path.join(OUTDIR, 'slots.json'), 'w', encoding='utf-8'))
json.dump(reqs, open(os.path.join(OUTDIR, 'reqs.json'), 'w', encoding='utf-8'), ensure_ascii=False)
json.dump(utips, open(os.path.join(OUTDIR, 'utips.json'), 'w', encoding='utf-8'), ensure_ascii=False)
json.dump(gems, open(os.path.join(OUTDIR, 'gems.json'), 'w', encoding='utf-8'), ensure_ascii=False)
print('  gem tooltips available', len(gems))
print('  unique tooltips available', len(utips))
print('  unique requirements known', len(reqs))
print('  icons', len(icons), 'of', len(names), '| unique slots', len(slots))
