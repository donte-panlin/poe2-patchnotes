"""Turn GGG's "What We Are Working On" news posts into a page model for render.py.

usage: python working.py posts.json srcdir model_out.json

posts.json : the announcement posts (newest first) whose title says "What We Are Working On"
srcdir     : the patch build's work/src (gems.json, utips.json, icons.json) for icons and gem details

The newest post is the page. Older ones (if GGG posts more) follow as collapsed sections.
Text is GGG's own; it is only split one sentence per line and known gem / unique names are linked.
"""
import html, json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime

posts = json.load(open(sys.argv[1], encoding='utf-8'))

def plain(n):
    if n.get('type') == 'text':
        return n['text']
    return ''.join(plain(x) for x in n.get('content') or [])

# GGG's wording in these posts -> the gem's actual 1.0 name on poe2db (confirmed by hand, not guessed)
# The optional third value is a pattern the following text must match (e.g. "Shrapnel" alone is also a
# passive notable; GGG means Shrapnel Trap only in "Shrapnel + X Trap combo").
ALIASES = {
    'Multiple Traps': ('Multitrap', 'Support', None),                  # "Multiple Traps Support Gem"
    'Summon Raging Spirits': ('Summon Raging Spirit', 'Skill', None),  # poe2db.tw/us/Summon_Raging_Spirit
    'Ice Trap': ('Freezing Trap', 'Skill', None),
    'Poison Traps': ('Poison Trap', 'Skill', None),
    'Shrapnel': ('Shrapnel Trap', 'Skill', r'\s*\+'),
    'Fire': ('Fire Trap', 'Skill', r'\s*\+\s*\w+ [Tt]rap'),           # "Fire + Concussive trap combo"
    'Concussive trap': ('Concussive Trap', 'Skill', None),
    'Poison trap': ('Poison Trap', 'Skill', None),
}

if sys.argv[2] == '--names':
    # Names worth looking up on poe2db before rendering (enrich.py runs on them with the patch's own names):
    # name-only bullet lists under a "Unique" heading, and "X Support Gem" mentions.
    found = {}
    for p in posts:
        head = ''
        for n in p['content']['content']:
            if n.get('type') == 'heading':
                head = plain(n)
            elif n.get('type') == 'bulletList' and 'unique' in head.lower():
                for li in n.get('content') or []:
                    t = plain(li).strip()
                    if t and len(t) <= 40 and len(t.split()) <= 5 and not re.search(r'[.:;!?]', t):
                        found[t] = 'Unique item'
            for m in re.finditer(r"\b((?:[A-Z][\w']*\s){1,4})Support Gem\b", plain(n)):
                nm = m.group(1).strip()
                if nm.split()[0] not in ('New', 'The', 'A', 'This') and nm not in ALIASES:
                    found[nm] = 'Support'
            for said, (real, kind, after) in ALIASES.items():
                if re.search(r'(?<![\w\'])%s(?![\w\'])%s' % (re.escape(said), '(?=%s)' % after if after else ''), plain(n)):
                    found[real] = kind
    # every gem poe2db lists that the posts name (so gems the patch notes never mention still get details)
    text = ' '.join(plain(p['content']) for p in posts).replace(' ', ' ')
    for pg, kind in (('Skill_Gems', 'Skill'), ('Support_Gems', 'Support'), ('Spirit_Gems', 'Skill')):
        try:
            req = urllib.request.Request('https://poe2db.tw/us/' + pg, headers={'User-Agent': 'Mozilla/5.0 (compatible; poe2-patchnotes-fan-page/1.0)'})
            c = urllib.request.urlopen(req, timeout=60).read().decode('utf-8')
        except Exception as e:
            sys.stderr.write('gem list %s unavailable: %s\n' % (pg, e))
            continue
        for nm in set(re.findall(r'<a class="(?:gemitem|GemItem|gem_\w+)"[^>]*>([^<]+)</a>', c)):
            nm = html.unescape(nm).strip()
            if nm and re.search(r"(?<![\w'])%s(?![\w'])" % re.escape(nm), text):
                found.setdefault(nm, kind)
    print(json.dumps(found, ensure_ascii=False))
    sys.exit(0)

