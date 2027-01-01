"""Build docs/index.html from the live PoE2 patch notes.

Run from the repository root:  python build/build.py [--force]

1. Reads the official Patch Notes list on pathofexile2.com. The newest
   "Content Update" post is the main page; patch-notes posts newer than it
   (hotfixes) are shown above it, newest first.
2. Skips the rebuild when nothing changed, except once a day, so that newly
   published poe2db icons and item slots still get picked up.
3. Parses, adds icons/slots (enrich.py), buff/nerf tags (tag.py, optional),
   renders docs/index.html, and posts to Discord when the patch notes changed.
4. GGG's "What We Are Working On" news posts become docs/working-on.html
   (working.py), with an alert when a new one is posted or edited.
"""
import hashlib, json, os, re, shutil, subprocess, sys, time, urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B, DATA, DOCS = (os.path.join(ROOT, d) for d in ('build', 'data', 'docs'))
WORK = os.path.join(ROOT, 'work')
SRC = os.path.join(WORK, 'src')
LIST_URL = 'https://pathofexile2.com/internal-api/community/posts?limit=40&offset=0&sort=&tags[]=patch-notes'
UA = 'Mozilla/5.0 (compatible; poe2-patchnotes-fan-page/1.0)'
NEWS_URL = 'https://pathofexile2.com/internal-api/community/posts?limit=40&offset=%d&sort=&tags[]=announcement'
WORKING_RE = re.compile(r"what we(?: are|'re|’re) working on", re.I)
FORCE = '--force' in sys.argv
DAY = 24 * 3600

def log(*a):
    print(*a, flush=True)

def run(script, *args):
    subprocess.run([sys.executable, os.path.join(B, script), *args], check=True)

def get_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode('utf-8'))

state_p = os.path.join(DATA, 'state.json')
state = json.load(open(state_p, encoding='utf-8')) if os.path.exists(state_p) else {}

# ---------------------------------------------------------- 1. fetch posts
posts = [p for p in get_json(LIST_URL)['data'] if p.get('type') == 'patch_notes' and p.get('author', {}).get('staff')]
if os.environ.get('TEST_FAKE_POST'):  # local testing only: inject a made-up hotfix post
    posts.append(json.load(open(os.environ['TEST_FAKE_POST'], encoding='utf-8')))
posts.sort(key=lambda p: p['createTime'])
mains = [p for p in posts if p['title'].lower().startswith('content update')]
if not mains:
    sys.exit('No "Content Update" patch-notes post found; leaving the page as it is.')
main = mains[-1]
hotfixes = [p for p in posts if p['createTime'] > main['createTime']][::-1]  # newest first
log('main post:', main['id'], main['title'], '| hotfixes:', [h['title'] for h in hotfixes])

# Hotfix posts become sections at the top (after the main post's title and intro).
# Their own title heading is dropped (the section is already named); other headings drop one level.
nodes = list(main['content']['content'])
extra = []
for h in hotfixes:
    when = datetime.fromisoformat(h['createTime']).strftime('%d %b %Y').lstrip('0')
    extra.append({'type': 'heading', 'attrs': {'level': 2},
                  'content': [{'type': 'text', 'text': '%s (%s)' % (h['title'], when)}]})
    for n in h['content']['content']:
        if n.get('type') == 'heading':
            htext = ''.join(c.get('text', '') for c in n.get('content') or []).strip()
            if n['attrs'].get('level') == 1 or htext.lower() == h['title'].strip().lower():
                continue
            n = dict(n, attrs=dict(n['attrs'], level=3))
        extra.append(n)
first_h2 = next((i for i, n in enumerate(nodes) if n.get('type') == 'heading' and n['attrs'].get('level') == 2), 1)
doc = dict(main['content'], content=nodes[:first_h2] + extra + nodes[first_h2:])
post = {'data': dict(main, content=doc)}

digest = hashlib.sha1(json.dumps(doc, sort_keys=True).encode('utf-8')).hexdigest()
changed = digest != state.get('digest')

# "What We Are Working On" news posts -> docs/working-on.html (newest first)
def news_posts():
    out, off = [], 0
    while off < 400:  # the API serves at most 40 per page
        page = get_json(NEWS_URL % off)
        out += page['data']
        if len(page['data']) < 40:
            break
        off += 40
    return out

try:
    wposts = [p for p in news_posts()
              if p.get('author', {}).get('staff') and WORKING_RE.search(p.get('title', ''))]
    # full post bodies come from each post's own endpoint
    full = [get_json('https://pathofexile2.com/internal-api/community/posts/%s' % p['id']) for p in wposts]
    wposts = [f['data'] if 'data' in f and 'content' not in f else f for f in full]
except Exception as e:
    log('news list unavailable, keeping the current Working On page:', e)
    wposts = None
