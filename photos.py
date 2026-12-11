#!/usr/bin/env python3
"""
ICI CHARTRES — photos d'illustration, version 2 (sans Unsplash).

Pourquoi une nouvelle méthode : Unsplash répond « 401 Unauthorized » à tout téléchargement automatique sans clé d'API
(page et lien /download exigent une autorisation). Cette version n'utilise AUCUNE clé, AUCUN compte :
  - Wikimedia Commons (API publique, identifiant d'application obligatoire dans la requête) ;
  - 3 photos WordPress Photos (CC0) déjà téléchargées avec succès lors du premier essai.

  python photos.py build      pour chacun des 63 emplacements de manifest-slots.csv : cherche sur Commons, RELIT la licence
                              et l'auteur de chaque image, rejette (taille, format, licence, absence d'auteur, mots « personnes »,
                              visage détecté), télécharge, vérifie que l'image s'ouvre, convertit en WebP 800x500 (<= 70 Ko) et
                              l'écrit dans images/generiques/<famille>/<fichier>.webp. Produit aussi (verification-photos/) :
                              rapport.txt, credits.csv, config-GENERIC_PHOTOS.txt et 12 planches-contact.
  python photos.py verifier   n'autorise que des fichiers NOUVEAUX dans images/generiques/ ; refuse tout le reste.

Ce script ne modifie JAMAIS app.html, sw.js ni aucune image existante, et ne publie rien.
"""
import csv, io, os, re, sys, json, html, time, subprocess, argparse, collections, urllib.request, urllib.error, urllib.parse
from PIL import Image, ImageDraw, ImageOps

TOOL = os.path.dirname(os.path.abspath(__file__))
def find_site():
    cands = ['.'] + sorted(d for d in os.listdir('.') if os.path.isdir(d) and not d.startswith(('.', '_')))
    for c in cands:
        if os.path.exists(os.path.join(c, 'app.html')): return os.path.abspath(c)
    sys.exit("app.html introuvable dans le dépôt : arrêt, rien n'est modifié.")
ROOT = find_site()
REL = os.path.relpath(ROOT, os.getcwd()); REL = '' if REL == '.' else REL.replace(os.sep, '/') + '/'
FINAL = os.path.join(ROOT, 'images', 'generiques')
VERIF = os.path.join(ROOT, 'verification-photos')
SLOTS = os.path.join(TOOL, 'manifest-slots.csv')
W, H, MAXKO = 800, 500, 70
API = os.environ.get('COMMONS_API', 'https://commons.wikimedia.org/w/api.php')
WP_BASE = os.environ.get('WP_BASE', '')
PAUSE = float(os.environ.get('PAUSE', '1.0'))
REPO = os.environ.get('GITHUB_REPOSITORY', 'depot-local')
UA = (f"ICI-CHARTRES-photos/2.0 (https://github.com/{REPO}; images d'illustration d'une application locale; "
      f"contact : ouvrir un ticket sur ce depot) python-urllib")
HEAD = {'User-Agent': UA, 'Accept': '*/*'}
NEG = ' -portrait -people -woman -man -girl -boy -child -children -crowd -selfie'
BAD_TITLE = re.compile(r'\b(portrait|selfie|people|person|woman|women|man|men|girl|boy|child|children|kid|kids|crowd|family|couple|bride|groom|actor|actress|singer|player|team|visitors?|tourists?|logo|map|diagram|screenshot|poster|flag|coat of arms)\b', re.I)

def http(url, params=None, binary=False, tries=4):
    if params: url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEAD), timeout=60) as r:
                d = r.read()
            return d if binary else d.decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                try: wait = int(e.headers.get('Retry-After') or 0)
                except Exception: wait = 0
                time.sleep(min(wait or 5 * (i + 1), 60)); continue
            raise
        except Exception as e:
            last = e
            if i >= 1: break          # erreur de connexion : 2 essais seulement
            time.sleep(3)
    raise last

# ---------- détection de visages (OpenCV 4.10 : les classifieurs sont inclus) ----------
CV = None
def ensure_cv():
    global CV
    try:
        import cv2
    except Exception:
        try:
            subprocess.check_call([sys.executable, '-m', 'pip', 'install', '--quiet', 'opencv-python-headless==4.10.0.84'])
            import cv2
        except Exception as e:
            print('Détection de visages indisponible :', e); return None
    try:
        import numpy as np
        f = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        p = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_profileface.xml')
        if f.empty() or p.empty(): raise RuntimeError('classifieurs introuvables')
        CV = (cv2, np, f, p)
    except Exception as e:
        print('Détection de visages indisponible :', e); CV = None
    return CV