SRC, OUT = sys.argv[2], sys.argv[3]

def jload(name):
    p = os.path.join(SRC, name)
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}

GEMS, UTIPS, ICONS = jload('gems.json'), jload('utips.json'), jload('icons.json')
E = lambda s: html.escape(s or '', quote=True)
SPLIT = re.compile(r'(?<=[.!?)])\s+(?=[A-Z(<"])')

def wiki(name):
    return 'https://www.poe2wiki.net/wiki/' + urllib.parse.quote(name.replace(' ', '_'), safe="_'(),!")

def post_url(p):
    return 'https://pathofexile2.com/community/post/%s' % p['id']

def when(p):
    return datetime.fromisoformat(p['createTime']).strftime('%d %b %Y').lstrip('0')

# ------------------------------------------------------------ inline text
def inline(nodes, br='<br>'):
    out = []
    for n in nodes or []:
        t = n.get('type')
        if t == 'text':
            s = html.escape(n['text'].replace(' ', ' '), quote=False)
            for m in n.get('marks') or []:
                if m['type'] == 'italic': s = '<i>%s</i>' % s
                elif m['type'] == 'bold': s = '<b>%s</b>' % s
                elif m['type'] == 'link':
                    href = (m.get('attrs') or {}).get('href', '')
                    if href.startswith(('http://', 'https://')):
                        s = '<a href="%s" target="_blank" rel="noopener">%s</a>' % (E(href), s)
            out.append(s)
        elif t == 'hardBreak':
            out.append(br)
        elif t != 'image':
            out.append(inline(n.get('content'), br))
    return ''.join(out)

# ------------------------------------------------- name linking (exact names only)
# Gem names from poe2db's 1.0 gem data, unique names from poe2db's 1.0 unique tooltips.
# Matching is case-sensitive and whole-word, so "Fireballs" or "cyclone" never match.
# GGG's own wording (ALIASES) links to the real gem. Not linked: names that are part of a longer
# capitalised name, and words GGG also uses in a generic sense.
NOT_GEM = [  # exact phrasings where a gem's name means something else (group 1 = the word)
    re.compile(r"\ban (Arc) projectile"),                          # a lightning projectile, not the Arc gem
    re.compile(r"\bThe (Backstab) performed by the Shades"),       # the Shades' attack, not the Backstab gem
]
ALIAS = {said: real for said, (real, _k, _a) in ALIASES.items() if real in GEMS}
ALIAS_AFTER = {said: re.compile(a) for said, (_r, _k, a) in ALIASES.items() if a}
NAMES = sorted(set(GEMS) | set(UTIPS) | set(ALIAS), key=len, reverse=True)
NAME_RE = re.compile(r"(?<![\w'])(" + '|'.join(re.escape(n) for n in NAMES) + r")(?![\w'])") if NAMES else None
LEAD_OK = {'The', 'A', 'An', 'This', 'That', 'These', 'Those', 'Your', 'Our', 'Each', 'Every', 'And', 'But', 'With', 'New'}
TAG_SPLIT = re.compile(r'(<[^>]+>)')