if wposts is not None:
    wposts.sort(key=lambda p: p['createTime'], reverse=True)
    wdigest = hashlib.sha1(json.dumps([[p['id'], p['title'], p['content']] for p in wposts], sort_keys=True).encode('utf-8')).hexdigest()
else:
    wdigest = state.get('wdigest')
wchanged = bool(wposts) and wdigest != state.get('wdigest')
log('working-on posts:', [p['title'] for p in wposts or []])
stale = time.time() - state.get('built', 0) > DAY
BOT_NAME = 'Exile Watch'
ALERT_STYLE = {  # source line, emoji, embed bar colour, button text
    'patch': ('Path of Exile 2 · Patch notes', '📜', 0xC8AA6E, 'Open patch notes'),
    'working': ('Grinding Gear Games · Working on', '🛠', 0x5B9BFF, 'Open Working On page'),
    'info': ('Exile Watch', '📣', 0x99AAB5, 'Open the site'),
}

def doc_lines(node, out=None):
    """Plain text of each paragraph / list item in a post body, in order."""
    out = [] if out is None else out
    if isinstance(node, dict):
        if node.get('type') in ('paragraph', 'heading'):
            t = ' '.join(''.join(c.get('text', '') for c in node.get('content') or [] if isinstance(c, dict)).split())
            if t:
                out.append(t)
            return out
        for c in node.get('content') or []:
            doc_lines(c, out)
    elif isinstance(node, list):
        for c in node:
            doc_lines(c, out)
    return out

def clip(s, n):
    s = ' '.join(s.split())
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0].rstrip(',.;:') + '…'

def send_alert(kind, title, desc='', url='', fields=(), preview=()):
    """Post an alert to Discord (embed card) and/or Telegram (formatted text). Never fails the build."""
    import html
    e = lambda s: html.escape(s, quote=False)
    source, emoji, colour, button = ALERT_STYLE[kind]
    hook = os.environ.get('DISCORD_WEBHOOK_URL', '').strip()
    tg_token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    tg_chat = os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    preview = [clip(p, 150) for p in preview][:3]
    sent = 0

    def post(label, u, payload):
        req = urllib.request.Request(u, data=json.dumps(payload).encode('utf-8'),
                                     headers={'Content-Type': 'application/json', 'User-Agent': UA})
        urllib.request.urlopen(req, timeout=30)
        log(label, 'notified')

    if hook:
        body = desc + ('\n\n' if desc and preview else '') + '\n'.join('> ' + p for p in preview)
        embed = {'author': {'name': source}, 'title': '%s %s' % (emoji, title)[:256], 'color': colour,
                 'footer': {'text': '%s · checked every 3 hours' % BOT_NAME},
                 'timestamp': datetime.now(timezone.utc).isoformat()}
        if url:
            embed['url'] = url
        if body:
            embed['description'] = body[:4000]
        if fields:
            embed['fields'] = [{'name': k, 'value': str(v), 'inline': True} for k, v in fields]
        payload = {'username': BOT_NAME, 'embeds': [embed]}
        if url:
            # link button; plain channel webhooks only accept it with ?with_components=true
            btn = dict(payload, components=[{'type': 1, 'components': [{'type': 2, 'style': 5, 'label': button, 'url': url}]}])
            try:
                post('Discord', hook + ('&' if '?' in hook else '?') + 'with_components=true', btn)
                sent += 1
                hook = None
            except Exception as ex:
                log('Discord button not accepted, sending the card without it:', ex)
        if hook:
            try:
                post('Discord', hook, payload)
                sent += 1
            except Exception as ex:
                log('Discord notification failed:', ex)

    if tg_token and tg_chat:
        lines = ['%s <b>%s</b>' % (emoji, e(title)), '<i>%s</i>' % e(source)]
        if desc:
            lines += ['', e(desc)]
        lines += ['• %s: <b>%s</b>' % (e(k), e(str(v))) for k, v in fields]
        if preview:
            lines += ['', '<blockquote>%s</blockquote>' % '\n'.join(e(p) for p in preview)]
        if url:
            lines += ['', '<a href="%s">➜ %s</a>' % (e(url), e(button))]
        try:
            post('Telegram', 'https://api.telegram.org/bot%s/sendMessage' % tg_token,
                 {'chat_id': tg_chat, 'text': '\n'.join(lines), 'parse_mode': 'HTML', 'disable_web_page_preview': True})
            sent += 1
        except Exception as ex:
            log('Telegram notification failed:', ex)
    if not (os.environ.get('DISCORD_WEBHOOK_URL', '').strip() or (tg_token and tg_chat)):
        log('no alert channel configured')
    return sent

def site_url():
    repo = os.environ.get('GITHUB_REPOSITORY', '')
    return os.environ.get('SITE_URL') or ('https://%s.github.io/%s/' % tuple(repo.split('/')) if '/' in repo else '')