def count_faces(im):
    if CV is None: return None
    cv2, np, f, p = CV
    im = im.convert('RGB'); w, h = im.size; s = 800 / w if w > 800 else 1
    g = cv2.cvtColor(np.array(im.resize((int(w * s), int(h * s)))), cv2.COLOR_RGB2GRAY)
    n = len(f.detectMultiScale(g, 1.1, 6, minSize=(36, 36))) + len(p.detectMultiScale(g, 1.1, 6, minSize=(36, 36)))
    return n

# ---------- licences et auteurs ----------
def lic_class(short):
    s = (short or '').lower().replace('-', ' ').replace('_', ' ').strip()
    if re.match(r'^(cc0|cc zero|public domain|pd\b|pdm)', s): return 'libre'
    if re.search(r'\b(nc|nd)\b', s): return None
    if re.match(r'^cc by sa\b', s): return 'by-sa'
    if re.match(r'^cc by \d', s): return 'by'
    return None

def clean_author(raw):
    t = html.unescape(re.sub(r'<[^>]+>', ' ', raw or ''))
    t = re.sub(r'\s+', ' ', t).strip()
    t = re.sub(r'^(User|Utilisateur|Benutzer):', '', t).strip()
    return t[:60]

def meta(ext, k): return ((ext or {}).get(k) or {}).get('value', '') or ''

# ---------- Wikimedia Commons ----------
CACHE = {}
FAILS = [0]
def commons_search(q):
    if q in CACHE: return CACHE[q]
    if FAILS[0] >= 4: raise RuntimeError('Wikimedia Commons injoignable (4 échecs de suite : recherches suivantes abandonnées)')
    out, seen = [], set()
    for stage, label in ((f'{q} filetype:bitmap incategory:"Quality images"{NEG}', 'image de qualité'), (f'{q} filetype:bitmap{NEG}', 'standard')):
        params = dict(action='query', format='json', formatversion='2', generator='search', gsrsearch=stage, gsrnamespace='6', gsrlimit='30',
                      prop='imageinfo', iiprop='url|size|mime|extmetadata', iiurlwidth='1600',
                      iiextmetadatafilter='LicenseShortName|LicenseUrl|Artist|Credit|Restrictions|ImageDescription', maxlag='5')
        try:
            data = json.loads(http(API, params))
        except Exception as e:
            FAILS[0] += 1; print(f'   recherche impossible ({e})'); CACHE[q] = out; raise
        FAILS[0] = 0; time.sleep(PAUSE)
        for pg in sorted(data.get('query', {}).get('pages', []), key=lambda x: x.get('index', 0)):
            if pg.get('pageid') in seen: continue
            seen.add(pg.get('pageid')); pg['_stage'] = label; out.append(pg)
    CACHE[q] = out; return out

def evaluate(pg, allow_sa, state, famille):
    title = pg.get('title', ''); ii = (pg.get('imageinfo') or [{}])[0]; ext = ii.get('extmetadata') or {}
    if not ii: return None, 'sans informations'
    if ii.get('mime') != 'image/jpeg': return None, 'format (pas JPEG)'
    w, h = ii.get('width') or 0, ii.get('height') or 0
    if w < 1400 or not h or w / h < 1.25 or w / h > 2.4: return None, 'taille ou cadrage'
    if BAD_TITLE.search(title) or BAD_TITLE.search(re.sub(r'<[^>]+>', ' ', meta(ext, 'ImageDescription'))[:300]): return None, 'mots « personnes / logo »'
    if meta(ext, 'Restrictions').strip(): return None, 'restrictions déclarées'
    cls = lic_class(meta(ext, 'LicenseShortName'))
    if cls is None: return None, 'licence non retenue'
    if cls == 'by-sa' and not allow_sa: return None, 'licence BY-SA (partage à l\'identique)'
    author = clean_author(meta(ext, 'Artist'))
    if not author and cls != 'libre': return None, 'auteur absent'
    if title in state['used']: return None, 'déjà utilisée'
    if author and state['authors'][(famille, author)] >= 2: return None, 'auteur déjà utilisé 2 fois'
    return dict(title=title, author=author, licence=meta(ext, 'LicenseShortName'), licence_url=meta(ext, 'LicenseUrl'), classe=cls,
                page=ii.get('descriptionurl', ''), original=ii.get('url', ''), thumb=ii.get('thumburl') or ii.get('url'), stage=pg.get('_stage', '')), 'ok'

