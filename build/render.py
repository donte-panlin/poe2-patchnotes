"""Render model + icons into one self-contained, offline HTML file.

usage: python render.py model.json icons.json rawdir out.html
"""
import json, re, sys, html, os, io, base64, hashlib, urllib.request
from datetime import datetime, timezone
from PIL import Image

model = json.load(open(sys.argv[1], encoding='utf-8'))
icons = json.load(open(sys.argv[2], encoding='utf-8'))
RAW, OUT = sys.argv[3], sys.argv[4]
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36'
E = lambda s: html.escape(s or '', quote=True)

# ------------------------------------------------------------ text styling
TAG_SPLIT = re.compile(r'(<[^>]+>)')
PREV_RE = re.compile(r'\((previously|from|was)\b([^()]*(?:\([^()]*\)[^()]*)*)\)', re.I)
NUM_RE = re.compile(r'(?<![\w#&;])([+\-−]?\d[\d,]*(?:\.\d+)?(?:\s?[-–—]\s?[+\-]?\d[\d,]*(?:\.\d+)?)?\s?%?)(?![\w;])')

def on_text(h, fn):
    return ''.join(p if p.startswith('<') else fn(p) for p in TAG_SPLIT.split(h))

def deco(h):
    h = on_text(h, lambda t: PREV_RE.sub(lambda m: '<span class="prev">(' + m.group(1) + m.group(2) + ')</span>', t))
    h = on_text(h, lambda t: NUM_RE.sub(r'<span class="n">\1</span>', t))
    # names aren't values: "Path of Exile 2", "PlayStation 5"
    return re.sub(r'(Exile|Play[Ss]tation) <span class="n">(\d)</span>', r'\1 \2', h)

# ------------------------------------------------------------- icons
def initials(name):
    w = [x for x in re.split(r'[\s\-]+', re.sub(r"[^A-Za-z \-]", '', name)) if x and x.lower() not in ('of', 'the', 'and')]
    return (''.join(x[0] for x in w[:2]) or name[:1]).upper()

def icon(name, kind, size='lg'):
    ic = icons.get(name)
    if ic:
        col = ' g-' + ic['color'] if ic.get('color') else ''
        return '<span class="ic %s %s%s"><img src="%s" alt="" loading="lazy"></span>' % (size, ic['shape'], col, ic['uri'])
    k = kind.lower()
    cls = 'unique' if 'unique' in k else 'support' if 'support' in k else 'skill'
    return '<span class="ic %s ph ph-%s" title="Icon not yet available"><i>%s</i></span>' % (size, cls, E(initials(name)))

def ext_image(src):
    """Embed a news image (shrunk) as a data URI."""
    fn = os.path.join(RAW, hashlib.md5(src.encode()).hexdigest() + '.news')
    if not os.path.exists(fn):
        req = urllib.request.Request(src.replace(' ', '%20'), headers={'User-Agent': UA})
        open(fn, 'wb').write(urllib.request.urlopen(req, timeout=60).read())
    im = Image.open(fn).convert('RGB')
    im.thumbnail((1000, 1000), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, 'WEBP', quality=72, method=6)
    return 'data:image/webp;base64,' + base64.b64encode(buf.getvalue()).decode()

# ------------------------------------------------------------- blocks
def kind_for(section):
    s = section.lower()
    if 'unique' in s: return 'unique'
    if 'support' in s: return 'support'
    return 'skill'

# ---------------------------------------------------- extra data sources
SRC = os.path.dirname(os.path.abspath(sys.argv[1]))
def jload(p, default):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return default
ASCI = jload(os.path.join(SRC, 'ascicons.json'), {})
VERD = {}
for i in range(1, 9):
    VERD.update(jload(os.path.join(SRC, '..', 'classify', 'out%d.json' % i), {}))
print('verdicts loaded', len(VERD))
ASC_KEY = {'Witch Hunter': 'Witchhunter'}
CUR_ASC = [None]   # ascendancy subsection being rendered

def collect(items, acc):
    for it in items:
        v = VERD.get(it.get('id'))
        if v: acc[v] = acc.get(v, 0) + 1
        if it.get('kids'): collect(it['kids'], acc)
    return acc

VLABEL = {'buff': 'BUFF', 'nerf': 'NERF', 'balance': 'BALANCE'}
def verdict_pills(acc):
    b, n = acc.get('buff', 0), acc.get('nerf', 0)
    if not acc:
        return '', ''
    if b and n:
        return ('<span class="vp v-buff">BUFF</span><span class="vp v-nerf">NERF</span>', 'buff nerf')
    if b:
        return '<span class="vp v-buff">BUFF</span>', 'buff'
    if n:
        return '<span class="vp v-nerf">NERF</span>', 'nerf'
    return '<span class="vp v-balance">BALANCE</span>', 'balance'

REQS = jload(os.path.join(SRC, 'reqs.json'), {})
UTIPS = jload(os.path.join(SRC, 'utips.json'), {})          # current (1.0) unique tooltips, poe2db
UOLD = jload(os.path.join(SRC, 'uniques_old.json'), {})     # pre-1.0 uniques, poe2db launch-day snapshot
ASC_OLD = jload(os.path.join(SRC, 'ascendancies_old.json'), {})  # pre-1.0 passives, launch-day snapshot
BASES = jload(os.path.join(SRC, 'bases.json'), {})          # new 1.0 weapon base types
ATTR = {'Str': 'a-str', 'Dex': 'a-dex', 'Int': 'a-int'}

def renamed_to(lines):
    for ln in lines or []:
        m = re.search(r'renamed to ([A-Z][^.<]+?)\.', re.sub(r'<[^>]+>', '', ln.get('html', '')))
        if m:
            return m.group(1).strip()
    return None

def cur_tip(name, lines=None):
    return UTIPS.get(renamed_to(lines) or name) or UTIPS.get(name)

def mnorm(s):
    return re.sub(r'\s+', ' ', s.replace('—', '-').replace('–', '-')).strip().lower()

def tip_box(t, label, other=None, side='now'):
    """An in-game-style item tooltip. Mods missing from `other` are marked as changed."""
    theirs = {mnorm(x) for x in (other or {}).get('implicits', []) + (other or {}).get('explicits', [])} if other else None
    def mods(lst):
        out = []
        for x in lst:
            cls = ''
            if theirs is not None and mnorm(x) not in theirs:
                cls = ' class="d%s" title="%s"' % (side, 'Not on the 1.0 version' if side == 'old' else 'New or changed in 1.0')
            out.append('<div%s>%s</div>' % (cls, deco(E(x)).replace('\n', '<br>')))
        return ''.join(out)
    head = '<div class="tt-lab">%s</div>' % E(label) if label else ''
    props = ''.join('<div class="tt-p">%s</div>' % deco(E(p)) for p in t.get('props', []))
    req = '<div class="tt-r">Requires %s</div>' % deco(E(t['req'])) if t.get('req') else ''
    imp = '<div class="tt-sep"></div><div class="tt-m tt-imp">%s</div>' % mods(t['implicits']) if t.get('implicits') else ''
    exp = '<div class="tt-sep"></div><div class="tt-m">%s</div>' % mods(t['explicits']) if t.get('explicits') else ''
    fl = '<div class="tt-sep"></div><div class="tt-f">%s</div>' % E(t['flavour']) if t.get('flavour') else ''
    return ('<div class="tt">%s<div class="tt-h"><div class="tt-n">%s</div><div class="tt-b">%s</div></div>'
            '<div class="tt-c">%s</div>%s%s%s%s%s</div>'
            % (head, E(t.get('name', '')), E(t.get('base', '')), E(t.get('cls', '')), props, req, imp, exp, fl))

