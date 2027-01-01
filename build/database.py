"""Pull the Database pages' data from poe2db (the game's own data, as poe2db publishes it).

    python build/database.py [bases] [gems] [asc]      (no argument = all three)

Writes:
  data/db_bases.json        every base item of every equipment class (plus flasks, charms, jewels)
  data/db_gems.json         every skill, spirit and support gem with its full official tooltip
  data/db_ascendancies.json every ascendancy tree (same format as data/ascendancies.json)
  data/db_cache.json        per-base facts read from each base's own poe2db page (never change; fetched once)

Which entries are left out, and why:
  Base items  - bases poe2db tags "not_for_sale" (demigod items, skill-made weapons, quest items),
                bases whose game path ends in "Unique<n>" (they exist only as the base of one unique item),
                Runeforged / Runemastered results (game path contains "Verisium"),
                weapons with no damage line (summoned by skills), demigod items, items made by an
                ascendancy skill (path ends in "Ascendancy"), and empty template bases (path ends in "Base").
  Gems        - only gems poe2db files under a weapon category (Bow, Mace, Occult, ...), plus supports
                it lists without one (lineage supports, higher-level supports). Skills that only come from
                items, passives, ascendancies or Kalguuran runes are left out (they are not gems).
"""
import base64, html, io, json, os, re, sys, time, urllib.parse, urllib.request
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
BASE = 'https://poe2db.tw/us/'
UA = 'Mozilla/5.0 (compatible; poe2-patchnotes-fan-page/1.0)'
NOW = time.time()
DAY = 86400
# DB_SINCE (unix time): data read before it is out of date (the build sets it to when the patch notes last
# changed). Unset = a manual run: everything is read again (gem tooltips younger than 6 days are kept).
# DB_SINCE=1 = the quick check: only poe2db's list pages are read (base stats are on them), and details are
# fetched just for entries that are new or changed there.
# DB_BUDGET (seconds): once it is used up, entries that already have data keep it, and the script exits
# with code 3 so the build knows to carry on next time. Unset = no limit.
SINCE = float(os.environ.get('DB_SINCE') or 0)
DEADLINE = NOW + float(os.environ.get('DB_BUDGET') or 'inf')
INCOMPLETE = []
def out_of_time():
    if time.time() > DEADLINE:
        INCOMPLETE.append(1)
        return True
    return False
def stale(ts, default_age=None):
    if SINCE:
        return ts < SINCE
    return default_age is None or NOW - ts >= default_age

# poe2db's own order on its Items page
CLASSES = ['Claws', 'Daggers', 'Wands', 'One_Hand_Swords', 'One_Hand_Axes', 'One_Hand_Maces', 'Sceptres', 'Spears', 'Flails',
           'Bows', 'Staves', 'Two_Hand_Swords', 'Two_Hand_Axes', 'Two_Hand_Maces', 'Quarterstaves', 'Crossbows', 'Traps',
           'Talismans', 'Quivers', 'Tower_Shields', 'Targes', 'Bucklers', 'Crest_Shields', 'Foci',
           'Body_Armours', 'Helmets', 'Gloves', 'Boots', 'Amulets', 'Rings', 'Belts',
           'Life_Flasks', 'Mana_Flasks', 'Charms', 'Jewels']
WEAPON_CATS = {'Occult', 'Bow', 'Sword', 'Dagger & Trap', 'Mace', 'Elemental', 'Spear', 'Crossbow', 'Quarterstaff',
               'Primal', 'Axe', 'Flail', 'Claw', 'Wand', 'Staff', 'Sceptre', 'Talisman'}


def get(url):
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                d = r.read()
            time.sleep(0.5)  # be polite to poe2db
            return d
        except Exception as e:
            if attempt == 4:
                raise
            print('   retry', url, e, flush=True)
            time.sleep(5 * (attempt + 1))


def page(slug):
    return get(BASE + slug).decode('utf-8', 'replace')


def text(h):
    """HTML fragment -> clean text; drops poe2db's internal 'secondary' stat lines."""
    h = re.sub(r'<span class="secondary[^"]*">.*?</span>', '', h, flags=re.S)
    h = re.sub(r'<br\s*/?>', '\n', h)
    h = html.unescape(re.sub(r'<[^>]+>', '', h)).replace('—', '-')
    return '\n'.join(l for l in (re.sub(r'[ \t\xa0]+', ' ', x).strip() for x in h.split('\n')) if l)