def to_webp(im):
    im = ImageOps.exif_transpose(im).convert('RGB')
    im = ImageOps.fit(im, (W, H), method=Image.LANCZOS, centering=(0.5, 0.5))
    for q in (82, 76, 70, 64, 58, 50, 44):
        b = io.BytesIO(); im.save(b, 'WEBP', quality=q, method=6)
        if b.tell() <= MAXKO * 1024: break
    return b.getvalue()

def fill_slot(slot, state, exclusions):
    stats = collections.Counter(); tried = 0
    cands = []; seen = set()
    for q in [x.strip() for x in slot['requetes'].split('|') if x.strip()]:
        try:
            for pg in commons_search(q):
                if pg.get('pageid') not in seen: seen.add(pg.get('pageid')); cands.append(pg)
        except Exception as e:
            stats['recherche en échec : ' + str(e)[:60]] += 1
    for allow_sa in ((False,) if os.path.exists(os.path.join(TOOL, 'sans-by-sa.txt')) else (False, True)):   # BY-SA seulement en dernier recours, sauf fichier sans-by-sa.txt
        for pg in cands:
            if pg.get('title') in exclusions: stats['exclue manuellement'] += 1; continue
            info, why = evaluate(pg, allow_sa, state, slot['famille'])
            if info is None:
                if not allow_sa: stats[why] += 1   # on ne compte les rejets qu'à la première passe
                continue
            if tried >= 15: stats['limite de 15 téléchargements atteinte'] += 1; break
            tried += 1
            try:
                data = http(info['thumb'], binary=True); im = Image.open(io.BytesIO(data)); im.load(); time.sleep(PAUSE)
            except Exception as e:
                stats['téléchargement : ' + str(e)[:50]] += 1; continue
            if im.size[0] < 1200: stats['taille réelle insuffisante'] += 1; continue
            nf = count_faces(im)
            if nf: stats['visage détecté'] += 1; continue
            info['faces'] = 'non vérifié' if nf is None else '0'
            state['used'].add(info['title']); state['authors'][(slot['famille'], info['author'])] += 1
            return im, info, stats
    return None, None, stats

# ---------- WordPress Photos (CC0), 3 photos déjà téléchargées avec succès ----------
def fill_fixed(slot):
    url = slot['source_fixe']
    if WP_BASE: url = url.replace('https://wordpress.org', WP_BASE)
    page = http(url)
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page) or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', page)
    if not m: raise RuntimeError('og:image introuvable')
    im = Image.open(io.BytesIO(http(m.group(1).replace('&amp;', '&'), binary=True))); im.load()
    a = re.search(r'<a[^>]+href=["\'][^"\']*/photos/author/[^"\']+["\'][^>]*>([^<]+)</a>', page)
    return im, dict(title='WordPress Photos ' + slot['source_fixe'].rstrip('/').split('/')[-1], author=html.unescape(a.group(1)).strip() if a else '',
                    licence='CC0 1.0', licence_url='https://creativecommons.org/publicdomain/zero/1.0/', classe='libre',
                    page=slot['source_fixe'], original=m.group(1), thumb='', stage='source fixe', faces='non vérifié' if CV is None else str(count_faces(im)))

# ---------- planches, crédits, configuration de l'application ----------
FONT = None
def get_font():
    global FONT
    if FONT is None:
        from PIL import ImageFont
        for p in ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/dejavu/DejaVuSans.ttf', '/Library/Fonts/Arial.ttf'):
            if os.path.exists(p):
                try: FONT = ImageFont.truetype(p, 11); break
                except Exception: pass
        else: FONT = False
    return FONT or None

def clean(t):
    """Avec la police DejaVu on garde les accents ; sinon on les retire (la police par défaut ne les affiche pas)."""
    t = t or ''
    for a, b in (('—', '-'), ('–', '-'), ('’', "'"), ('‘', "'"), ('“', '"'), ('”', '"'), ('…', '...')): t = t.replace(a, b)
    if get_font(): return t
    import unicodedata
    return unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode('ascii')