def itip(name, lines=None, changed=False):
    """Expandable full item: current tooltip, plus the pre-1.0 version for changed uniques."""
    now = cur_tip(name, lines)
    if not changed:
        inner = tip_box(now, '') if now else '<p class="tt-none">poe2db hasn\'t published this item\'s details yet. The page fills it in automatically once it does.</p>'
        if now and now.get('partial'):
            inner = ('<p class="tt-none">poe2db only has the base item so far, not this unique\'s modifiers. '
                     'The page fills them in automatically once it does.</p>' + inner)
        return '<details class="itip"><summary>Item details</summary>%s</details>' % inner
    old = UOLD.get(name)
    a = tip_box(dict(old, name=name), 'Before 1.0', now, 'old') if old else '<div class="tt tt-none">No pre-1.0 record: poe2db had no entry for this item before 1.0 (it wasn\'t obtainable).</div>'
    b = tip_box(now, 'Now (1.0)', old, 'new') if now else '<div class="tt tt-none">poe2db hasn\'t published the 1.0 version yet.</div>'
    note = '<div class="tt-key"><span class="dnew">changed / new</span> <span class="dold">removed / old value</span></div>' if (old and now) else ''
    return '<details class="itip"><summary>Full item: before 1.0 vs now</summary>%s<div class="cmp">%s%s</div></details>' % (note, a, b)

def req_html(name, lines=None):
    """Small 'Requires Level 52 · 31 Str · 31 Dex' line for a unique. Uses the current 1.0 tooltip
    when poe2db has it; otherwise poe2db item-page data, with the patch's stated level winning."""
    now = cur_tip(name, lines)
    if now is not None:
        return req_line(now.get('req', '') or 'No requirements')
    rec = REQS.get(name) or {}
    req = rec.get('req', '')
    texts = [re.sub(r'<[^>]+>', '', ln.get('html', '')) for ln in lines or []]
    # older (pre-1.0) poe2db data is wrong once the patch moves the unique to another base
    if req and not rec.get('current') and any('found on the' in t and ' base' in t for t in texts):
        req = ''
    for t in texts:
        m = re.search(r'level requirement of (\d+)', t)
        if m:
            req = re.sub(r'^Level \d+', 'Level ' + m.group(1), req) if req else 'Level ' + m.group(1)
            break
    return req_line(req)

def req_line(req):
    if not req:
        return ''
    parts = []
    for p in req.split(', '):
        m = re.match(r'(\d+) (Str|Dex|Int)$', p)
        parts.append('<span class="%s">%s</span>' % (ATTR[m.group(2)], E(p)) if m else
                     '<span class="a-lvl">%s</span>' % E(p.replace('Level', 'Lv')))
    return '<div class="req">%s</div>' % ' · '.join(parts)

def wiki(name):
    import urllib.parse
    return 'https://www.poe2wiki.net/wiki/' + urllib.parse.quote(name.replace(' ', '_'), safe="_'(),!")

# Standard-league-only notes ("Existing items ...", Divine Orb updates) are dropped.
EXIST_KEY = re.compile(r'existing (?:items?|versions?)|divine orb', re.I)
EXIST_CLAUSE = re.compile(r',\s*(?:and\s+)?(?:this|these changes?) (?:change )?(?:affects|does not affect|do not affect) existing (?:items|versions of this unique)', re.I)
SPLIT = re.compile(r'(?<=[.!?)])\s+(?=[A-Z(<])')

def strip_existing(h):
    h = EXIST_CLAUSE.sub('', h)
    parts = [p for p in SPLIT.split(h) if not EXIST_KEY.search(p)]
    return ' '.join(parts).strip()

def li_html(items):
    out = ['<ul class="bl">']
    for it in items:
        if PAGE == 'patch':
            it = dict(it, html=strip_existing(it['html']))
        if not re.sub(r'<[^>]+>|\s', '', it['html']) and not it.get('kids') and not it.get('name'):
            continue
        lead = ''
        if it.get('name'):
            lead = '%s<b class="inl">%s:</b> ' % (icon(it['name'], 'skill', 'sm'), E(it['name']))
        v = VERD.get(it.get('id'))
        cls = ' class="lv-%s" title="%s"' % (v, VLABEL[v].capitalize()) if v else ''
        out.append('<li%s>' % cls + lead + deco(it['html']))
        if it.get('imgs'):
            figs = []
            for src in it['imgs']:
                try:
                    figs.append('<img src="%s" alt="" loading="lazy">' % ext_image(src))
                except Exception as e:
                    print('  image skipped', src, e)
            out.append('<div class="shots">%s</div>' % ''.join(figs))
        if it.get('kids'):
            out.append(li_html(it['kids']))
        out.append('</li>')
    out.append('</ul>')
    return ''.join(out)

ASC2 = jload(os.path.join(SRC, 'ascendancies.json'), {})
CLASS_OF = {'Knight': 'Duelist', 'Master at Arms': 'Duelist', 'Assassin': 'Shadow', 'Infiltrator': 'Shadow'}

def lines_html(lines):
    return ''.join('<li>%s</li>' % deco(E(s)) for s in lines)

def skill_box(sk):
    """Collapsible official tooltip of a granted skill (poe2db, 1.0 data)."""
    meta = ''.join('<div>%s</div>' % deco(E(m)) for m in sk.get('meta', []))
    tags = '<div class="sk-tags">%s</div>' % E(sk['tags']) if sk.get('tags') else ''
    secs = ''
    many = len([s for s in sk.get('sections', []) if s['stats']]) > 1
    for s in sk.get('sections', []):
        head = '<div class="sk-sec">%s</div>' % E(s['title']) if many and s['title'] else ''
        qual = ('<div class="sk-q">Additional effects from quality:</div><ul class="bl">%s</ul>' % lines_html(s['quality'])
                if s['quality'] else '')
        secs += head + ('<ul class="bl">%s</ul>' % lines_html(s['stats']) if s['stats'] else '') + qual
    ic = '<img class="sk-ic" src="%s" alt="">' % sk['icon'] if sk.get('icon') else ''
    return ('<details class="skbox"><summary>%s<span class="sk-k">%s</span> %s</summary>'
            '<div class="sk-in">%s<div class="sk-meta">%s</div><p class="sk-desc">%s</p>%s</div></details>'
            % (ic, E(sk.get('type') or 'Skill'), E(sk['name']), tags, meta, deco(E(sk.get('desc', ''))), secs))

GEMS = jload(os.path.join(SRC, 'gems.json'), {})  # official gem tooltips (poe2db)

def gem_variants(n):
    """'Armour Break I, II, III' -> each gem; 'Ambush Support' -> 'Ambush' (same rule as enrich.py)."""
    m = re.match(r'^(.*?) ((?:I|II|III|IV|V)(?:(?:,\s*|\s+and\s+|,\s*and\s+)(?:I|II|III|IV|V))+)$', n)
    if m:
        return ['%s %s' % (m.group(1), r) for r in re.findall(r'\b(?:IV|V|III|II|I)\b', m.group(2))]
    if n.endswith(' Support'):
        return [n[:-8]]
    return []

def gem_details(name, lines=None):
    """Expandable official gem tooltip(s), like the unique item details.
    Follows a rename stated in the patch (the tooltip is the 1.0 gem)."""
    if name not in GEMS:
        rn = renamed_to(lines)
        if rn and rn in GEMS:
            return gem_details_one(rn, label=True)
        vs = [v for v in gem_variants(name) if v in GEMS]
        return ''.join(gem_details_one(v, label=len(vs) > 1) for v in vs)
    return gem_details_one(name)

