#!/usr/bin/env python3
"""
ICI CHARTRES — préparation de l'intégration des photos d'illustration validées (rien n'est publié, rien n'est fusionné).

Part de la branche principale (version publique 12.4) et prépare, dans la copie de travail :
  1. les photos validées, copiées depuis la branche « test-photos-12-6 » (marches-09 exclue : abandonnée volontairement) ;
  2. une page « credits-photos.html » : auteur, source et licence de chaque photo, avec la mention de partage à l'identique
     pour les photos CC BY-SA ;
  3. un lien vers cette page dans mentions-legales.html (section « Photos et contenus »).
Rien d'autre : app.html, sw.js, la version du site et son fonctionnement ne sont PAS modifiés.

Le contrôle final refuse tout autre fichier modifié, ajouté ou supprimé. Le rapport est écrit dans le résumé de l'exécution GitHub.
"""
import csv, html, io, json, os, re, subprocess, sys, urllib.parse, urllib.request

TOOL = os.path.dirname(os.path.abspath(__file__))
def find_site():
    for c in ['.'] + sorted(d for d in os.listdir('.') if os.path.isdir(d) and not d.startswith(('.', '_'))):
        if os.path.exists(os.path.join(c, 'app.html')): return os.path.abspath(c)
    sys.exit('app.html introuvable dans le dépôt.')
ROOT = find_site()
REL = os.path.relpath(ROOT, os.getcwd()); REL = '' if REL == '.' else REL.replace(os.sep, '/') + '/'
TEST_BRANCH = os.environ.get('TEST_BRANCH', 'origin/test-photos-12-6')
VERIF_BRANCH = os.environ.get('VERIF_BRANCH', 'origin/verification-photos')
EXCLUDED = {'marches/marches-09.webp'}            # abandonnée volontairement
RETIRER = os.path.join(TOOL, 'retirer-photos.txt')   # photos retirées après relecture (une ligne : famille/fichier.webp)
if os.path.exists(RETIRER):
    for _l in open(RETIRER, encoding='utf-8'):
        _l = _l.split('#')[0].strip()
        if _l: EXCLUDED.add(_l)
API = os.environ.get('COMMONS_API', 'https://commons.wikimedia.org/w/api.php')
UA = f"ICI-CHARTRES-photos/2.0 (https://github.com/{os.environ.get('GITHUB_REPOSITORY', 'depot-local')}; verification des credits; contact : ticket sur ce depot) python-urllib"
FAMILLES = {'restaurants': 'Restaurants et gourmandises', 'marches': 'Marchés (dont Noël)', 'spectacles': 'Spectacles et contes', 'concerts': 'Concerts',
            'fetes': 'Fêtes et animations', 'commerces': 'Commerces', 'services': 'Services', 'loisirs': 'Loisirs et ateliers', 'sport': 'Sport',
            'patrimoine': 'Patrimoine et culture', 'nature': 'Nature', 'villages': 'Villages'}
REPORT = []
def say(t=''): REPORT.append(t); print(t, flush=True)

def git(*a, check=True): 
    r = subprocess.run(['git', *a], capture_output=True, text=True)
    if check and r.returncode: sys.exit(f'git {" ".join(a)} : {r.stderr.strip()}')
    return r.stdout

def lic_class(short):
    s = (short or '').lower().replace('-', ' ').replace('_', ' ').strip()
    if re.match(r'^(cc0|cc zero|public domain|pd\b|pdm)', s): return 'libre'
    if re.search(r'\b(nc|nd)\b', s): return None
    if re.match(r'^cc by sa\b', s): return 'by-sa'
    if re.match(r'^cc by \d', s): return 'by'
    return None

def commons_meta(title):
    """Relit la source originale : Artist / Credit / Attribution tels que publiés sur Wikimedia Commons."""
    p = dict(action='query', format='json', formatversion='2', titles=title, prop='imageinfo', iiprop='extmetadata|url',
             iiextmetadatafilter='Artist|Credit|Attribution|AttributionRequired|LicenseShortName|LicenseUrl|UsageTerms')
    req = urllib.request.Request(API + '?' + urllib.parse.urlencode(p), headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=60) as r: d = json.loads(r.read().decode('utf-8'))
    pg = (d.get('query', {}).get('pages') or [{}])[0]; ii = (pg.get('imageinfo') or [{}])[0]; ext = ii.get('extmetadata') or {}
    g = lambda k: html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', (ext.get(k) or {}).get('value', '') or ''))).strip()
    return dict(artist=g('Artist'), credit=g('Credit'), attribution=g('Attribution'), licence=g('LicenseShortName'), page=ii.get('descriptionurl', ''))