def link_names(h, seen, mentioned):
    """Link known names. A small icon goes on the first mention in each bullet / paragraph."""
    if not NAME_RE:
        return h
    local = set()
    def rep(m):
        said = m.group(1)
        prev = re.search(r"([A-Z][\w']*) $", m.string[:m.start()])
        if prev and prev.group(1) not in LEAD_OK:
            return said   # part of a longer name
        if any(x.start(1) == m.start() for r in NOT_GEM for x in r.finditer(m.string)):
            return said
        if said in ALIAS_AFTER and not ALIAS_AFTER[said].match(m.string, m.end()):
            return said
        name = ALIAS.get(said, said)
        # cards note GGG's wording only when the post never uses the real name
        if name == said:
            mentioned[name] = None
        else:
            mentioned.setdefault(name, said)
        ic = ''
        if name not in local and ICONS.get(name):
            ic = '<span class="ic sm %s"><img src="%s" alt=""></span>' % (ICONS[name]['shape'], ICONS[name]['uri'])
        local.add(name)
        tip = ' title="In game: %s"' % E(name) if name != said else ''
        return '<a class="wl nm" href="%s" target="_blank" rel="noopener"%s>%s%s</a>' % (wiki(name), tip, ic, said)
    parts, inside_a = [], 0
    for p in TAG_SPLIT.split(h):
        if p.startswith('<'):
            inside_a += 1 if p.startswith('<a ') else -1 if p == '</a>' else 0
            parts.append(p)
        else:
            parts.append(p if inside_a else NAME_RE.sub(rep, p))
    return ''.join(parts)

# ------------------------------------------------------------ blocks
def is_name_list(items):
    names = [plain(i).strip() for i in items]
    return all(n and len(n) <= 40 and len(n.split()) <= 5 and not re.search(r'[.:;!?]', n) for n in names), names

def list_items(lst, ctx):
    items = []
    for li in lst.get('content') or []:
        texts, kids = [], []
        for c in li.get('content') or []:
            if c['type'] in ('bulletList', 'orderedList'):
                kids += list_items(c, ctx)
            else:
                h = inline(c.get('content'), ' ').strip()
                if h:
                    texts.append(h)
        sentences = [s for t in texts for s in SPLIT.split(t) if s.strip()]
        if not sentences and kids:
            items.append({'html': '', 'kids': kids})
            continue
        for i, s in enumerate(sentences):
            it = {'html': link_names(s.strip(), None, ctx['mentioned'])}
            if kids and i == len(sentences) - 1:
                it['kids'] = kids
            items.append(it)
            ctx['count'] += 1
    return items

def blocks_of(nodes, ctx):
    out = []
    for n in nodes:
        t = n.get('type')
        if t == 'paragraph':
            for c in n.get('content') or []:
                if c.get('type') == 'image' and (c.get('attrs') or {}).get('src'):
                    out.append({'t': 'img', 'src': c['attrs']['src']})
            h = inline(n.get('content')).strip()
            h = re.sub(r'^(?:<br>)+|(?:<br>)+$', '', h).strip()
            if h:
                out.append({'t': 'p', 'html': link_names(h, None, ctx['mentioned'])})
        elif t in ('bulletList', 'orderedList'):
            ok, names = is_name_list(n.get('content') or [])
            if ok and names and ('unique' in ctx.get('title', '').lower() or any(x in UTIPS for x in names)):
                for x in names: ctx['mentioned'].setdefault(x, None)
                out.append({'t': 'ulist', 'items': [{'name': x, 'kind': 'Unique item', 'tag': None} for x in names]})
            elif ok and names:
                out.append({'t': 'chips', 'items': names})
            else:
                out.append({'t': 'ul', 'items': list_items(n, ctx)})
        elif t == 'image' and (n.get('attrs') or {}).get('src'):
            out.append({'t': 'img', 'src': n['attrs']['src']})
        elif t == 'heading':
            h = inline(n.get('content')).strip()
            if h:
                out.append({'t': 'p', 'html': '<b>%s</b>' % h})
    return out

def refs(ctx):
    gems = [n for n in ctx['mentioned'] if n in GEMS]
    if not gems:
        return []
    return [{'t': 'refs', 'gems': gems, 'said': {n: ctx['mentioned'][n] for n in gems if ctx['mentioned'][n]},
             'title': 'Live now (1.0), before these changes: the skills and gems mentioned above'}]