def gem_details_one(name, label=False):
    g = GEMS.get(name)
    if not g:
        return ''
    meta = ''.join('<div>%s</div>' % deco(E(m)) for m in g.get('meta', []))
    secs = ''
    many = len([s for s in g.get('sections', []) if s['stats']]) > 1
    for s in g.get('sections', []):
        head = '<div class="sk-sec">%s</div>' % E(s['title']) if many and s['title'] else ''
        qual = ('<div class="sk-q">Additional effects from quality:</div><ul class="bl">%s</ul>' % lines_html(s['quality'])
                if s['quality'] else '')
        secs += head + ('<ul class="bl">%s</ul>' % lines_html(s['stats']) if s['stats'] else '') + qual
    return ('<details class="itip"><summary>Gem details' + (': ' + E(name) if label else '') + '</summary><div class="gbox">'
            '<div class="gb-h"><span class="sk-k">%s</span> %s</div>%s<div class="sk-meta">%s</div>%s%s</div></details>'
            % (E(g.get('type') or 'Gem'), E(g['name']),
               '<div class="sk-tags">%s</div>' % E(g['tags']) if g.get('tags') else '', meta,
               '<p class="sk-desc">%s</p>' % deco(E(g['desc'])) if g.get('desc') else '', secs))

def asc_svg(a, tid):
    """The ascendancy tree as poe2db/the game draws it: art, connections, framed node icons."""
    vb = ' '.join('%g' % v for v in a['viewBox'])
    defs, syms = [], {}
    for k, f in a['frames'].items():
        defs.append('<symbol id="%s-f-%s" viewBox="0 0 1 1"><image width="1" height="1" preserveAspectRatio="none" href="%s"/></symbol>'
                    % (tid, k, f['uri']))
    for n in a['nodes']:
        if n['icon'] and n['icon'] not in syms:
            syms[n['icon']] = '%s-i%d' % (tid, len(syms))
            defs.append('<symbol id="%s" viewBox="0 0 1 1"><image width="1" height="1" preserveAspectRatio="none" '
                        'style="clip-path:circle(50%%)" href="%s"/></symbol>' % (syms[n['icon']], n['icon']))
    bg = a['bg']
    conns = []
    for c in a['conns']:
        attrs = ' '.join('%s="%s"' % (k, E(v)) for k, v in c['attrs'].items() if k in ('d', 'x1', 'y1', 'x2', 'y2'))
        conns.append('<%s class="%s" %s/>' % (c['tag'], 'cb' if c['black'] else 'cw', attrs))
    nodes = []
    for i, n in enumerate(a['nodes']):
        f = a['frames'][n['frame']]
        icon = ('<use href="#%s" x="%g" y="%g" width="%g" height="%g"/>' % (syms[n['icon']], n['ix'], n['iy'], n['iw'], n['iw'])
                if n['icon'] else '')
        nodes.append('<g class="snd %s" data-n="%d" tabindex="0">%s<use href="#%s-f-%s" x="%g" y="%g" width="%g" height="%g"/>'
                     '<circle class="hl" cx="%g" cy="%g" r="%g"/><title>%s</title></g>'
                     % (n['type'], i, icon, tid, n['frame'], n['fx'], n['fy'], f['w'], f['h'],
                        n['cx'], n['cy'], n['iw'] / 2 + 14, E(n['name'])))
    start = ''
    if a.get('start'):
        sx, sy = a['start']
        start = '<rect class="st2" x="%g" y="%g" width="56" height="56" transform="rotate(45 %g %g)"/>' % (sx - 28, sy - 28, sx, sy)
    return ('<svg class="atree" viewBox="%s" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="%s ascendancy tree">'
            '<defs>%s</defs><image class="bg" x="%g" y="%g" width="%g" height="%g" href="%s"/>'
            '<g class="cn">%s</g>%s<g class="nds">%s</g></svg>'
            % (vb, E(a['name']), ''.join(defs), bg['x'], bg['y'], bg['w'], bg['h'], bg['uri'],
               ''.join(conns), start, ''.join(nodes)))

def asc_tree_html(name):
    tid = 'asc-' + re.sub(r'[^a-z]+', '-', name.lower())
    a = ASC2.get(name)
    if not a:
        return ('<div class="asctree none" id="%s"><div class="ath"><span class="ath-new">NEW ASCENDANCY</span>'
                '<h3>The %s</h3></div><p class="para">No passive tree data for this ascendancy yet.</p></div>' % (tid, E(name)))
    order = sorted(range(len(a['nodes'])), key=lambda i: (round(a['nodes'][i]['cy'] / 120), a['nodes'][i]['cx']))
    cards, chips = [], []
    for i in order:
        n = a['nodes'][i]
        ic = '<span class="ic %s node"><img src="%s" alt=""></span>' % ('lg' if n['type'] == 'notable' else 'sm2', n['icon']) if n['icon'] else ''
        req = ('<div class="areq">Requires %s</div>' % ', '.join(E(r) for r in n['requires'])) if n['requires'] else ''
        if n['type'] != 'notable':
            chips.append('<div class="achip ent-s" data-n="%d">%s<div><b>%s</b>%s<ul class="bl">%s</ul></div></div>'
                         % (i, ic, E(n['name']), req, lines_html(n['stats'])))
            continue
        opts = ''
        if n['options']:
            base = set(n['stats'])  # options repeat the node's own lines; show only what differs
            def opt_text(t):
                return '\n'.join(l for l in t.split('\n') if l not in base)
            opts = '<ol class="opts">%s</ol>' % ''.join(
                '<li>%s%s</li>' % ('<img class="opt-ic" src="%s" alt="">' % o['icon'] if o.get('icon') else '',
                                   deco(E(opt_text(o['text']))).replace('\n', '<br>'))
                for o in n['options'])
        flav = '<p class="flav">%s</p>' % E(n['flavour']) if n.get('flavour') else ''
        sks = ''.join(skill_box(s) for s in n['skills'])
        kws = ''.join('<details class="kw"><summary>Keyword: %s</summary><p>%s</p></details>'
                      % (E(k['name']), deco(E(k['text'])).replace('\n', '<br>')) for k in n['keywords'])
        badge = '<span class="tag t-choice">CHOOSE ONE</span>' if n['options'] else ''
        cards.append('<div class="anode ent-s" data-n="%d">%s<div class="eb"><h4>%s%s</h4>%s<ul class="bl">%s</ul>%s%s%s%s</div></div>'
                     % (i, ic, E(n['name']), badge, req, lines_html(n['stats']), opts, flav, sks, kws))
    small = ('<div class="asmall"><div class="asmall-h">Small passives</div><div class="achips">%s</div></div>' % ''.join(chips)
             if chips else '')
    db = PAGE.startswith('db-')
    return ('<div class="asctree" id="%s"><div class="ath"><span class="ath-new">%s · %s</span><h3>The %s</h3>'
            '<span class="ath-hint">Hover a passive to see where it sits on the tree (tap on mobile). '
            'Paths start at the ◆ marker. %s</span></div>'
            '<div class="atg"><div class="tcol"><div class="tbox">%s<div class="tlabel"></div></div></div>'
            '<div class="acards">%s%s</div></div></div>'
            % (tid, 'ASCENDANCY' if db else 'NEW ASCENDANCY', E(a.get('cls') or CLASS_OF.get(name, '')), E(name),
               'Current game data via poe2db.' if db else 'Official 1.0 data via poe2db.',
               asc_svg(a, tid), ''.join(cards), small))

def asc_portrait(title):
    key = ASC_KEY.get(title, title)
    src = (ASC2.get(key) or {}).get('portrait') or (ASCI.get(key) or {}).get('portrait')
    return '<span class="apor">%s</span>' % ('<img src="%s" alt="">' % src if src else '<i>%s</i>' % E(initials(title)))

def node_now_lines(n):
    """A 1.0 passive's text in the same shape as the saved pre-1.0 text (for comparison)."""
    lines = ['Requires ' + r for r in n['requires']] + list(n['stats'])
    lines += ['Option %d: %s' % (k, o['text'].replace('\n', ' / ')) for k, o in enumerate(n['options'], 1)]
    return lines

def nkey(s):
    return re.sub(r'[^a-z0-9]', '', s.lower().replace('’', "'"))