def main():
    # --- 1) photos validées (branche de test) ---
    listing = git('ls-tree', '-r', '--name-only', TEST_BRANCH, '--', REL + 'images/generiques/').split()
    imgs = sorted(p for p in listing if p.endswith('.webp') and p[len(REL + 'images/generiques/'):] not in EXCLUDED)
    dropped = [p for p in listing if p[len(REL + 'images/generiques/'):] in EXCLUDED]
    say(f'Photos sur la branche de test : {len(listing)} ; retirées (marches-09 abandonnée + liste retirer-photos.txt) : {len(dropped)} ; retenues : {len(imgs)}')
    for d in sorted(dropped): say('  retirée : ' + d[len(REL + 'images/generiques/'):])
    if not imgs: sys.exit('Aucune photo trouvée sur la branche de test.')
    # --- 2) crédits relevés lors du téléchargement ---
    csv_text = git('show', f'{VERIF_BRANCH}:{REL}verification-photos/credits.csv')
    credits = {r['fichier']: r for r in csv.DictReader(io.StringIO(csv_text))}
    problems, rows = [], []
    for p in imgs:
        key = p[len(REL):] if REL else p
        r = credits.get(key)
        if not r: problems.append(f'{key} : AUCUNE ligne dans credits.csv'); continue
        cls = lic_class(r['licence'])
        if cls is None: problems.append(f"{key} : licence « {r['licence']} » non acceptée"); continue
        row = dict(r); row['classe'] = cls; row['auteur_affiche'] = (r['auteur'] or '').strip(); row['credit_source'] = ''; row['verif'] = ''
        if not row['auteur_affiche']:
            # Auteur manquant : on relit la source ORIGINALE (Wikimedia Commons) ; on n'invente rien.
            if r['source'] == 'Wikimedia Commons' and r['titre'].startswith('File:'):
                try:
                    m = commons_meta(r['titre'])
                    row['verif'] = f"relu sur Commons : Artist=« {m['artist']} » ; Credit=« {m['credit']} » ; Attribution=« {m['attribution']} » ; licence=« {m['licence']} »"
                    row['auteur_affiche'] = m['artist'] or m['attribution']
                    row['credit_source'] = '' if row['auteur_affiche'] else m['credit']
                except Exception as e:
                    row['verif'] = f'relecture de Commons impossible : {e}'
            else:
                row['verif'] = 'source non Commons : page à relire à la main'
            if not row['auteur_affiche'] and cls != 'libre':
                problems.append(f"{key} : auteur introuvable et licence {r['licence']} : crédit impossible"); continue
        if cls in ('by', 'by-sa') and not (r['page_source'] and r['url_licence']):
            problems.append(f"{key} : source ou lien de licence manquant (obligatoire pour {r['licence']})"); continue
        rows.append((p, key, row))
    if problems:
        say('ARRÊT : crédits non conformes :'); [say('  - ' + x) for x in problems]; sys.exit(1)
    # --- 3) copie des photos validées dans la copie de travail (depuis la branche de test) ---
    for p, _, _ in rows: git('checkout', TEST_BRANCH, '--', p)
    # --- 4) page des crédits ---
    sa = [(k, r) for _, k, r in rows if r['classe'] == 'by-sa']
    open(os.path.join(ROOT, 'credits-photos.html'), 'w', encoding='utf-8').write(page(rows, sa))
    # --- 5) lien dans les mentions légales ---
    ml = os.path.join(ROOT, 'mentions-legales.html'); s = open(ml, encoding='utf-8').read()
    i = s.index('id="credits"'); j = s.index('<details class="box">', i); j = s.rfind('\n', 0, j) + 1   # début de la ligne
    add = ('    <p>Les images signalées « Photo d’illustration » dans l’application viennent de Wikimedia Commons ou de WordPress Photos, sous licences libres. '
           'Auteur, source et licence de chacune : <a href="credits-photos.html">Crédits des photos d’illustration</a>.</p>\n')
    assert 'credits-photos.html' not in s, 'lien déjà présent'
    open(ml, 'w', encoding='utf-8').write(s[:j] + add + s[j:])
    # --- 6) contrôle strict du périmètre ---
    git('add', '-A', REL + 'images/generiques', REL + 'credits-photos.html', REL + 'mentions-legales.html')
    bad = []
    for line in git('status', '--porcelain').splitlines():
        xy, path = line[:2], line[3:].strip('"')
        if path.startswith('_outil'): continue
        if xy[1] != ' ' or xy == '??': bad.append(f'{xy.strip() or "?"}\t{path}')
    for line in git('diff', '--cached', '--name-status', 'HEAD').splitlines():
        st, path = line.split('\t', 1)
        ok = (st == 'A' and (path.startswith(REL + 'images/generiques/') or path == REL + 'credits-photos.html')) or (st == 'M' and path == REL + 'mentions-legales.html')
        if not ok: bad.append(line)
    if bad: say('REFUS : fichiers hors périmètre :'); [say('  ' + b) for b in bad]; sys.exit(1)
    # --- 7) rapport ---
    from collections import Counter
    say(''); say('RAPPORT'); say(f'Fichiers ajoutés : {len(rows)} photos + credits-photos.html ; fichier modifié : mentions-legales.html ; app.html, sw.js, version : intacts')
    say('Licences : ' + ', '.join(f'{k} : {v}' for k, v in Counter(r['licence'] for _, _, r in rows).items()))
    say(''); say(f'Photos CC BY-SA ({len(sa)}) — obligations :')
    for k, r in sa:
        say(f"  - {k} : auteur « {r['auteur_affiche']} » ; titre « {r['titre']} » ; source {r['page_source']} ; licence {r['licence']} ({r['url_licence']}) ; "
            "modifications indiquées ; version adaptée placée sous la même licence (mention sur la page des crédits) -> CONFORME")
    say(''); say('Auteurs relus à la source :')
    chk = [(k, r) for _, k, r in rows if r['verif']]
    for k, r in chk: say(f"  - {k} : {r['verif']} => affichage : « {r['auteur_affiche'] or 'auteur non indiqué par la source'} »" + (f" ; crédit source : « {r['credit_source']} »" if r['credit_source'] else ''))
    if not chk: say('  (aucun : tous les auteurs étaient déjà renseignés)')
    summ = os.environ.get('GITHUB_STEP_SUMMARY')
    if summ: open(summ, 'a', encoding='utf-8').write('\n'.join(['### Préparation des photos et des crédits', '```'] + REPORT + ['```']) + '\n')