if os.environ.get('TEST_ALERT'):
    send_alert('patch', 'Test alert', 'Alerts are working. Real ones arrive when GGG edits the patch notes or posts a hotfix.',
               site_url(), [('Latest post', main['title'])], doc_lines((hotfixes or [main])[0]['content'])[:2])

# One-off announcements: put text in data/announce.txt and push. It is sent once (state remembers it).
ann_p = os.path.join(DATA, 'announce.txt')
if os.path.exists(ann_p):
    ann = open(ann_p, encoding='utf-8').read().strip()
    ah = hashlib.sha1(ann.encode('utf-8')).hexdigest()
    if ann and ah != state.get('announced'):
        first, _, rest = ann.partition('\n')
        if send_alert('info', first.strip(), rest.strip(), site_url()):
            state['announced'] = ah
            json.dump(state, open(state_p, 'w', encoding='utf-8'), indent=1)

# Database pages, two kinds of update:
# - full refresh, 6 hours after GGG updates the patch notes (so poe2db has had time to update), and every 3 days
#   when there are no patches: every entry is read again.
# - quick check, only in those first 6 hours after a patch: poe2db's list pages (about 40), so new entries show
#   up early. Runs with no new patch notes don't touch poe2db's database pages at all.
#   Each full-refresh run gets about 30 minutes (DB_BUDGET); if that isn't enough, the next runs
#   carry on where it stopped.
DB_DELAY = 6 * 3600
if changed and 'digest' in state:
    state['db_since'] = time.time() + DB_DELAY   # data read before this moment is out of date
    state['db_pending'] = True
elif not state.get('db_pending') and time.time() - state.get('db_built', 0) >= 3 * DAY:
    state['db_since'] = time.time()
    state['db_pending'] = True
db_due = bool(state.get('db_pending')) and time.time() >= state.get('db_since', 0) \
    and time.time() >= state.get('db_retry', 0)

def db_files():
    return [open(os.path.join(DATA, f), 'rb').read() for f in ('db_bases.json', 'db_gems.json', 'db_ascendancies.json')]
def db_problem(e):
    """poe2db's pages no longer read right: the workflow's last step fails the run, so GitHub emails the owner."""
    if getattr(e, 'returncode', 0) == 4 and os.environ.get('GITHUB_ENV'):
        open(os.environ['GITHUB_ENV'], 'a').write('DB_LAYOUT_CHANGED=1\n')
db_changed = False
if state.get('db_pending') and time.time() < state.get('db_since', 0):
    before = db_files()
    try:
        subprocess.run([sys.executable, os.path.join(B, 'database.py')], timeout=20 * 60, check=True,
                       env=dict(os.environ, DB_SINCE='1'))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        db_problem(e)
        log('database quick check failed; keeping the data we have, trying again next run:', e)
    db_changed = db_files() != before
    log('database quick check:', 'something changed' if db_changed else 'up to date')

if not (changed or wchanged or stale or db_due or db_changed or FORCE):
    log('No change since the last build; nothing to do.')
    sys.exit(0)
log('rebuilding:', 'patch notes changed' if changed else 'working-on post changed' if wchanged else
    'daily refresh' if stale else 'database refresh' if db_due else
    'database changed' if db_changed else 'forced')

# ----------------------------------------------------------- 2. build page
shutil.rmtree(WORK, ignore_errors=True)
for d in (SRC, os.path.join(WORK, 'classify'), os.path.join(WORK, 'raw')):
    os.makedirs(d, exist_ok=True)
json.dump(post, open(os.path.join(WORK, 'post.json'), 'w', encoding='utf-8'), ensure_ascii=False)
for f in ('ascendancies.json', 'ascendancies_old.json', 'ascicons.json', 'uniques_old.json', 'bases.json'):
    shutil.copy(os.path.join(DATA, f), SRC)