def asc_resolve(st, name, lines):
    """For a change card, the passives it is about:
    [(passive name, node index or None, pre-1.0 name or None, compare?)]. Resolution order:
    exact name, a rename the patch states, a shortened name matching exactly one node,
    a skill granted by a node, then 'revealed by X'. Only the first three compare passive text."""
    key = ASC_KEY.get(st, st)
    nodes = (ASC2.get(key) or {}).get('nodes', [])
    old = ASC_OLD.get(key) or {}
    oldk = {nkey(k): k for k in old}
    text = ' '.join(re.sub(r'<[^>]+>', '', l.get('html', '')) for l in lines or [])
    parts = re.split(r',\s*(?:and\s+)?|\s+and\s+', name) if (',' in name or ' and ' in name) else [name]
    out = []
    for p in (x.strip() for x in parts):
        idx = next((i for i, n in enumerate(nodes) if nkey(n['name']) == nkey(p)), None)
        cmp_ok = idx is not None
        if idx is None:
            rn = re.search(r'renamed to ["“”]([^"“”]+)["“”]|renamed to ([A-Z][^.]+?)\.', text)
            if rn:
                new = rn.group(1) or rn.group(2)
                idx = next((i for i, n in enumerate(nodes) if nkey(n['name']) == nkey(new)), None)
                cmp_ok = idx is not None
        if idx is None and len(p.split()) >= 2:
            pre = [i for i, n in enumerate(nodes) if nkey(n['name']).startswith(nkey(p))]
            if len(pre) == 1:
                idx, cmp_ok = pre[0], True
        if idx is None:
            sk = [i for i, n in enumerate(nodes) if any(nkey(p).startswith(nkey(s['name'])) for s in n['skills'])]
            if len(sk) == 1:
                idx = sk[0]
        if idx is None:
            rv = re.search(r'revealed by (.+?) (?:now|Ascendancy|Notable|grants|has)\b', text, re.I)
            if rv:
                want = {nkey(rv.group(1)), nkey('the ' + rv.group(1)), nkey(re.sub(r'^the ', '', rv.group(1), flags=re.I))}
                idx = next((i for i, n in enumerate(nodes) if nkey(n['name']) in want), None)
        oname = oldk.get(nkey(p)) or (oldk.get(nkey(nodes[idx]['name'])) if idx is not None and cmp_ok else None)
        out.append((p, idx, oname, cmp_ok or (idx is None and oname is not None)))
    return out

def asc_match(st, name, lines=None):
    """Indices of the 1.0 tree nodes a change card is about."""
    return [i for _, i, _, _ in asc_resolve(st, name, lines) if i is not None]

def asc_compare(st, name, lines=None):
    """Before 1.0 / Now text for the passive(s) a change card names."""
    key = ASC_KEY.get(st, st)
    a, old = ASC2.get(key) or {}, ASC_OLD.get(key)
    res = [r for r in asc_resolve(st, name, lines) if r[3]]
    blocks = []
    for p, idx, oname, _ in res:
        node = a['nodes'][idx] if idx is not None else None
        before = old.get(oname) if (old is not None and oname) else None
        if node is None and before is None:
            continue
        now = node_now_lines(node) if node else None
        if node and node['name'].lower() != p.lower():
            p = '%s (now "%s")' % (p, node['name'])
        parts = res
        def col(lines, other, side, label):
            if lines is None:
                msg = ('Not in the pre-1.0 tree (new in 1.0)' if side == 'old' and old is not None else
                       'No pre-1.0 record for this ascendancy' if side == 'old' else
                       'Not in the 1.0 tree under this name')
                return '<div class="tt"><div class="tt-lab">%s</div><p class="tt-none">%s</p></div>' % (label, msg)
            theirs = {mnorm(x) for x in other} if other is not None else None
            rows = ''.join('<div%s>%s</div>' % (' class="d%s"' % side if theirs is not None and mnorm(x) not in theirs else '',
                                                deco(E(x))) for x in lines) or '<div class="tt-none">(no text)</div>'
            return '<div class="tt"><div class="tt-lab">%s</div><div class="tt-m">%s</div></div>' % (label, rows)
        head = '<div class="cmp-n">%s</div>' % E(p) if (len(parts) > 1 or '(now "' in p) else ''
        blocks.append(head + '<div class="cmp">%s%s</div>' % (col(before, now, 'old', 'Before 1.0'), col(now, before, 'new', 'Now (1.0)')))
    if not blocks:
        return ''
    return ('<details class="itip"><summary>Passive text: before 1.0 vs now</summary>'
            '<div class="tt-key"><span class="dnew">changed / new</span> <span class="dold">removed / old value</span></div>%s</details>'
            % ''.join(blocks))

def bases_table(cls, rows):
    """All base types of a weapon class new in 1.0, sorted by required level."""
    seen, out = set(), []
    is_trap = cls == 'Traps'
    for b in rows:
        key = json.dumps([b['name'], b['props'], b['implicits']], sort_keys=True)
        if key in seen:
            continue  # exact duplicate listing
        seen.add(key)
        p = {k.strip(): v.strip() for k, v in (x.split(':', 1) for x in b['props'] if ':' in x)}
        dmg = [(k.replace(' Damage', ''), v) for k, v in p.items() if k.endswith('Damage')]
        aps = p.get('Attacks per Second', '')
        dps = ''
        try:
            avg = sum((float(a) + float(c)) / 2 for _, v in dmg for a, c in [v.split('-')])
            dps = '%.1f' % (avg * float(aps)) if aps and not is_trap else ''
        except ValueError:
            dps = ''
        dmg_html = '<br>'.join('<span class="dm-%s">%s</span> %s' % (E(k.lower()), E(v), E(k)) for k, v in dmg)
        imp = '<br>'.join(deco(E(x)) for x in b['implicits']) or '<span class="dim">-</span>'
        out.append('<tr class="ent-s"><td class="b-lv">%d</td><td class="b-n"><img src="%s" alt=""><a class="wl" href="%s" target="_blank" rel="noopener">%s</a></td>'
                   '<td>%s</td><td>%s</td><td>%s</td>%s<td>%s</td><td>%s</td></tr>'
                   % (b['level'], b['icon'], wiki(b['name']), E(b['name']), dmg_html, E(p.get('Critical Hit Chance', '')), E(aps),
                      '' if is_trap else '<td>%s</td><td class="b-dps">%s</td>' % (E(p.get('Weapon Range', '')), dps),
                      req_line(b['req'] or 'No requirements'), imp))
    head = ('<tr><th>Lv</th><th>Base type</th><th>Damage</th><th>Crit</th><th>APS</th>%s<th>Requires</th><th>Implicit</th></tr>'
            % ('' if is_trap else '<th>Range</th><th title="Average damage x attacks per second, before any modifiers or quality">Base DPS</th>'))
    return '<div class="btab-wrap"><table class="btab"><thead>%s</thead><tbody>%s</tbody></table></div>' % (head, ''.join(out))

# ------------------------------------------------------------ database pages
DMG_KEYS = ('Physical Damage', 'Fire Damage', 'Cold Damage', 'Lightning Damage', 'Chaos Damage')
COL_LABEL = {'Critical Hit Chance': 'Crit', 'Attacks per Second': 'APS', 'Weapon Range': 'Range',
             'Evasion Rating': 'Evasion', 'Base Movement Speed': 'Move Speed', 'Chance to Block': 'Block'}

