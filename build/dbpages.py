"""Render the Database pages from the data database.py pulled from poe2db.

    python build/dbpages.py            -> docs/database.html (Base Items), docs/database-gems.html,
                                          docs/database-ascendancies.html

Each page is a model in the same shape as the patch notes (sections -> subsections -> blocks),
drawn by render.py so it looks and works like the rest of the site.
"""
import json, os, re, shutil, subprocess, sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B, DATA, DOCS = (os.path.join(ROOT, d) for d in ('build', 'data', 'docs'))
WORK = os.path.join(ROOT, 'work', 'db')


def jload(name, default=None):
    try:
        return json.load(open(os.path.join(DATA, name), encoding='utf-8'))
    except Exception:
        return default


def when(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


FOOTER = ('Unofficial fan database. Item, gem and passive data from poe2db.tw (the game\'s own data files). '
          'Names link to poe2wiki. Content © Grinding Gear Games.')

# ------------------------------------------------------------------ base items
OFFHAND = ['Quivers', 'Tower Shields', 'Targes', 'Bucklers', 'Crest Shields', 'Foci']
ARMOUR = ['Body Armours', 'Helmets', 'Gloves', 'Boots']
JEWELLERY = ['Amulets', 'Rings', 'Belts']
FLASKS = ['Life Flasks', 'Mana Flasks', 'Charms']
DEF = ['Armour', 'Evasion Rating', 'Energy Shield']
DEF_LABEL = {'Armour': 'Armour', 'Evasion Rating': 'Evasion', 'Energy Shield': 'Energy Shield'}


def defence_key(row):
    keys = {p.split(':', 1)[0].strip() for p in row['props'] if ':' in p}
    return tuple(k for k in DEF if k in keys)


def bases_model(db):
    classes = db['classes']
    def hand(cls):
        paths = ' '.join(r.get('path', '') for r in classes[cls])
        one, two = paths.count('/OneHandWeapons/'), paths.count('/TwoHandWeapons/')
        return 'one' if one > two else 'two' if two > one else None
    weapons = [c for c in classes if c not in OFFHAND + ARMOUR + JEWELLERY + FLASKS + ['Jewels']]
    groups = [('One-Handed Weapons', [c for c in weapons if hand(c) == 'one']),
              ('Two-Handed Weapons', [c for c in weapons if hand(c) == 'two']),
              ('Off-hands', [c for c in OFFHAND if c in classes]),
              ('Armour', [c for c in ARMOUR if c in classes]),
              ('Jewellery', [c for c in JEWELLERY if c in classes]),
              ('Flasks & Charms', [c for c in FLASKS if c in classes]),
              ('Jewels', ['Jewels'] if 'Jewels' in classes else [])]
    other = [c for c in weapons if hand(c) is None]
    if other:
        groups.insert(2, ('Other Weapons', other))
    sections, total = [], 0
    for title, clss in groups:
        if not clss:
            continue
        subs = []
        for cls in clss:
            rows = classes[cls]
            total += len(rows)
            by_def = {}
            for r in rows:
                by_def.setdefault(defence_key(r), []).append(r)
            if len(by_def) > 1 and all(by_def.keys()):
                # armour pieces / shields: one table per defence type, as the game splits them
                order = sorted(by_def, key=lambda k: (len(k), [DEF.index(x) for x in k]))
                blocks = [{'t': 'grp', 'title': ' / '.join(DEF_LABEL[x] for x in k), 'count': len(by_def[k]),
                           'blocks': [{'t': 'dbbases', 'cls': cls, 'rows': by_def[k]}]} for k in order]
            else:
                blocks = [{'t': 'dbbases', 'cls': cls, 'rows': rows}]
            subs.append({'title': '%s (%d)' % (cls, len(rows)), 'blocks': blocks})
        sections.append({'title': title, 'blocks': [], 'subs': subs})
    left = sum(len(v) for v in db.get('skipped', {}).values())
    return {
        'page': 'db-bases', 'title': 'Base Items', 'date': when(db['built']), 'search': 'Search base type, implicit…',
        'subtitle': 'Every base item type, by class, sorted by level',
        'intro': ['Every base type of every equipment class, plus flasks, charms and jewels, with its official '
                  'properties, requirements and implicit modifiers. Each table is sorted by <b>drop level</b> '
                  '(the item level a base starts dropping at), which for gear is also the level needed to equip it.',
                  'Left out: bases that exist only for a unique item, Runeforged / Runemastered versions, demigod and '
                  'other items poe2db marks as not obtainable as drops, items and weapons made by skills, and empty template bases. A few bases only come '
                  'from specific content; poe2db\'s base lists don\'t say which, so they are included.'],
        'stats': [('Base types', total), ('Item classes', len(classes)), ('Left out', left)],
        'legend': '<b>Base DPS</b> = average damage x attacks per second, before any modifiers, runes or quality. '
                  'Click a name to open it on poe2wiki.',
        'footer': FOOTER, 'sections': sections, 'names': {}}


# ------------------------------------------------------------------------ gems
def tier_of(g):
    for m in (g.get('tip') or {}).get('meta', []):
        t = re.match(r'Tier: (\d+)', m)
        if t:
            return int(t.group(1))
    return 99


def gems_model(db):
    gems = db['gems']
    def items(hrefs):
        gl = [gems[h] for h in hrefs if h in gems]
        return sorted(gl, key=lambda g: (tier_of(g), g['name']))
    sections, counts = [], {}
    for kind, title in (('skill', 'Skill Gems'), ('spirit', 'Spirit Gems'), ('support', 'Support Gems')):
        cats = db['lists'].get(kind, {})
        subs = [{'title': '%s (%d)' % (c, len(h)), 'blocks': [{'t': 'dbgems', 'gems': items(h)}]}
                for c, h in cats.items() if h]
        counts[kind] = len({h for v in cats.values() for h in v})
        sections.append({'title': title, 'blocks': [], 'subs': subs})
    return {
        'page': 'db-gems', 'title': 'Gems', 'date': when(db['built']), 'search': 'Search gem, tag, stat…',
        'subtitle': 'Skill, spirit and support gems with their official tooltips',
        'intro': ['Every skill, spirit and support gem, grouped by the weapon category poe2db files it under, '
                  'sorted by gem tier. A gem that fits several categories is listed in each. '
                  'Click a gem to open its full tooltip: cost, requirements, every part of the skill, and quality bonus. '
                  'Values in brackets are the range from gem level 1 to its maximum.',
                  'Skills that only come from items, passives, ascendancies or Kalguuran runes are not gems, so they are '
                  'not listed here.'],
        'stats': [('Skill gems', counts['skill']), ('Spirit gems', counts['spirit']), ('Support gems', counts['support'])],
        'legend': '<b>T</b> = gem tier. <b style="color:#ff8f7a">Str</b> <b style="color:#8fe08a">Dex</b> '
                  '<b style="color:#8ab8ff">Int</b> = attributes the gem requires.',
        'footer': FOOTER, 'sections': sections, 'names': {}}


# ---------------------------------------------------------------- ascendancies
def asc_model(db):
    sections, n = [], 0
    for c in db['classes']:
        names = [a for a in c['asc'] if a in db['trees']]
        if not names:
            continue
        n += len(names)
        sections.append({'title': 'The ' + c['class'], 'blocks': [{'t': 'ascnew', 'name': a} for a in names], 'subs': []})
    return {
        'page': 'db-asc', 'title': 'Ascendancies', 'date': when(db['built']), 'search': 'Search passive, skill, keyword…',
        'subtitle': 'Every ascendancy tree with all its passives',
        'intro': ['Every ascendancy class with its full passive tree, as the game draws it. Hover or tap a passive to see '
                  'where it sits on the tree; click a node on the tree to jump to its passive. '
                  'Skills an ascendancy grants open into their official tooltip.'],
        'stats': [('Classes', len(sections)), ('Ascendancies', n)],
        'legend': 'Paths start at the ◆ marker. Notables are listed first, then the small passives.',
        'footer': FOOTER, 'sections': sections, 'names': {}}


if __name__ == '__main__':
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(os.path.join(WORK, 'raw'), exist_ok=True)
    json.dump({}, open(os.path.join(WORK, 'icons.json'), 'w'))
    asc = jload('db_ascendancies.json')
    if asc:
        json.dump(asc['trees'], open(os.path.join(WORK, 'ascendancies.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    jobs = [('db_bases.json', bases_model, 'database.html'), ('db_gems.json', gems_model, 'database-gems.html'),
            ('db_ascendancies.json', asc_model, 'database-ascendancies.html')]
    for src, make, out in jobs:
        db = asc if src == 'db_ascendancies.json' else jload(src)
        if not db:
            print('no data yet:', src, '- page not built')
            continue
        mp = os.path.join(WORK, out.replace('.html', '.json'))
        json.dump(make(db), open(mp, 'w', encoding='utf-8'), ensure_ascii=False)
        subprocess.run([sys.executable, os.path.join(B, 'render.py'), mp, os.path.join(WORK, 'icons.json'),
                        os.path.join(WORK, 'raw'), os.path.join(DOCS, out)], check=True)