def split_post(p):
    """-> (intro nodes, [(heading text, [nodes])]) split on level-1 headings (level 2 if there are none)."""
    nodes = p['content']['content']
    levels = sorted({(n.get('attrs') or {}).get('level', 1) for n in nodes if n.get('type') == 'heading'})
    top = levels[0] if levels else None
    intro, secs = [], []
    for n in nodes:
        if n.get('type') == 'heading' and (n.get('attrs') or {}).get('level') == top:
            secs.append((plain(n).strip(), []))
        elif secs:
            secs[-1][1].append(n)
        else:
            intro.append(n)
    return intro, secs

def section_of(title, nodes):
    ctx = {'mentioned': {}, 'count': 0, 'title': title}
    # sub-headings inside a topic become subsections
    subs, cur = [], None
    head = []
    for n in nodes:
        if n.get('type') == 'heading':
            cur = {'title': plain(n).strip(), 'nodes': []}
            subs.append(cur)
        elif cur:
            cur['nodes'].append(n)
        else:
            head.append(n)
    sec = {'title': title, 'blocks': blocks_of(head, ctx), 'subs': []}
    for s in subs:
        sec['subs'].append({'title': s['title'], 'blocks': blocks_of(s['nodes'], ctx)})
    if sec['subs']:
        sec['subs'][-1]['blocks'] += refs(ctx)
    else:
        sec['blocks'] += refs(ctx)
    return sec, ctx['count']

if not posts:
    sys.exit('no "What We Are Working On" posts')
newest = posts[0]
intro_nodes, secs = split_post(newest)
ictx = {'mentioned': {}, 'count': 0}
intro_blocks = blocks_of(intro_nodes, ictx)
intro = [b['html'] for b in intro_blocks if b['t'] == 'p']
banner = next((b['src'] for b in intro_blocks if b['t'] == 'img'), None)
intro.append('Planned changes, in GGG\'s own words, from their news post of %s. '
             '<a href="%s" target="_blank" rel="noopener">Read the original post ↗</a>' % (when(newest), post_url(newest)))

sections, total = [], 0
for title, nodes in secs:
    s, c = section_of(title, nodes)
    sections.append(s)
    total += c
for p in posts[1:]:
    _, older = split_post(p)
    subs = []
    for title, nodes in older:
        s, _c = section_of(title, nodes)
        subs.append({'title': title, 'blocks': s['blocks'] + [b for sub in s['subs'] for b in
                     [{'t': 'p', 'html': '<b>%s</b>' % E(sub['title'])}] + sub['blocks']]})
    sections.append({'title': 'Earlier: %s (%s)' % (p['title'], when(p)), 'closed': True,
                     'blocks': [{'t': 'p', 'html': '<a href="%s" target="_blank" rel="noopener">Original post ↗</a>' % post_url(p)}],
                     'subs': subs})

model = {
    'page': 'working', 'title': newest['title'], 'date': newest['createTime'], 'intro': intro, 'intro_img': banner,
    'sections': sections,
    'stats': [('Topics', len(secs)), ('Planned changes', total), ('Posted', when(newest))],
    'legend': ('<b style="color:#a9d6f5">Not live yet.</b> These are changes GGG says they are working on; they roll out over the '
               'coming days. Once a change ships it appears in that patch\'s notes on the <a href="index.html">Patch Notes</a> page. '
               'Cards marked <b>LIVE NOW</b> show the current 1.0 gem, before the change. '
               'Click any icon or name to open it on poe2wiki.'),
    'footer': ('Unofficial re-layout of GGG\'s "What We Are Working On" news posts (pathofexile2.com/community/post/%s). '
               'Icons and gem data from poe2db.tw. Content © Grinding Gear Games.' % newest['id']),
}
json.dump(model, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
linked = sorted({n for s in sections for b in s['blocks'] + [b for sub in s['subs'] for b in sub['blocks']]
                 if b['t'] == 'refs' for n in b['gems']})
print('working-on: %d topics, %d lines, %d older posts; gems with details: %s' % (len(secs), total, len(posts) - 1, linked))