def db_table(cls, rows):
    """Every base of one item class: a column per property poe2db shows for that class, sorted by drop level."""
    keys = []
    for b in rows:
        for p in b['props']:
            if ':' in p:
                k = p.split(':', 1)[0].strip()
                if k not in keys:
                    keys.append(k)
    dmg = [k for k in keys if k in DMG_KEYS]
    cols = [k for k in keys if k not in DMG_KEYS]
    dps_on = bool(dmg) and 'Attacks per Second' in keys and cls != 'Traps'
    seen, out = set(), []
    for b in rows:
        key = json.dumps([b['name'], b['props'], b['implicits'], b['req']], sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        p = {k.strip(): v.strip() for k, v in (x.split(':', 1) for x in b['props'] if ':' in x)}
        loose = [x for x in b['props'] if ':' not in x]
        cells = []
        if dmg:
            cells.append('<td>%s</td>' % ('<br>'.join('<span class="dm-%s">%s</span> %s' % (
                E(k.split()[0].lower()), E(p[k]), E(k.replace(' Damage', ''))) for k in dmg if k in p) or '<span class="dim">-</span>'))
        for k in cols:
            cells.append('<td>%s</td>' % (deco(E(p[k])) if k in p else '<span class="dim">-</span>'))
        if dps_on:
            dps = ''
            try:
                avg = sum((float(a) + float(c)) / 2 for k in dmg if k in p for a, c in [p[k].split('-')])
                dps = '%.1f' % (avg * float(p['Attacks per Second']))
            except (ValueError, KeyError):
                dps = ''
            cells.append('<td class="b-dps">%s</td>' % dps)
        imp = '<br>'.join(deco(E(x)).replace('\n', '<br>') for x in b['implicits']) or '<span class="dim">-</span>'
        extra = ''.join('<div class="b-x">%s</div>' % deco(E(x)) for x in loose)
        lv = b['drop'] if b.get('drop') is not None else (b.get('level') or 1)
        out.append('<tr class="ent-s"><td class="b-lv">%d</td><td class="b-n"><img src="%s" alt="" loading="lazy">'
                   '<a class="wl" href="%s" target="_blank" rel="noopener">%s</a>%s</td>%s<td>%s</td><td>%s</td></tr>'
                   % (lv, b['icon'], wiki(b['name']), E(b['name']), extra, ''.join(cells),
                      req_line(b['req']) if b['req'] else '<span class="dim">None</span>', imp))
    head = ('<tr><th title="Drop level: the item level this base starts dropping at (poe2db)">Lv</th><th>Base type</th>%s%s%s'
            '<th>Requires</th><th>Implicit</th></tr>'
            % ('<th>Damage</th>' if dmg else '', ''.join('<th title="%s">%s</th>' % (E(k), E(COL_LABEL.get(k, k))) for k in cols),
               '<th title="Average damage x attacks per second, before any modifiers, runes or quality">Base DPS</th>' if dps_on else ''))
    return '<div class="btab-wrap"><table class="btab"><thead>%s</thead><tbody>%s</tbody></table></div>' % (head, ''.join(out))

GEM_ATTR = (('Str', 'a-str'), ('Dex', 'a-dex'), ('Int', 'a-int'))

def db_gem(g):
    """One gem: a compact row (icon, name, type, tags, tier) that opens into its full official tooltip."""
    t = g.get('tip') or {}
    meta = t.get('meta', [])
    tier = next((re.match(r'Tier: (\d+)', m).group(1) for m in meta if re.match(r'Tier: \d+', m)), '')
    req = ' '.join(m for m in meta if m.startswith(('Requires', 'Support Requirements')))
    attrs = ''.join('<i class="ga %s">%s</i>' % (c, a) for a, c in GEM_ATTR if re.search(r'\b%s\b' % a, req))
    secs = ''
    many = len([s for s in t.get('sections', []) if s['stats'] or s.get('props')]) > 1
    for s in t.get('sections', []):
        head = '<div class="sk-sec">%s</div>' % E(s['title']) if many and s['title'] else ''
        props = ''.join('<div>%s</div>' % deco(E(x)) for x in s.get('props', []))
        props = '<div class="sk-meta">%s</div>' % props if props else ''
        qual = ('<div class="sk-q">Additional effects from quality:</div><ul class="bl">%s</ul>' % lines_html(s['quality'])
                if s['quality'] else '')
        secs += head + props + ('<ul class="bl">%s</ul>' % lines_html(s['stats']) if s['stats'] else '') + qual
    body = ('<div class="sk-meta">%s</div>%s%s' % (''.join('<div>%s</div>' % deco(E(m)) for m in meta),
            '<p class="sk-desc">%s</p>' % deco(E(t['desc'])) if t.get('desc') else '', secs)) if t else \
           '<p class="uprev">poe2db has no tooltip for this gem yet.</p>'
    return ('<details class="gem ent-s"><summary><img src="%s" alt="" loading="lazy"><span class="gm">'
            '<b>%s</b><span class="gt">%s%s</span></span><span class="gr">%s%s</span></summary>'
            '<div class="gin"><a class="wl" href="%s" target="_blank" rel="noopener">Open %s on poe2wiki ↗</a>%s</div></details>'
            % (g.get('icon') or '', E(g['name']), E(t.get('type') or ''), (' · ' + E(t['tags'])) if t.get('tags') else '',
               attrs, '<i class="gtier">T%s</i>' % tier if tier else '', wiki(g['name']), E(g['name']), body))

def render_blocks(blocks, section):
    out = []
    for b in blocks:
        t = b['t']
        if t == 'p':
            out.append('<p class="para">%s</p>' % deco(b['html']))
        elif t == 'img':
            try:
                out.append('<figure class="shot"><img src="%s" alt="" loading="lazy"></figure>' % ext_image(b['src']))
            except Exception as e:
                print('  image skipped', b['src'], e)
        elif t == 'imgs' and any(k in ''.join(b['srcs']) for k in ('Knight', 'Assassin', 'Infiltrator', 'Master')):
            pass  # replaced by the interactive tree
        elif t == 'imgs':
            figs = []
            for src in b['srcs']:
                try:
                    figs.append('<img src="%s" alt="Ascendancy preview" loading="lazy" title="Click to enlarge">' % ext_image(src))
                except Exception as e:
                    print('  image skipped', src, e)
            out.append('<figure class="shot shots">%s</figure>' % ''.join(figs))
        elif t == 'ul':
            out.append('<div class="general">%s</div>' % li_html(b['items']))
        elif t == 'new':
            cards = []
            for it in b['items']:
                kind = it['kind']
                uniq = 'unique' in kind.lower()
                label = it.get('label') or re.sub(r'\bitem\b', '', kind, flags=re.I).strip()
                g = GEMS.get(it['name'])
                typ = label + (' · ' + g['tags'] if g and g.get('tags') else '')
                extra = '<div class="uprev">%s</div>' % E(it['extra']) if it.get('extra') else ''
                det = itip(it['name']) if uniq else (gem_details(it['name']) or
                      '<div class="uprev">poe2db hasn\'t published this gem\'s details yet.</div>')
                cards.append('<div class="ucard ent-s"><a class="icl" href="%s" target="_blank" rel="noopener" title="Open on poe2wiki">%s</a>'
                             '<div class="eb"><h4><a class="wl" href="%s" target="_blank" rel="noopener">%s</a><span class="tag t-new">NEW</span></h4>'
                             '<div class="utype">%s</div>%s%s%s</div></div>'
                             % (wiki(it['name']), icon(it['name'], kind, 'lg'), wiki(it['name']), E(it['name']),
                                E(typ), req_html(it['name']) if uniq else '', extra, det))
            out.append('<div class="ugrid">%s</div>' % ''.join(cards))
        elif t == 'ent':
            kind = 'unique' if b.get('kind') == 'unique' else kind_for(section)
            tag = '<span class="tag t-%s">%s</span>' % (b['tag'].lower(), b['tag']) if b.get('tag') else ''
            pills, vcls = verdict_pills(collect(b['lines'], {}))
            for k in vcls.split():
                if k in ('buff', 'nerf'): stats['v_' + k] += 1
            body = li_html(b['lines'])
            ic, dn, extra = None, '', ''
            if CUR_ASC[0]:
                st = CUR_ASC[0]
                idx = asc_match(st, b['name'], b['lines'])
                a = ASC2.get(ASC_KEY.get(st, st)) or {}
                if idx:
                    dn = ' data-n="%s"' % ','.join(map(str, idx))
                    n0 = a['nodes'][idx[0]]
                    if n0.get('icon'):
                        ic = '<span class="ic lg node"><img src="%s" alt=""></span>' % n0['icon']
                if ic is None:
                    pas = ASCI.get(ASC_KEY.get(st, st), {}).get('passives', {})
                    if b['name'] in pas and b['name'] not in icons:
                        ic = '<span class="ic lg pas"><img src="%s" alt="" loading="lazy"></span>' % pas[b['name']]
                extra = asc_compare(st, b['name'], b['lines'])
            if ic is None:
                ic = icon(b['name'], 'skill' if b.get('kind') == 'asc' else kind, 'lg')
            if kind == 'unique':
                extra = itip(b['name'], b['lines'], changed=True)
            else:
                extra += gem_details(b['name'], b['lines'])
            href = wiki(b['name'])
            out.append('<div class="ent ent-s" data-v="%s"%s><a class="icl" href="%s" target="_blank" rel="noopener" title="Open %s on poe2wiki">%s</a>'
                       '<div class="eb"><h4><a class="wl" href="%s" target="_blank" rel="noopener">%s</a></h4>%s%s%s</div></div>'
                       % (vcls, dn, href, E(b['name']), ic, href, E(b['name']),
                          req_html(b['name'], b['lines']) if kind == 'unique' else '', body, extra))
        elif t == 'grp':
            out.append('<div class="grp"><h4 class="tg-h gh">%s <span class="gc">%d</span></h4><div class="gb">%s</div></div>'
                       % (E(b['title']), b.get('count', 0), render_blocks(b['blocks'], section)))
        elif t == 'ulist':
            cards = []
            for it in b['items']:
                now = cur_tip(it['name'])
                typ = (now['base'] + ' · ' if now and now.get('base') else '') + (it.get('label') or 'Unique')
                extra = '<div class="uprev">%s</div>' % E(it['extra']) if it.get('extra') else ''
                tg = it.get('tag', ('NEW', 't-new'))
                tg = '<span class="tag %s">%s</span>' % (tg[1], E(tg[0])) if tg else ''
                cards.append('<div class="ucard ent-s"><a class="icl" href="%s" target="_blank" rel="noopener" title="Open on poe2wiki">%s</a>'
                             '<div class="eb"><h4><a class="wl" href="%s" target="_blank" rel="noopener">%s</a>%s</h4>'
                             '<div class="utype">%s</div>%s%s%s</div></div>'
                             % (wiki(it['name']), icon(it['name'], 'unique', 'lg'), wiki(it['name']), E(it['name']), tg,
                                E(typ), req_html(it['name']), extra, itip(it['name'])))
            out.append('<div class="ugrid">%s</div>' % ''.join(cards))
        elif t == 'chips':
            out.append('<ul class="chips">%s</ul>' % ''.join('<li class="ent-s">%s</li>' % E(x) for x in b['items']))
        elif t == 'refs':
            # current (1.0) versions of the gems a section talks about, for comparison with the planned changes
            cards = []
            for name in b['gems']:
                g = GEMS.get(name) or {}
                typ = (g.get('type') or 'Gem') + (' · ' + g['tags'] if g.get('tags') else '')
                said = (b.get('said') or {}).get(name)
                said = '<div class="uprev">Called "%s" in GGG\'s post</div>' % E(said) if said else ''
                cards.append('<div class="ucard ent-s"><a class="icl" href="%s" target="_blank" rel="noopener" title="Open on poe2wiki">%s</a>'
                             '<div class="eb"><h4><a class="wl" href="%s" target="_blank" rel="noopener">%s</a><span class="tag t-cur">LIVE NOW</span></h4>'
                             '<div class="utype">%s</div>%s%s</div></div>'
                             % (wiki(name), icon(name, 'support' if 'Support' in typ else 'skill', 'lg'), wiki(name), E(name),
                                E(typ), said, gem_details_one(name)))
            out.append('<div class="refs-h">%s</div><div class="ugrid">%s</div>' % (E(b['title']), ''.join(cards)))
        elif t == 'bases':
            out.append(bases_table(b['cls'], b['rows']))
        elif t == 'dbbases':
            out.append(db_table(b['cls'], b['rows']))
        elif t == 'dbgems':
            out.append('<div class="gems">%s</div>' % ''.join(db_gem(g) for g in b['gems']))
        elif t == 'ascnew':
            out.append(asc_tree_html(b['name']))
        elif t == 'spoiler':
            out.append('<details class="spoiler"><summary>Show updates</summary>%s</details>'
                       % render_blocks(b['blocks'], section))
    return ''.join(out)

def slugify(s):
    s = re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')
    return ('s-' + s) if s[:1].isdigit() else s

# ------------------------------------------------ uniques grouped by slot
SLOTS = jload(os.path.join(SRC, 'slots.json'), {})
SLOT_FIX = {'blueflamebracers': 'Gloves'}
WEAPONS = {'Two Hand Swords', 'One Hand Swords', 'Two Hand Maces', 'One Hand Maces', 'Two Hand Axes', 'One Hand Axes',
           'Quarterstaves', 'Crossbows', 'Bows', 'Wands', 'Staves', 'Sceptres', 'Spears', 'Talismans', 'Daggers',
           'Claws', 'Flails', 'Traps'}
GROUPS = ['Weapons', 'Off-hands', 'Helmets', 'Body Armours', 'Gloves', 'Boots', 'Belts', 'Amulets', 'Rings', 'Jewels',
          'Flasks & Charms', 'Other', 'Slot not known yet']
SINGULAR = {'Staves': 'Staff', 'Quarterstaves': 'Quarterstaff', 'Foci': 'Focus', 'Gloves': 'Gloves', 'Boots': 'Boots',
            'Body Armours': 'Body Armour'}
BASE_KW = [(r'Belt|Sash|Girdle', 'Belts'), (r'Shoes|Boots|Greaves|Sandals|Slippers|Treads', 'Boots'),
           (r'Wraps|Gloves|Gauntlets|Mitts|Bracers|Bracelets', 'Gloves'),
           (r'Platemail|Armour|Jacket|Vest|Coat|Robe|Garb|Raiment|Cuirass|Mail|Plate|Tunic', 'Body Armours'),
           (r'Hood|Helm|Cap|Crown|Circlet|Mask|Greathelm', 'Helmets')]

def unorm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower().replace('’', "'"))