def divs(h, cls):
    """Contents of every <div class="cls"> (nested divs handled)."""
    out = []
    for m in re.finditer(r'<div class="%s">' % cls, h):
        i, depth, j = m.end(), 1, m.end()
        while depth and j < len(h):
            a, b = h.find('<div', j), h.find('</div>', j)
            if b < 0:
                break
            if 0 <= a < b:
                depth += 1; j = a + 4
            else:
                depth -= 1; j = b + 6
        out.append(h[i:j - 6])
    return out


def img_uri(src, size):
    im = Image.open(io.BytesIO(get(src))).convert('RGBA')
    bb = im.getbbox()
    if bb:
        im = im.crop(bb)
    im.thumbnail((size, size), Image.LANCZOS)
    b = io.BytesIO(); im.save(b, 'WEBP', quality=80, method=6)
    return 'data:image/webp;base64,' + base64.b64encode(b.getvalue()).decode()


def pane(doc, pid):
    m = re.search(r'id="%s" class="tab-pane' % re.escape(pid), doc)
    if not m:
        return ''
    seg = doc[m.start():]
    j = seg.find('class="tab-pane', 60)
    return seg[:j] if j > 0 else seg


def jload(name, default):
    p = os.path.join(DATA, name)
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return default


def jsave(name, obj, **kw):
    p = os.path.join(DATA, name)
    old = jload(name, None)
    if SINCE == 1 and old is not None:   # quick check: leave the file alone if only the time differs
        strip = lambda d: {k: v for k, v in d.items() if k != 'built'}
        if strip(old) == strip(json.loads(json.dumps(obj))):
            print('unchanged', name, flush=True)
            return
    json.dump(obj, open(p + '.tmp', 'w', encoding='utf-8'), ensure_ascii=False, **kw)
    os.replace(p + '.tmp', p)
    print('wrote', p, os.path.getsize(p) // 1024, 'KB', flush=True)


class LayoutChanged(Exception):
    pass


def check_size(what, new, old):
    """A half-loaded or redesigned poe2db page must not empty the Database: stop, and the old data stays."""
    if new < old * 0.8:
        raise LayoutChanged('%s: poe2db now lists %d, we have %d; keeping our data' % (what, new, old))


# ------------------------------------------------------------------ base items
def item_facts(href, cache):
    """Game path, tags and drop level from the base's own poe2db page (cached; read again after a game update)."""
    c = cache.get(href)
    if c and 'drop' in c and not stale(c.get('ts', 0), float('inf')):
        return c
    if c and 'drop' in c and out_of_time():
        return c
    try:
        v = page(href)
    except Exception as e:
        if c and 'drop' in c:
            print('!! could not re-read', href, e)
            return c
        raise
    t = re.sub(r'<script.*?</script>', '', v, flags=re.S)
    t = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', t)))
    tags = re.search(r'\bTags ([a-z0-9_, ]+?)(?: Icon | [A-Z])', t)
    drop = re.search(r'\bDropLevel (\d+)', t)
    c = {'paths': re.findall(r'\bType (Metadata/Items/\S+)', t),
         'tags': [x.strip() for x in tags.group(1).split(',') if x.strip()] if tags else [],
         'drop': int(drop.group(1)) if drop else None, 'ts': NOW}
    cache[href] = c
    return c


def clean_rows(slug, rows, skipped):
    """Drop the entries that aren't normal drops, fix drop levels of same-named variants, sort by level."""
    def skip(r, why):
        skipped.setdefault(slug, []).append([r['name'], why, [r['path']]])
        rows.remove(r)
    for r in list(rows):
        leaf = r['path'].rsplit('/', 1)[-1]
        if 'Demigod' in leaf:
            skip(r, 'demigod item')
        elif re.search(r'Ascendancy$', leaf):
            skip(r, 'made by an ascendancy skill')
        elif re.search(r'Base$', leaf) and not r['props'] and not r['implicits']:
            skip(r, 'empty template base')
    # In a class whose bases deal damage (swords, bows...), a base with no damage line is a skill-made weapon.
    # Caster weapons (wands, staves, sceptres) have no damage line at all, so the rule doesn't apply to them.
    dmg = lambda r: any(p.startswith(('Physical Damage', 'Fire Damage', 'Cold Damage', 'Lightning Damage', 'Chaos Damage'))
                        for p in r['props'])
    if sum(map(dmg, rows)) > len(rows) / 2:
        for r in [r for r in rows if not dmg(r)]:
            skip(r, 'weapon without damage (skill-made)')
    # Two variants on one poe2db page (e.g. Ascetic Garb, drop level 45 and 51): the page's first DropLevel
    # belongs to only one of them; each variant drops at its own required level.
    for r in rows:
        if any(o is not r and o['href'] == r['href'] and o['level'] != r['level'] for o in rows) and r['level']:
            r['drop'] = r['level']
    rows.sort(key=lambda r: (r['drop'] if r['drop'] is not None else r['level'] or 0, r['name']))
    return rows


def scrape_bases():
    cache = jload('db_cache.json', {})
    old = jload('db_bases.json', {})
    old_icons = {r['src']: r['icon'] for rows in old.get('classes', {}).values() for r in rows if r.get('src')}
    out, skipped = {}, {}
    only = [c for c in os.environ.get('DB_CLASSES', '').split(',') if c]   # testing: a few classes only
    for slug in only or CLASSES:
        doc = page(slug)
        seg = pane(doc, slug.replace('_', '') + 'Item')
        if not seg:
            check_size(slug, 0, len(old.get('classes', {}).get(slug.replace('_', ' '), [])))
            print('!! no item list on', slug)
            continue
        listed = re.search(r'<h5 class="card-header">[^<]*?/(\d+)', seg)
        rows = []
        for col in seg.split('<div class="col">')[1:]:
            m = re.search(r'<a class="whiteitem [^"]*"(?: data-hover="[^"]*")? href="([^"]+)"><img[^>]*src="([^"]+)"', col)
            n = re.search(r'<div class="flex-grow-1 ms-2"><a [^>]*>(.*?)</a>', col, re.S)
            if not m or not n:
                continue
            href, src, name = html.unescape(m.group(1)), m.group(2), text(n.group(1))
            body = col[n.end():]
            props = [text(p) for p in divs(body, 'property')]
            req = divs(body, 'requirements')
            reqt = re.sub(r'^Requires:\s*', '', text(req[0])).replace(' ,', ',') if req else ''
            imps = [t for t in (text(x) for x in divs(body, 'implicitMod')) if t]
            f = item_facts(href, cache)
            why = None
            if any('not_for_sale' == t for t in f['tags']):
                why = 'not_for_sale'
            elif f['paths'] and all(re.search(r'Unique\d*$|Verisium', p) for p in f['paths']):
                why = 'unique-only / runeforged'
            if why:
                skipped.setdefault(slug, []).append([name, why, f['paths']])
                continue
            lvl = re.search(r'Level (\d+)', reqt)
            rows.append({'name': name, 'href': href, 'src': src, 'drop': f['drop'],
                         'level': int(lvl.group(1)) if lvl else None, 'req': reqt,
                         'props': props, 'implicits': imps, 'tags': f['tags'], 'path': f['paths'][0] if f['paths'] else '',
                         'icon': old_icons.get(src) or img_uri(src, 56)})
        out[slug.replace('_', ' ')] = clean_rows(slug, rows, skipped)
        check_size(slug, len(rows), len(old.get('classes', {}).get(slug.replace('_', ' '), [])))
        print('%-16s listed %s, kept %d, left out %d' % (slug, listed.group(1) if listed else '?', len(rows),
                                                         len(skipped.get(slug, []))), flush=True)
        jsave('db_cache.json', cache, indent=0, sort_keys=True)
    jsave('db_bases.json', {'built': NOW, 'classes': out, 'skipped': skipped}, indent=0)


# ------------------------------------------------------------------------ gems
def parse_gem(h):
    """Official gem tooltip (poe2db hover) -> name, type, tags, meta lines, description, stat sections."""
    name = re.search(r'<div class="itemName">\s*<span class="lc">(.*?)</span>', h, re.S)
    typ = re.search(r'<div class="itemName typeLine">\s*<span class="lc">(.*?)</span>\s*</div>', h, re.S)
    first = h.split('<div class="hybridHeader gemTabs">')[0]
    props = [text(p) for p in divs(first, 'property')] + [text(p) for p in divs(first, 'requirements')]
    tags = props[0] if props and ':' not in props[0] else ''
    sections = []
    s0 = [t for t in (text(d) for d in divs(first, 'explicitMod')) if t]
    q0 = [t for t in (text(d) for d in divs(first, 'qualityMod')) if t]
    if s0 or q0:
        sections.append({'title': '', 'stats': s0, 'quality': q0})
    for part in h.split('<div class="hybridHeader gemTabs">')[1:]:
        title = re.search(r'<span class="ItemType[^"]*">(.*?)</span>', part, re.S)
        props_p = [t.replace('\n', ' ') for t in (text(d) for d in divs(part, 'hybridProperty')) if t]
        stats = [t for t in (text(d) for d in divs(part, 'explicitMod')) if t]
        quality = [t for t in (text(d) for d in divs(part, 'qualityMod')) if t]   # standard quality only
        if stats or quality or props_p:
            sections.append({'title': text(title.group(1)) if title else '', 'props': props_p, 'stats': stats, 'quality': quality})
    return {'name': text(name.group(1)) if name else '', 'type': text(typ.group(1)) if typ else '',
            'tags': tags, 'meta': [p.replace('\n', ' ') for p in props if p != tags],
            'desc': ' '.join(text(d) for d in divs(first, 'secDescrText')), 'sections': sections}


def gem_groups(doc, pid):
    """poe2db's gem list, table by table: [(category, [(href, name, hover, colour class, icon src)])]."""
    seg = pane(doc, pid)
    parts = re.split(r'<thead><th><th>([^<]+)', seg)
    out = []
    for k in range(1, len(parts), 2):
        rows = re.findall(r'<tr data-filters="[^"]*"><td><a class="(\w+)" data-hover="([^"]+)" href="([^"]+)">'
                          r'<img[^>]*src="([^"]+)"[^>]*/?></a><td><a [^>]*>([^<]+)</a>', parts[k + 1])
        out.append((html.unescape(parts[k]).strip(),
                    [(html.unescape(h), html.unescape(n).strip(), html.unescape(hv), c, s) for c, hv, h, s, n in rows]))
    return out


def support_groups(doc):
    """Every support gem from poe2db's Support Gems List. That page no longer shows weapon categories, so those
    come from data/support_cats.json; same output as gem_groups ('Name' = no category)."""
    known = jload('support_cats.json', {'cats': {}, 'left_out': []})
    rows = {}
    for col in pane(doc, 'SupportGemsList').split('<div class="col">')[1:]:
        m = re.search(r'<a class="(\w+)" data-hover="([^"]+)" href="([^"]+)"><img[^>]*src="([^"]+)"', col)
        n = re.search(r'<div class="flex-grow-1 ms-2"><div><a [^>]*>([^<]+)</a>', col)
        if m and n:
            c, hv, h, s = (html.unescape(x) for x in m.groups())
            if h not in known['left_out']:
                rows[h] = (h, html.unescape(n.group(1)).strip(), hv, c, s)
    out = [(cat, [rows[h] for h in hrefs if h in rows]) for cat, hrefs in known['cats'].items()]
    filed = {h for hrefs in known['cats'].values() for h in hrefs}
    return out + [('Name', [r for h, r in rows.items() if h not in filed])]


def scrape_gems():
    old = jload('db_gems.json', {})
    old_by = {g['href']: g for g in old.get('gems', {}).values()}
    gems, lists = {}, {}
    spirit_hrefs = set()
    for kind, slug, pid in (('spirit', 'Spirit_Gems', 'SpiritGems'), ('skill', 'Skill_Gems', 'SkillGems'),
                            ('support', 'Support_Gems', 'SupportGems')):
        doc = page(slug)
        cats = {}
        for cat, rows in support_groups(doc) if kind == 'support' else gem_groups(doc, pid):
            if cat in WEAPON_CATS:
                label = cat
            elif kind == 'support' and cat == 'Name':
                label = None   # supports with no weapon category: sorted into Lineage / Other below
            else:
                print('   %s: left out group %r (%d entries)' % (slug, cat, len(rows)))
                continue
            for href, name, hover, colour, src in rows:
                if kind == 'skill' and href in spirit_hrefs:
                    continue   # listed under Spirit Gems
                if kind == 'spirit':
                    spirit_hrefs.add(href)
                g = gems.get(href)
                if not g:
                    g = gems[href] = {'href': href, 'name': name, 'kind': kind, 'hover': hover, 'colour': colour, 'src': src}
                cats.setdefault(label or '', [])
                if href not in cats[label or '']:
                    cats[label or ''].append(href)
        lists[kind] = cats
        check_size(slug, len({h for v in cats.values() for h in v}),
                   len({h for v in old.get('lists', {}).get(kind, {}).values() for h in v}))
        print(slug, {k or '(no category)': len(v) for k, v in cats.items()}, flush=True)
    done = 0
    # new gems first, then the oldest tooltips
    order = sorted(gems, key=lambda h: (old_by.get(h) or {}).get('ts', 0) if (old_by.get(h) or {}).get('tip') else -1)
    for href in order:
        g, o = gems[href], old_by.get(href)
        if o and o.get('hover') == g['hover'] and o.get('tip') and (not stale(o.get('ts', 0), 6 * DAY) or out_of_time()):
            g.update(tip=o['tip'], ts=o['ts'], icon=o['icon'])
            continue
        url = g['hover'] if g['hover'].startswith('http') else BASE + 'hover' + g['hover']
        try:
            g['tip'] = parse_gem(get(url).decode('utf-8', 'replace'))
        except Exception as e:
            print('!! tooltip failed', g['name'], e)
            if o and o.get('tip'):
                g.update(tip=o['tip'], ts=o.get('ts', 0), icon=o['icon'])
            continue
        if g['tip']['name'] and g['tip']['name'] != g['name']:
            print('   note: list name %r, tooltip name %r' % (g['name'], g['tip']['name']))
        g['ts'] = NOW
        g['icon'] = (o or {}).get('icon') if (o or {}).get('src') == g['src'] else None
        g['icon'] = g['icon'] or img_uri(g['src'], 48)
        done += 1
        if done % 50 == 0:
            print('   tooltips', done, flush=True)
    print('gems', len(gems), 'tooltips fetched', done)
    # supports with no weapon category: lineage supports (their official tags say "Lineage") and the rest
    loose = lists['support'].pop('', [])
    lin = [h for h in loose if 'Lineage' in (gems[h].get('tip') or {}).get('tags', '').split(', ')]
    lists['support']['Lineage Supports'] = lin
    lists['support']['Other Supports'] = [h for h in loose if h not in lin]
    print('   lineage', len(lin), 'other', len(loose) - len(lin))
    jsave('db_gems.json', {'built': NOW, 'gems': gems, 'lists': lists}, indent=0)


# ---------------------------------------------------------------- ascendancies
def scrape_asc():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ascendancies as A
    seen = {}
    def cget(url):   # ascendancies.py's reader, with this script's retries
        if url not in seen:
            seen[url] = get(url)
        return seen[url]
    A.get = cget
    seg = pane(page('Ascendancy_class'), 'AscendancyClasses')
    out, classes, cur = {}, [], None
    # poe2db lists each base class, then its ascendancies: walk the links in page order
    hrefs = []
    for h in re.findall(r'<a [^>]*href="/us/([^"#?]+)"', seg):
        if not hrefs or hrefs[-1] != h:
            hrefs.append(h)
    BASECLS = {'Ranger', 'Huntress', 'Shadow', 'Monk', 'Witch', 'Sorceress', 'Marauder', 'Warrior', 'Duelist',
               'Mercenary', 'Templar', 'Druid'}
    for h in hrefs:
        n = urllib.parse.unquote(h).replace('_', ' ')
        if n in BASECLS:
            cur = {'class': n, 'asc': []}
            classes.append(cur)
        elif cur is not None and n not in cur['asc']:
            cur['asc'].append(n)
    old = jload('db_ascendancies.json', {}).get('trees', {})
    todo = [(c, n) for c in classes for n in c['asc']]
    check_size('ascendancies', len(todo), len(old))
    todo.sort(key=lambda cn: old.get(cn[1], {}).get('ts', 0) if cn[1] in old else -1)   # new, then oldest
    for c, n in todo:
        if n in old and (not stale(old[n].get('ts', 0)) or out_of_time()):
            out[n] = dict(old[n], cls=c['class'])
            continue
        print('ascendancy', c['class'], '/', n, flush=True)
        try:
            a = A.parse_page(n.replace(' ', '_'))
            a['cls'], a['ts'] = c['class'], time.time()
            out[n] = a
        except Exception as e:
            print('!! failed', n, e)
            if n in old:
                out[n] = old[n]
    out = {n: out[n] for c in classes for n in c['asc'] if n in out}   # page order
    jsave('db_ascendancies.json', {'built': NOW, 'classes': classes, 'trees': out})


if __name__ == '__main__':
    what = sys.argv[1:] or ['bases', 'gems', 'asc']
    broken = False
    for name, scrape in (('bases', scrape_bases), ('gems', scrape_gems), ('asc', scrape_asc)):
        if name in what:
            try:
                scrape()
            except LayoutChanged as e:   # the other parts can still update
                print('!!', e, flush=True)
                broken = True
    if broken:
        sys.exit(4)
    if INCOMPLETE:
        print('ran out of time: the rest is read on the next run')
        sys.exit(3)