run('parse.py', os.path.join(WORK, 'post.json'), os.path.join(SRC, 'model.json'))
if wposts:
    # let enrich.py also look up the uniques / support gems the Working On posts name
    json.dump(wposts, open(os.path.join(WORK, 'working_posts.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    out = subprocess.run([sys.executable, os.path.join(B, 'working.py'), os.path.join(WORK, 'working_posts.json'), '--names'],
                         check=True, capture_output=True, text=True, encoding='utf-8').stdout
    extra = json.loads(out)
    mp = os.path.join(SRC, 'model.json')
    model = json.load(open(mp, encoding='utf-8'))
    for k, v in extra.items():
        model['names'].setdefault(k, v)
    json.dump(model, open(mp, 'w', encoding='utf-8'), ensure_ascii=False)
    log('working-on names for poe2db:', extra)
run('enrich.py', os.path.join(SRC, 'model.json'), DATA, SRC)
run('tag.py', os.path.join(SRC, 'lines.json'), os.path.join(DATA, 'verdicts.json'))

# verdict cache (by line text) -> this build's line ids, which render.py reads
lines = json.load(open(os.path.join(SRC, 'lines.json'), encoding='utf-8'))
verdicts = json.load(open(os.path.join(DATA, 'verdicts.json'), encoding='utf-8'))
def vkey(x):
    return hashlib.sha1((x['card'] + '|' + ' '.join(x['text'].split())).encode('utf-8')).hexdigest()[:16]
by_id = {x['id']: verdicts[vkey(x)] for x in lines if vkey(x) in verdicts}
json.dump(by_id, open(os.path.join(WORK, 'classify', 'out1.json'), 'w'))
log('buff/nerf tags for %d of %d lines' % (len(by_id), len(lines)))

os.makedirs(DOCS, exist_ok=True)
run('render.py', os.path.join(SRC, 'model.json'), os.path.join(SRC, 'icons.json'),
    os.path.join(WORK, 'raw'), os.path.join(DOCS, 'index.html'))
open(os.path.join(DOCS, '.nojekyll'), 'w').close()
if wposts:
    run('working.py', os.path.join(WORK, 'working_posts.json'), SRC, os.path.join(SRC, 'working_model.json'))
    run('render.py', os.path.join(SRC, 'working_model.json'), os.path.join(SRC, 'icons.json'),
        os.path.join(WORK, 'raw'), os.path.join(DOCS, 'working-on.html'))

# Database pages (database.py pulls from poe2db; dbpages.py only renders what is in data/)
if db_due:
    try:
        r = subprocess.run([sys.executable, os.path.join(B, 'database.py')], timeout=45 * 60,
                           env=dict(os.environ, DB_BUDGET=os.environ.get('DB_BUDGET', '1800'),
                                    DB_SINCE=str(state['db_since'])))
        if r.returncode == 0:
            state['db_pending'] = False
            state['db_built'] = time.time()
            log('database refresh complete')
        elif r.returncode == 3:
            log('database refresh part done; it carries on in the next run')
        else:
            raise subprocess.CalledProcessError(r.returncode, r.args)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        db_problem(e)
        state['db_retry'] = time.time() + 6 * 3600   # poe2db down or changed: wait a bit before the next full refresh
        log('database refresh failed; keeping the data we have, retrying in 6 hours:', e)
try:
    run('dbpages.py')
except subprocess.CalledProcessError as e:
    log('database pages not rebuilt:', e)

# ------------------------------------------------- 3. what changed + Discord
line_keys = sorted({vkey(x) for x in lines})
old_keys = set(state.get('lines', []))
new_count = len([k for k in line_keys if k not in old_keys]) if old_keys else None  # None: nothing to compare with
first_build = 'digest' not in state
first_working = 'wdigest' not in state
state.update(digest=digest, built=time.time(), lines=line_keys, title=main['title'],
             hotfixes=[h['title'] for h in hotfixes])
if wposts:
    state['wdigest'] = wdigest
json.dump(state, open(state_p, 'w', encoding='utf-8'), indent=1)

if wchanged and not first_working:
    seen = state.get('working_seen', [])
    new_post = wposts[0]['id'] not in seen
    wp = wposts[0]
    send_alert('working', wp['title'],
               'GGG posted a new update.' if new_post else 'GGG edited this post.',
               site_url() + 'working-on.html',
               [('Status', 'New post' if new_post else 'Updated'),
                ('Posted', datetime.fromisoformat(wp['createTime']).strftime('%d %b %Y').lstrip('0'))],
               doc_lines(wp.get('content'))[:2])
if wposts:
    state['working_seen'] = [p['id'] for p in wposts]
    json.dump(state, open(state_p, 'w', encoding='utf-8'), indent=1)

if changed and not first_build:
    new_fix = hotfixes and hotfixes[0]['title'] not in state.get('notified', [])
    if new_fix:
        title, desc = 'New hotfix: %s' % hotfixes[0]['title'], 'GGG added %s to the patch notes.' % hotfixes[0]['title']
        preview = doc_lines(hotfixes[0]['content'])
        preview = [p for p in preview if p.strip().lower() != hotfixes[0]['title'].strip().lower()][:3]
    else:
        title, desc, preview = 'Patch notes edited', 'GGG edited %s.' % (hotfixes[0]['title'] if hotfixes else main['title']), []
    fields = [] if new_count is None else [('New or changed lines', new_count)]
    if hotfixes:
        fields.append(('Hotfixes so far', len(hotfixes)))
    send_alert('patch', title, desc, site_url(), fields, preview)
    state['notified'] = [h['title'] for h in hotfixes]
    json.dump(state, open(state_p, 'w', encoding='utf-8'), indent=1)
log('done')