KNOWN_CLS = WEAPONS | {'Body Armours', 'Helmets', 'Gloves', 'Boots', 'Belts', 'Amulets', 'Rings', 'Shields', 'Bucklers',
                       'Foci', 'Quivers', 'Jewels', 'Charms', 'Life Flasks', 'Mana Flasks', 'Relics', 'Tablet'}

def canon_cls(s):
    """'Ezomyte Body Armours' / 'Kalguuran Crest Shields' / 'Socketless Boots' -> the item class."""
    for k in sorted(KNOWN_CLS, key=len, reverse=True):
        if s == k or s.endswith(' ' + k):
            return k
    return s

def slot_cls(name, lines=None):
    # the current 1.0 tooltip (poe2db) is authoritative
    now = cur_tip(name, lines)
    if now and now.get('cls'):
        return canon_cls(now['cls'])
    # otherwise: patch text moving the unique to another base wins
    for ln in lines or []:
        m = re.search(r'found on the ([A-Z][\w\' ]+?) base', re.sub(r'<[^>]+>', '', ln.get('html', '')))
        if m:
            for pat, cl in BASE_KW:
                if re.search(pat, m.group(1)):
                    return cl
    k = unorm(name)
    for cand in (k, 'the' + k, k[3:] if k.startswith('the') else None, k.replace('s', '', 1) if "'s" in name else None):
        if cand and cand in SLOTS:
            return SLOTS[cand]['cls']
    if "'s " in name:
        alt = unorm(name.replace("'s ", ' '))
        if alt in SLOTS: return SLOTS[alt]['cls']
    return SLOT_FIX.get(k)