def page(rows, sa):
    e = html.escape
    sa_block = ''
    if sa:
        sa_block = ('<div class="box warn"><b>Photos sous licence CC BY-SA (partage à l’identique)</b>'
                    '<p>Les photos ci-dessous ont été recadrées (format 16:10), redimensionnées (800 × 500 px) et converties en WebP. '
                    'Ces versions adaptées sont mises à disposition sous la même licence que l’original, aux mêmes conditions : vous pouvez les copier, '
                    'les modifier et les redistribuer à condition de citer l’auteur et la source, d’indiquer vos modifications et de conserver cette licence. '
                    'Les fichiers se trouvent à l’adresse indiquée pour chaque photo.</p><ul>' +
                    ''.join(f'<li><a href="#{e(os.path.basename(k)[:-5])}">{e(os.path.basename(k))}</a> — <a href="{e(r["url_licence"])}">{e(r["licence"])}</a></li>' for k, r in sa) + '</ul></div>')
    cards = []
    for fam, nom in FAMILLES.items():
        items = [(p, k, r) for p, k, r in rows if k.split('/')[-2] == fam]
        if not items: continue
        cards.append(f'<h2>{e(nom)}</h2>')
        for p, k, r in items:
            ident = os.path.basename(k)[:-5]
            auteur = e(r['auteur_affiche']) if r['auteur_affiche'] else 'non indiqué par la source'
            src_line = f'<a href="{e(r["page_source"])}">{e(r["source"])}</a>' if r['page_source'] else e(r['source'])
            titre = e(r['titre'].replace('File:', ''))
            credit = f'<div>Crédit indiqué par la source : {e(r["credit_source"])}</div>' if r['credit_source'] else ''
            lic = f'<a href="{e(r["url_licence"])}">{e(r["licence"])}</a>' if r['url_licence'] else e(r['licence'])
            tag = ' <span class="sa">CC BY-SA</span>' if r['classe'] == 'by-sa' else ''
            cards.append(f'<article class="credit" id="{e(ident)}"><img src="images/generiques/{e(fam)}/{e(ident)}.webp" alt="Photo d’illustration ({e(nom)})" width="96" height="60" loading="lazy">'
                         f'<div><b>{e(ident)}</b>{tag}<div>Auteur : {auteur}</div>{credit}<div>Source : {src_line} — « {titre} »</div><div>Licence : {lic}</div>'
                         f'<div class="mod">Modifications : recadrée au format 16:10, redimensionnée (800 × 500 px) et convertie en WebP.</div></div></article>')
    return f'''<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#0E5F55">
  <title>Crédits des photos d’illustration | ICI CHARTRES</title>
  <meta name="description" content="Auteur, source et licence des photos d’illustration utilisées dans ICI CHARTRES.">
  <link rel="canonical" href="https://ici-chartres.fr/credits-photos.html">
  <link rel="icon" href="icons/icon-192.png?v=2">
  <style>
    :root{{--green:#0E5F55;--mint:#E3F0EC;--cream:#FFFDF9;--ink:#1F2A24;--muted:#6B6459;--line:#EAE4D8;--gold:#F2A93B}}
    *{{box-sizing:border-box}}
    body{{margin:0;background:var(--cream);color:var(--ink);font-family:Manrope,Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;line-height:1.6}}
    a{{color:var(--green);word-break:break-word}}
    .wrap{{width:min(780px,calc(100% - 32px));margin:auto}}
    header{{height:78px;display:flex;align-items:center;justify-content:space-between}}
    .brand{{display:flex;align-items:center;gap:11px;font-weight:850;letter-spacing:.02em;color:var(--green);text-decoration:none}}
    .brand-mark{{display:block;width:auto;height:42px}}
    .brand small{{display:block;font-size:10px;letter-spacing:.13em;color:var(--muted);font-weight:700;margin-top:2px}}
    .back{{font-size:14px;font-weight:700;text-decoration:none}}
    h1{{font-family:Georgia,"Times New Roman",serif;color:var(--green);font-size:clamp(30px,6vw,42px);line-height:1.1;letter-spacing:-.03em;margin:26px 0 8px}}
    h2{{font-family:Georgia,serif;color:var(--green);font-size:21px;margin:32px 0 8px}}
    .meta{{color:var(--muted);font-size:14px;margin:0 0 20px}}
    .box{{border:1px solid var(--line);background:#fff;border-radius:16px;padding:14px 18px;margin:16px 0}}
    .box.warn{{background:#fff7e9;border-color:var(--gold)}}
    .credit{{display:flex;gap:14px;align-items:flex-start;border:1px solid var(--line);background:#fff;border-radius:14px;padding:12px;margin:10px 0;font-size:14.5px}}
    .credit img{{flex:none;width:96px;height:60px;object-fit:cover;border-radius:8px;background:var(--mint)}}
    .credit .mod{{color:var(--muted);font-size:13px}}
    .sa{{background:var(--gold);color:#3b2a00;border-radius:999px;font-size:11px;font-weight:800;padding:1px 8px;margin-left:6px}}
    footer{{padding:34px 0 46px;color:var(--muted);font-size:13px;border-top:1px solid var(--line);margin-top:44px}}
    footer a{{margin-right:16px}}
  </style>
</head>
<body>
  <header class="wrap">
    <a class="brand" href="./" aria-label="ICI CHARTRES, accueil">
      <img class="brand-mark" src="images/logo-ici-pin.png" alt="" width="86" height="42">
      <span>ICI CHARTRES<small>TOUT CE QUI SE PASSE ICI</small></span>
    </a>
    <a class="back" href="./">← Accueil</a>
  </header>
  <main class="wrap">
    <h1>Crédits des photos d’illustration</h1>
    <p class="meta">{len(rows)} photos · Wikimedia Commons et WordPress Photos · licences CC0, domaine public, CC BY et CC BY-SA</p>
    <p>Quand une fiche n’a pas de photo propre, ICI CHARTRES affiche une photo d’illustration, repérée par la mention « Photo d’illustration ». Elle ne représente pas le lieu ou l’événement : elle illustre seulement sa catégorie. Voici l’auteur, la source et la licence de chacune. Pour signaler une erreur : voir les <a href="mentions-legales.html#credits">mentions légales</a>.</p>
    {sa_block}
    {chr(10).join(cards)}
  </main>
  <footer class="wrap">
    <a href="./">Accueil</a><a href="app.html">L’application</a><a href="mentions-legales.html">Mentions légales</a><a href="politique-confidentialite.html">Confidentialité</a>
  </footer>
</body>
</html>
'''

if __name__ == '__main__':
    main()
