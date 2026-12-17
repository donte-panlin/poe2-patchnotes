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
def send_alert(text):
    """Post text to Discord and/or Telegram, whichever is configured. Never fails the build."""
    hook = os.environ.get('DISCORD_WEBHOOK_URL', '').strip()
    tg_token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    tg_chat = os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    targets = []
    if hook:
        targets.append(('Discord', hook, {'content': text}))
    if tg_token and tg_chat:
        targets.append(('Telegram', 'https://api.telegram.org/bot%s/sendMessage' % tg_token, {'chat_id': tg_chat, 'text': text}))
    if not targets:
        log('no alert channel configured')
    sent = 0
    for label, url, payload in targets:
        req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                                     headers={'Content-Type': 'application/json', 'User-Agent': UA})
        try:
            urllib.request.urlopen(req, timeout=30)
            log(label, 'notified')
            sent += 1
        except Exception as e:
            log(label, 'notification failed:', e)
    return sent

def site_url():
    repo = os.environ.get('GITHUB_REPOSITORY', '')
    return os.environ.get('SITE_URL') or ('https://%s.github.io/%s/' % tuple(repo.split('/')) if '/' in repo else '')

if os.environ.get('TEST_ALERT'):
    send_alert('✅ Test alert from the PoE2 patch notes page. Real alerts arrive when GGG edits the notes or posts a hotfix.\n' + site_url())

# One-off announcements: put text in data/announce.txt and push. It is sent once (state remembers it).
ann_p = os.path.join(DATA, 'announce.txt')
if os.path.exists(ann_p):
    ann = open(ann_p, encoding='utf-8').read().strip()
    ah = hashlib.sha1(ann.encode('utf-8')).hexdigest()
    if ann and ah != state.get('announced'):
        if send_alert(ann):
            state['announced'] = ah
            json.dump(state, open(state_p, 'w', encoding='utf-8'), indent=1)

if not (changed or wchanged or stale or FORCE):
    log('No change since the last build; nothing to do.')
    sys.exit(0)
log('rebuilding:', 'patch notes changed' if changed else 'working-on post changed' if wchanged else
    'daily refresh' if stale else 'forced')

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

# ------------------------------------------------- 3. what changed + Discord
line_keys = sorted({vkey(x) for x in lines})
old_keys = set(state.get('lines', []))
new_count = len([k for k in line_keys if k not in old_keys]) if old_keys else 0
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
    send_alert('🛠 GGG %s: %s\n%sworking-on.html' % ('posted' if new_post else 'updated', wposts[0]['title'], site_url()))
if wposts:
    state['working_seen'] = [p['id'] for p in wposts]
    json.dump(state, open(state_p, 'w', encoding='utf-8'), indent=1)

if changed and not first_build:
    new_fix = hotfixes and hotfixes[0]['title'] not in state.get('notified', [])
    what = ('new hotfix: %s' % hotfixes[0]['title']) if new_fix else 'patch notes edited'
    send_alert('📜 PoE2 patch notes updated (%s): %d new or changed lines.\n%s' % (what, new_count, site_url()))
    state['notified'] = [h['title'] for h in hotfixes]
    json.dump(state, open(state_p, 'w', encoding='utf-8'), indent=1)
log('done')