def group_of(cls):
    if not cls: return 'Slot not known yet'
    if cls in WEAPONS: return 'Weapons'
    if cls in ('Shields', 'Bucklers', 'Foci', 'Quivers'): return 'Off-hands'
    if cls in ('Charms', 'Life Flasks', 'Mana Flasks'): return 'Flasks & Charms'
    if cls in GROUPS: return cls
    return 'Other'

def singular(cls):
    if not cls: return 'Unique'
    return SINGULAR.get(cls, cls[:-1] if cls.endswith('s') else cls)

PAGE = model.get('page', 'patch')   # 'patch' (index.html) or 'working' (working-on.html)
for s in model['sections']:
    if PAGE != 'patch' or s['title'].replace('**', '') != 'Unique Items':
        continue
    intro, new_g, chg_g, other = [], {}, {}, []
    for b in s['blocks']:
        if b['t'] == 'p':
            intro.append(b)
        elif b['t'] == 'new':
            for it in b['items']:
                cl = slot_cls(it['name'])
                it['label'] = singular(cl)
                new_g.setdefault(group_of(cl), {}).setdefault(cl or '', []).append(it)
        elif b['t'] == 'ent':
            cl = slot_cls(b['name'], b['lines'])
            chg_g.setdefault(group_of(cl), {}).setdefault(cl or '', []).append(b)
        else:
            other.append(b)
    MIXED = ('Weapons', 'Off-hands', 'Flasks & Charms', 'Other')  # groups that hold several base types

    def grouped(g, by_cls, make):
        if g in MIXED:
            return [{'t': 'grp', 'title': cl or 'Unknown type', 'count': len(items), 'blocks': make(items)}
                    for cl, items in sorted(by_cls.items())]
        return make([x for items in by_cls.values() for x in items])
    subs = []
    for g in GROUPS:
        if g in new_g:
            subs.append({'title': 'New Uniques · ' + g, 'blocks': grouped(
                g, new_g[g], lambda items: [{'t': 'ulist', 'items': sorted(items, key=lambda i: i['name'])}])})
    for g in GROUPS:
        if g in chg_g:
            subs.append({'title': 'Changed Uniques · ' + g, 'blocks': grouped(
                g, chg_g[g], lambda items: sorted(items, key=lambda b: b['name']))})
    if other:
        subs.append({'title': 'Other Unique Notes', 'blocks': other})
    s['blocks'], s['subs'] = intro, subs + s['subs']
    print('uniques new:', {g: sum(len(x) for x in v.values()) for g, v in new_g.items()},
          'changed:', {g: sum(len(x) for x in v.values()) for g, v in chg_g.items()})

# ------------- new classes: skill gems and base types get their own titles (not under the ascendancy trees)
# Groups follow the gems' official tags (poe2db): a gem is only called a Sword / Trap skill if tagged so.
CLASS_GEM_GROUP = {'The Duelist': ('Sword Skills', lambda g: 'Sword' in g.get('tags', '').split(', ')),
                   'The Shadow': ('Trap Skills', lambda g: g.get('type') == 'Trap' or 'Trap' in g.get('tags', '').split(', '))}
for s in model['sections'] if PAGE == 'patch' else []:
    m = re.match(r'New Class: (.+)$', s['title'].replace('**', ''))
    if not m or m.group(1) not in CLASS_GEM_GROUP:
        continue
    blocks = s['blocks']
    last_tree = max((i for i, b in enumerate(blocks) if b['t'] in ('ascnew', 'imgs')), default=-1)
    tail = blocks[last_tree + 1:]
    news = [b for b in tail if b['t'] == 'new']
    rest = [b for b in tail if b['t'] != 'new']
    if not news:
        continue
    label, is_key = CLASS_GEM_GROUP[m.group(1)]
    items = [it for b in news for it in b['items']]
    key = [it for it in items if is_key(GEMS.get(it['name']) or {})]
    other = [it for it in items if it not in key]
    grps = [{'t': 'grp', 'title': label, 'count': len(key), 'blocks': [{'t': 'new', 'items': key}]}] if key else []
    if other:
        grps.append({'t': 'grp', 'title': 'Other Skills' if key else 'Skills', 'count': len(other),
                     'blocks': [{'t': 'new', 'items': other}]})
    subs = []
    if rest:
        subs.append({'title': 'New Base Types', 'blocks': rest + [{'t': 'p', 'html':
                     'Every new base type, sorted by level, is in <a href="#new-weapon-base-types">New Weapon Base Types</a>.'}]})
    subs.append({'title': 'New Skill Gems', 'blocks': grps})
    s['blocks'], s['subs'] = blocks[:last_tree + 1], subs + s['subs']
    print('class gems', m.group(1), {g['title']: g['count'] for g in grps})

# ------------------------------------------- new weapon base types section
if BASES and PAGE == 'patch':
    pos =next((i for i, s in enumerate(model['sections']) if s['title'].replace('**', '') == 'New Class: The Shadow'), None)
    sec = {'title': 'New Weapon Base Types', 'blocks': [{'t': 'p', 'html':
           'Every base type of the weapon classes added in 1.0, sorted by the level you need to equip it, '
           'so you can plan weapon upgrades while levelling. Data: poe2db (official 1.0 item data). '
           '<b>Base DPS</b> = average damage x attacks per second, before any modifiers, runes or quality. '
           'Traps don\'t attack directly; their damage is used by Trap skills. '
           'Only bases that drop normally are listed: bases that exist only for a unique item, Runeforged / Runemastered '
           'versions and skill-made blades are left out.'}],
           'subs': [{'title': cls, 'blocks': [{'t': 'bases', 'cls': cls, 'rows': rows}]} for cls, rows in BASES.items()]}
    model['sections'].insert(pos + 1 if pos is not None else len(model['sections']), sec)

COLLAPSE = ('Bug Fixes',)
nav, body = [], []
stats = {'new_skill': 0, 'new_unique': 0, 'new_support': 0, 'cards': 0, 'lines': 0, 'v_buff': 0, 'v_nerf': 0}

def count(blocks):
    for b in blocks:
        if b['t'] in ('new', 'ulist'):
            for it in b['items']:
                k = it['kind'].lower()
                key = 'new_unique' if 'unique' in k else 'new_support' if 'support' in k else 'new_skill'
                stats[key] += 1
        elif b['t'] == 'ent':
            stats['cards'] += 1
        elif b['t'] == 'grp':
            count(b['blocks'])

for s in model['sections']:
    title = s['title'].replace('**', '')
    sid = slugify(title)
    count(s['blocks'])
    for sub in s['subs']:
        count(sub['blocks'])
    navsubs = []
    for b in s['blocks']:
        if b['t'] == 'ascnew':
            navsubs.append(('asc-' + re.sub(r'[^a-z]+', '-', b['name'].lower()), 'The ' + b['name']))
    parts = [render_blocks(s['blocks'], title)]
    for sub in s['subs']:
        st = sub['title'].replace('Bug Fixes — ', '').replace('Bug Fixes - ', '')
        if st.lower().startswith('updated patch notes'):
            st = 'Updated Patch Notes'
        subid = sid + '--' + slugify(st)
        navsubs.append((subid, st))
        CUR_ASC[0] = st if title == 'Ascendancy Changes' else None
        inner = render_blocks(sub['blocks'], title + ' ' + st)
        CUR_ASC[0] = None
        if title == 'Ascendancy Changes':
            key = ASC_KEY.get(st, st)
            a = ASC2.get(key)
            if a:
                tid = 'achg-' + slugify(st)
                inner = ('<div class="asctree achg" id="%s"><div class="ath-hint2">Hover a change to see that passive on the '
                         '1.0 tree; hover any node for its name. Paths start at the ◆ marker.</div>'
                         '<div class="atg"><div class="tcol"><div class="tbox">%s<div class="tlabel"></div></div></div>'
                         '<div class="acards">%s</div></div></div>' % (tid, asc_svg(a, tid), inner))
            parts.append('<div class="sub asub" id="%s"><h3 class="tg-h ahero">%s<span>%s</span></h3><div class="subb">%s</div></div>'
                         % (subid, asc_portrait(st), E(st), inner))
        else:
            closed = ' closed' if title in COLLAPSE else ''
            parts.append('<div class="sub%s" id="%s"><h3 class="tg-h">%s</h3><div class="subb">%s</div></div>'
                         % (closed, subid, E(st), inner))
    nav.append('<div class="tg"><a class="ts" href="#%s">%s</a>%s</div>'
               % (sid, E(title), ''.join('<a class="tsub" href="#%s">%s</a>' % (i, E(t)) for i, t in navsubs)))
    body.append('<section id="%s" class="sec%s"><h2 class="tg-h"><span>%s</span></h2><div class="sb">%s</div></section>'
                % (sid, ' closed' if s.get('closed') else '', E(title), ''.join(parts)))