def planche(fam, items):
    cols, tw, th, pad, lab = 3, 380, 238, 10, 78
    n = (len(items) + cols - 1) // cols
    sheet = Image.new('RGB', (cols * (tw + pad) + pad, n * (th + lab + pad) + pad), 'white'); dr = ImageDraw.Draw(sheet)
    for i, (s, info, size) in enumerate(items):
        x = pad + (i % cols) * (tw + pad); y = pad + (i // cols) * (th + lab + pad)
        sheet.paste(Image.open(os.path.join(FINAL, fam, s['fichier'] + '.webp')).resize((tw, th)), (x, y))
        dr.text((x, y + th + 4), clean(f"{s['fichier']}   groupe : {s['groupe'] or '-'}   {size // 1024} Ko"), fill='black', font=get_font())
        dr.text((x, y + th + 18), clean('Attendu : ' + s['sujet'])[:62], fill=(30, 90, 60), font=get_font())
        dr.text((x, y + th + 32), clean(info['title'].replace('File:', ''))[:62], fill=(60, 60, 60), font=get_font())
        dr.text((x, y + th + 46), clean(f"{info['author'] or 'auteur non relevé'} | {info['licence']}")[:62], fill=(110, 110, 110), font=get_font())
        dr.text((x, y + th + 60), clean('Source : ' + info['page'])[:62], fill=(120, 120, 160), font=get_font())
    sheet.save(os.path.join(VERIF, f'planche-{fam}.jpg'), quality=82)

def js_text(t): return (t or '').replace("'", '’').replace('"', '’').replace('\\', '')

def build():
    os.makedirs(VERIF, exist_ok=True)
    slots = list(csv.DictReader(open(SLOTS, encoding='utf-8')))
    excl_path = os.path.join(TOOL, 'exclusions.txt')
    exclusions = {l.strip() for l in open(excl_path, encoding='utf-8') if l.strip() and not l.startswith('#')} if os.path.exists(excl_path) else set()
    cvok = ensure_cv()
    diag = diagnostic()
    state = {'used': set(), 'authors': collections.Counter()}
    rapport, results, per_family = [], [], collections.defaultdict(list)
    for s in slots:
        fam, nom = s['famille'], s['fichier']
        try:
            if s['source_fixe']: im, info = fill_fixed(s); stats = collections.Counter()
            else: im, info, stats = fill_slot(s, state, exclusions)
            if im is None:
                why = '; '.join(f'{k} : {v}' for k, v in stats.most_common(6)) or 'aucune image trouvée'
                rapport.append(f'ECHEC  {fam}/{nom}.webp  aucune image conforme ({why})'); print(rapport[-1], flush=True); continue
            data = to_webp(im)
            os.makedirs(os.path.join(FINAL, fam), exist_ok=True)
            with open(os.path.join(FINAL, fam, nom + '.webp'), 'wb') as f: f.write(data)
            per_family[fam].append((s, info, len(data))); results.append((s, info))
            rej = '; '.join(f'{k} : {v}' for k, v in stats.most_common(5))
            rapport.append(f"OK     {fam}/{nom}.webp  {len(data) // 1024} Ko  <- {info['title'].replace('File:', '')} | {info['author'] or 'auteur non relevé'} | {info['licence']} | {info['page']}" + (f'   [écartées : {rej}]' if rej else ''))
        except Exception as e:
            rapport.append(f'ECHEC  {fam}/{nom}.webp  {type(e).__name__} : {e}')
        print(rapport[-1], flush=True)
    for fam, items in per_family.items(): planche(fam, items)
    with open(os.path.join(VERIF, 'credits.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['fichier', 'source', 'titre', 'auteur', 'licence', 'url_licence', 'page_source', 'url_fichier_original', 'visages_detectes', 'releve_le'])
        for s, i in results:
            w.writerow([f"images/generiques/{s['famille']}/{s['fichier']}.webp", 'WordPress Photos' if i['stage'] == 'source fixe' else 'Wikimedia Commons', i['title'], i['author'], i['licence'], i['licence_url'], i['page'], i['original'], i['faces'], time.strftime('%d/%m/%Y')])
    cfg = {}
    for s, i in results:
        src = ('WordPress Photos' if i['stage'] == 'source fixe' else 'Wikimedia Commons') + ', ' + i['licence']
        e = f"{{ f:'{s['fichier']}'" + (f", g:'{s['groupe']}'" if s['groupe'] else '') + (f", by:'{js_text(i['author'])}'" if i['author'] else '') + f", src:'{js_text(src)}' }}"
        cfg.setdefault(s['famille'], []).append(e)
    fams = ['restaurants', 'marches', 'spectacles', 'concerts', 'fetes', 'commerces', 'services', 'loisirs', 'sport', 'patrimoine', 'nature', 'villages']
    line = 'const GENERIC_PHOTOS = { ' + ', '.join(f"{f}:[{', '.join(cfg.get(f, []))}]" for f in fams) + ' };'
    open(os.path.join(VERIF, 'config-GENERIC_PHOTOS.txt'), 'w', encoding='utf-8').write(line + '\n')
    ok = sum(1 for x in rapport if x.startswith('OK')); ko = len(rapport) - ok
    sa = sum(1 for _, i in results if i['classe'] == 'by-sa')
    head = [f'Photos obtenues : {ok} sur {len(rapport)} ; échecs : {ko}', f'dont licence BY-SA (partage à l\'identique) : {sa}',
            'Détection de visages : ' + ('active' if cvok else 'NON DISPONIBLE (contrôle visuel obligatoire)'), '', 'DIAGNOSTIC DES SOURCES', *diag, '', 'DETAIL', '']
    open(os.path.join(VERIF, 'rapport.txt'), 'w', encoding='utf-8').write('\n'.join(head + rapport) + '\n')
    print('\n'.join(head))
    if ok == 0: sys.exit('Aucune photo obtenue : lisez le diagnostic ci-dessus (journal de l\'exécution).')

def diagnostic():
    lines = []
    try:
        d = json.loads(http(API, dict(action='query', format='json', formatversion='2', list='search', srsearch='croissant filetype:bitmap', srnamespace='6', srlimit='3')))
        n = len(d.get('query', {}).get('search', [])); lines.append(f'Wikimedia Commons (recherche) : HTTP 200, {n} résultats  -> utilisable')
    except Exception as e: lines.append(f'Wikimedia Commons (recherche) : ECHEC {type(e).__name__} {e}')
    try:
        pg = commons_search('croissants')
        thumb = next(((p['imageinfo'][0].get('thumburl') or p['imageinfo'][0]['url']) for p in pg if p.get('imageinfo')), None)
        if thumb: b = http(thumb, binary=True); lines.append(f'Wikimedia Commons (téléchargement image) : HTTP 200, {len(b) // 1024} Ko  -> utilisable')
        else: lines.append('Wikimedia Commons (téléchargement image) : aucune image de test')
    except Exception as e: lines.append(f'Wikimedia Commons (téléchargement image) : ECHEC {type(e).__name__} {e}')
    try:
        http((WP_BASE or 'https://wordpress.org') + '/photos/photo/27368b8009/'); lines.append('WordPress Photos : HTTP 200  -> utilisable')
    except Exception as e: lines.append(f'WordPress Photos : ECHEC {type(e).__name__} {e}')
    lines.append('Unsplash : NON UTILISÉ (réponse 401 sans clé d\'API ; clé et compte exigés)')
    return lines

def git(*a): return subprocess.run(['git', *a], capture_output=True, text=True, check=True).stdout

def verifier():
    git('add', '-A', REL + 'images/generiques')
    bad = []
    for line in git('status', '--porcelain').splitlines():
        xy, path = line[:2], line[3:].strip('"')
        if path.startswith('_outil') or path.startswith(REL + 'verification-photos'): continue
        if xy[1] != ' ' or xy == '??': bad.append(f'{xy.strip() or "?"}\t{path}  (modification hors périmètre)')
    for line in git('diff', '--cached', '--name-status', 'HEAD').splitlines():
        st, path = line.split('\t', 1)
        if not (st == 'A' and path.startswith(REL + 'images/generiques/')): bad.append(line)
    if bad:
        print('REFUS : fichiers modifiés ou supprimés en dehors du périmètre autorisé :'); print('\n'.join(bad)); sys.exit(1)
    n = sum(1 for l in git('diff', '--cached', '--name-only', 'HEAD').splitlines() if l.startswith(REL + 'images/generiques/'))
    print(f'Contrôle réussi : {n} nouvelles images, aucune photo existante touchée, aucun fichier supprimé, app.html et sw.js intacts.')

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('etape', choices=['build', 'verifier'])
    a = ap.parse_args()
    build() if a.etape == 'build' else verifier()