title = model['title'].replace('**', '')
date = datetime.fromisoformat(model['date']).strftime('%d %B %Y').lstrip('0')
intro = ''.join('<p>%s</p>' % deco(p) for p in model['intro'])
if model.get('intro_img'):
    try:
        intro = '<img class="hero-img" src="%s" alt="">' % ext_image(model['intro_img']) + intro
    except Exception as e:
        print('  banner skipped', e)
def stat(v, label, color=''):
    return '<div class="stat"><b%s>%s</b><span>%s</span></div>' % (' style="color:%s"' % color if color else '', v, E(label))
PAGES = [('index.html', 'Patch Notes', 'patch'), ('working-on.html', 'What GGG Is Working On', 'working')]
DBTABS = [('database.html', 'Base Items', 'db-bases'), ('database-gems.html', 'Gems', 'db-gems'),
          ('database-ascendancies.html', 'Ascendancies', 'db-asc')]
DB = PAGE.startswith('db-')
pages = ''.join('<a href="%s"%s>%s</a>' % (h, ' class="on"' if k == PAGE else '', E(l)) for h, l, k in PAGES)
# the Database sits apart, on the right; on its own pages its tabs (Base Items / Gems / Ascendancies) show below
pages += '<span class="pg-sp"></span><a class="pgdb%s" href="database.html">🗄 Database</a>' % (' on' if DB else '')
if DB:
    pages += '<div class="dbtabs">%s</div>' % ''.join('<a href="%s"%s>%s</a>' % (h, ' class="on"' if k == PAGE else '', E(l))
                                                      for h, l, k in DBTABS)

if PAGE == 'patch':
    m = re.match(r'Content Update ([\d.]+[a-z]?)\s*[—-]\s*(.*)', title)
    ver, sub_title = (m.group(1), m.group(2)) if m else (title, '')
    fill = {
        'TITLE': 'PoE2 %s Patch Notes — the readable edition' % E(ver), 'KICKER': 'Content Update', 'VER': E(ver),
        'SUBTITLE': E(sub_title),
        'STATS': stat(stats['new_skill'], 'New skills') + stat(stats['new_support'], 'New supports') +
                 stat(stats['new_unique'], 'New uniques') + stat(stats['cards'], 'Changed things') +
                 stat(stats['v_buff'], 'Buffed', '#8ef59b') + stat(stats['v_nerf'], 'Nerfed', '#ff9a8f'),
        'LEGEND': '<b style="color:#52d466">▲ buff</b> · <b style="color:#ff5a4a">▼ nerf</b> · <b style="color:#8a949e">◆ balance</b> '
                  '(rework, rename, unclear or mixed). The arrows are an unofficial at-a-glance read of each line, not GGG\'s wording. '
                  'Notes about updating Standard-league items (Divine Orb / "existing items") are left out. '
                  'Click any icon or name to open it on poe2wiki.',
        'FILTERS': '<div class="vf" id="vf"><button data-f="" class="on">ALL</button><button data-f="buff">▲ BUFFS</button>'
                   '<button data-f="nerf">▼ NERFS</button></div>',
        'FOOTER': 'Unofficial re-layout of the official Path of Exile 2 patch notes (pathofexile2.com/community/post/683). '
                  'Icons from poe2db.tw. Content © Grinding Gear Games. Icons marked with letters are new in this patch and had no public art yet.',
    }
elif DB:
    fill = {
        'TITLE': 'PoE2 Database — %s' % E(title), 'KICKER': 'Database', 'VER': E(title),
        'SUBTITLE': E(model.get('subtitle', '')),
        'STATS': ''.join(stat(v, l) for l, v in model['stats']),
        'LEGEND': model['legend'], 'FILTERS': '', 'FOOTER': model['footer'],
    }
else:
    fill = {
        'TITLE': 'PoE2 — What GGG Is Working On', 'KICKER': 'Developer Update', 'VER': 'Working On',
        'SUBTITLE': E(title),
        'STATS': ''.join(stat(v, l) for l, v in model['stats']),
        'LEGEND': model['legend'], 'FILTERS': '', 'FOOTER': model['footer'],
    }
fill['BARLINK'] = ('<a class="pglink" href="working-on.html" title="Planned changes GGG announced (not live yet)">🛠 '
                   '<span class="full">What GGG Is Working On</span><span class="short">Working On</span> ›</a>'
                   if PAGE == 'patch' else
                   '<a class="pglink" href="index.html" title="The official patch notes">📜 '
                   '<span class="full">Patch Notes</span><span class="short">Patch Notes</span> ›</a>')
fill.update({'PAGES': pages, 'DATE': E(date), 'INTRO': intro, 'NAV': ''.join(nav), 'BODY': ''.join(body),
             'UPDATED': datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M UTC').lstrip('0')})
tpl = open(os.path.join(os.path.dirname(__file__), 'template.html'), encoding='utf-8').read()
if PAGE != 'patch':
    tpl = tpl.replace('<div class="ver">', '<div class="ver word">', 1)
    tpl = tpl.replace('No changes match that search.', 'Nothing matches that search.')
if DB:
    tpl = tpl.replace('placeholder="Search skill, item, keyword…"', 'placeholder="%s"' % E(model.get('search', 'Search…')), 1)
    tpl = tpl.replace('page rebuilt', 'data from poe2db · page rebuilt', 1)
page = re.sub(r'\{\{([A-Z_]+)\}\}', lambda m: fill[m.group(1)], tpl)
# Images used more than once are stored once; a small script fills the copies in on load
# (before the page's main script, so search's saved copies of cards include them).
import collections
IMG_RE = re.compile(r'(<img[^>]*?) src="(data:image/[^"]+)"|(<image[^>]*?) href="(data:image/[^"]+)"')
cnt = collections.Counter(m.group(2) or m.group(4) for m in IMG_RE.finditer(page))
dup = {u: i for i, u in enumerate(u for u, c in cnt.items() if c > 1)}
def _swap(m):
    tag, uri = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    return '%s data-u="%d"' % (tag, dup[uri]) if uri in dup else m.group(0)
page = IMG_RE.sub(_swap, page)
filler = ('<script>(function(){var U=%s;var a=document.querySelectorAll("[data-u]");'
          'for(var i=0;i<a.length;i++){var e=a[i],u=U[+e.getAttribute("data-u")];'
          'if(e.tagName==="IMG")e.src=u;else e.setAttribute("href",u);}})();</script>\n'
          % json.dumps([u for u, _ in sorted(dup.items(), key=lambda kv: kv[1])]))
page = page.replace('<script>\n(function(){', filler + '<script>\n(function(){', 1)
open(OUT, 'w', encoding='utf-8').write(page)
print('wrote', OUT, len(page.encode()), 'bytes', stats)
