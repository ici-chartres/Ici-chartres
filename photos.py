#!/usr/bin/env python3
"""
ICI CHARTRES — photos d'illustration (outil lancé depuis GitHub Actions).

  python photos.py build      télécharge les 63 photos du manifeste, les convertit en WebP 800x500,
                              les place dans images/generiques/<famille>/<fichier>.webp, fabrique les
                              planches-contact (verification-photos/), credits.csv et rapport.txt,
                              puis applique le correctif de l'application (12.4 -> 12.6).
  python photos.py verifier   contrôle que seuls des fichiers NOUVEAUX (images/generiques)
                              et app.html / sw.js ont changé ; échoue sinon (rien n'est alors poussé).

Rien n'est publié : le résultat est poussé sur une branche de test par le workflow.
"""
import csv, io, os, re, sys, gzip, base64, hashlib, subprocess, argparse, time, urllib.request, urllib.error
from PIL import Image, ImageDraw, ImageOps

TOOL = os.path.dirname(os.path.abspath(__file__))
def find_site():
    """Dossier du site : celui qui contient app.html (racine du dépôt ou un sous-dossier)."""
    cands = ['.'] + sorted(d for d in os.listdir('.') if os.path.isdir(d) and not d.startswith(('.', '_')))
    for c in cands:
        if os.path.exists(os.path.join(c, 'app.html')): return os.path.abspath(c)
    sys.exit('app.html introuvable dans le dépôt : arrêt, rien n\'est modifié.')
ROOT = find_site()
REL = os.path.relpath(ROOT, os.getcwd()); REL = '' if REL == '.' else REL.replace(os.sep, '/') + '/'
MANIFEST = os.path.join(TOOL, 'manifest-final.csv')
FINAL = os.path.join(ROOT, 'images', 'generiques')
VERIF = os.path.join(ROOT, 'verification-photos')
W, H, MAXKO = 800, 500, 70
HEAD = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,image/avif,image/webp,image/*,*/*;q=0.8', 'Accept-Language': 'fr,en;q=0.8'}
OLD_SHA = '56878397d330ae07c614660c00283ce24f36b3a71b7ca101b9cc3c2c086ef2b5'
NEW_SHA = 'd2043993d7cc41d734e384d30824dec1e65c5eb956a7f2acbd904f461272ab0b'
PATCH_B64 = 'H4sIAMoxFGsC/+0823LbRpbP66/o0ToBGV5E8CaSsqzIsnyZ+FaRkq0drytuAk2yLRCAGwBtWlTV1L7t+77s2+w8RZuqfd2HfQtrf2S+ZM/pBkAQaEq0nZnKVEWJSeKgz+lz79MXoFarkd2JN2W7lkMjm+3OzGb7A/d3ucVr1oSKULCgBsB6u0ZrfjR0OBO71Pfrk3Dq/EOz0ezWzGatYZJGe9BuwP/1RvJHKvh5q1KpFLroDosddDVkO8TsDFq9QbNZ7/earW6r3zdjsl9/TWrNTrfaJRX82iNff32LEFK3qLBJPZxE0+HFhPHxJByYzYb/fp/4XsBD7rkDwRwa8hnbJ96MiZHjvRtMuG0zd58MqXU+Fl7k2rWAf2ADC1usgVMqFnNDvGfzwHfofDByGHRCHT52azxk0yBt8SYKQj6a1ywPrt0wgV/m+R0M6AhuXCTtDCPDNB0GnhOFwDR3AxYOGlmuBg53GRW1saA2B9SS2WvYbFwV4yEtmZ1qs11tNqr1RrNMmp0v8uAmgM1G44sydseRtxqbAZVg4HouK/JJ6jMeRNSpTak4v9BwKGK1o9aHXhh604EpTfChxl2bvR8098k7boeTQauN4NhO6mLoCRs4QEmiYNBpfLEmqGS92QHe43/1XrP8GUYgI7hWtjY7qvv3tWBCbXCKBgGGCIpBZLeNKv5XN6HDy1sVEmvjpU1DWhszlwluHeyYO6/ydtx5MfFCj9h/+eN/cMcBPgRFhe1oreuwURhra5PqfGrb3B0PkLFeUWX9fl8C80prVJs9NHm90wGNWZ7jicE/jkajrA76dakEdKdaEj31LnIVolsEPrWw53pTBVTBWTS+MqT2mF0gnOjkDT1/IIWQguMv1fQ6mzfqfbCBTAFmt92tmi1SgR974M19mQeAjVHkWtgVUb76DWiv5JcviGBhJFzy/ePT746e/PDi6MnJ2dnJSx94DtnYE/NX5JCsrsiAGFbkAAqDYASytyq7X5GDz/hDxyEvHj0/e35K7huPnzz57vTs26Ozx8+fkdL3kAY7ZdniubAFg97NMpkJyhnxlQ8x4lAy4taEkRKf0jH7Tjhl8pc//jt5Q6eUByDfFCLBWl4x4nIy9Ww+4nixL8kmfxDxMUEj65IJfToFKPRge0EACZ/InoJd5eRvI/hZzhFslaWimUMcz6IOoVaIFyV59b00gWJzxMGXsJ9geWVFgofLqyqhkRW5jFg0YEDGZnVJ+zuX6bl0DRaE5PdHT48en5Io5A4PUETfiwRBOko/byNOKLGXV2+Wf5LgjCKrsgNgxPdEyMAJozeAHKDwU3Bm7OTnn8gLXec//6/i7uHJs5NvHx//ENtyILsAXCFZoUJygcrD3OS5fOiwKrkgo4EBecFiIgxg2DSqZDww0M99Br+H84FxBGERCbgIhDUwvnMxsQUTg1yqbs+oG4JohpQzthNqA9UGOCxQ0gdkDEEI7EBc6SyjiH2OI5Ovdm9VQBToO6eKA4JhFoQ0EhQTw0spdQaSCj70Ioe6Y3CqRPpnkEwdTsnDKKDn3oxq9BBrcY1ecxO937MgIPcoON18S1KtTaSeS768D5NtmWorSiEF08c0zrwpOQZuHCqYtSWZTpHMPeZCuHOX3BORCzG5JaVukdKQBtwhIw2BV1UC4zu6UmzA+Co1HgNLbe44bd38qNatYut/gtHthUA7yngMNFixpl2PbdNHZ601auFRNPUngs3J0y3QuwX0bzlWsja5x5xt+t+LPUxAPMIAugVG76Mx+goD6mseUJeGSXgBpx6gkGdjvckDn1khtZzU6itAavgAaqfEf0JGp2TmzWmwmaksieY6iRsMnMVsFTt/CtKSB9QFtfPa48Ch2/HQLlI6gwRNXnigvu1IxC4kK7xc5vrn+nYkukUSRy4PKTmCsWbGz6neQMngEZunMJZkpQJre87yPwPyAGq9zVytaOisc1371ke2jzUPE0GoK6COSOOHkmeRiBzyDRQxgtPJNsQ6RWI34nRvxgEdj1iY+r/8nWo3E/RnE2nubyP+YXPPMXazgP0UHA6mGeSUOTN6Hl3reDGR1rVJTrrGdMqExVa+EV+n7EMZB/neTUcR4drkPg9DmLlcq/KUTlNH51E09sixs7zC0mkrMi0dGahs5hTGaiG8d1tRib1pJDwsT2Mq95kLmiV/mMDgvRWV2I1mnML8KnHIOnm4FXLsT8znVlwp6HIqEzO+MktymVrF8vhohDOM2DXYZAqV6Rl1wD+eu9H5NfkkJZVELkzJgsQsHGaPHEoEhuxuQ6RVJDKlb5hNgnfU1cvmeDzgIhEtvlpJJhgUzaPNfacIzY9FaH0sQjuPgOKdUkEnoCLvnbsFidhV3rDofYz/wHtPviSP5jbbAr27hn5T671CZ2d0DnmcPGJMzDeN3jCdSQdu+L0aFkJ6HY9x49gKPg9gmp/44zdcQIn4jQggC53zG2m0ru8QuPQpJJwpOBmLWV0BFL9yLHTYOVQutiB/oDwM2ExPC0obiJyYjrpY0UjL5OMJnQ69a0ycYDaT3m2IZpc8xaRAyf36zZitpE+oyD1yNI64EOxmtHYS9FhC/t+/km+9IT2/Ga2TVgwuTGlPfZibhjdjdZP0Rl1I+9flxwRjL6MPQHrsjmDMiIKbEXt6c81w6jNOU2FyqUy2geSqUfOjRooVXuvmSnPVuL0NxY5OPHK5r50R//D06AVOinHKzcy1OZkhFyJYM1saxrCOrqHZTDNEgtpIq/4E0tVQa/Y0wNZeHrfVy0PaZh7SaeR56JhxkZJcF7jstFZVWAJqF0F7RVCvCOoXQN2GRrquqQM2s+kmAbZ0wHbizQmgU+y3G6e95Hovd93PK2+vUSCyp+Nzr1ls19K1a+uAHR2wW6S4p2un85S9vgbY02m9V/CXXrMA2Vv3l37Bh/tmgdl+L4fUX782GwUqZsMsgppFUCtPqV1sUzS+2ejm8XpFvDyXZpFLs8ilqbO1aba10E4RPc+Z2csDikFkNnWOaDZ1yclsadu29G3z+m3lOfYxUArZzsdg0UDNVc2agJrahq1iw462YTfPDwZBsV1Py0/P1EK1LPWKLPXamRlFAutoYF0twT1NSz3z/VxS9vtacfpacfqtYj/9dkGYfqfQiZbt/p4W2isQlFGd71jGdRHY1GC3NLC2BtbREdSybja0vJtmPrH4MorzoHYBhCN4dqDxZSDmIM21gQUA3TyglwO0GnmA1rAyZnXglh7c1oM7enBPD9ZGu9lurOUJAJh5QF9jpo7OQ7C6WEPtdPKANCXeqmDhtvsVecJhskU4bpvwEcdV8oB4EZHHHqyADIjnqm2VDZsqpKS2q8bLK3d5JXfKSCi8qc+igJXrm3ZMfnj2/NkJFIgue0dOWVh6aTAonw1I0vDp77XlZx8/Iderr576UsCm+mo31VdLfbXVl0Jod9XXnvpS6B1TfTWNV2VQQLpjGu9lP4KythSUL3Dzl0yAv06rZ+JmsSghhB809vmdoO4wdxxO9nmlAk2xWak0uXOnU65MKkEd18WPPZsdhSVeLi8a++Qy2YF9SsNJnQ6D0qSMO6uF7h/g5tb8+aiE+/hlWTzzUamouPqEBrJNndvlckLdjRxnX4sDxfjLuPmrtPnmJpII+MYDuadI33hRiBt81BfLHwP0A7mWyHDpCxzEXl7ZkRLDFxE6EiMldCNHula8lewEq0Uh3IQMqINtMCSQDEx7A1LwpNh/CFEeFEpNSy5DHjpssZC/XTqFn4ZRrhjEqKj7NgssCSvXQ++J946JYxqwUjnRj2wE0SjC+zRkStXyxq7MVC9B3leLZO9hgRuNtbFgMPEUiyHumrLdOoRRWApX6k9z3P6KmL/8UTDiesufnIX8HcQXoDSYnkeO3F9d+FRQmy1wzxWm7goGIbb8EegtRiwidh13NUagvAWYwllehRPZRLh0Rh0NLyrKM5zEhc/CmniCguo8yWsoGEAwIS3e0A8fFtNILhGnBMliQaSqksMBBwcHRtzIWPWWVlWZDtOaaBFOllfLP8uucOF/MaVjDr+5ACKLSTQFfcovwcEXoM0UHEo2ADeY0sWIO9PFEN0lXNjgJjrVZwqwNZnRUouR54Uw819A4rU9112EAHY9DnyE1mQxA316CzlqXC+2GliyfeJ1pjuw6TgCn5LmG1NQrud604VgPg3A4P8NIX59DykOzyo3O2pkegM8PJi2gJtjtnjDooUqQq7vIt4+z5BPSpeYdD6XXGYDZs0L5E7xdXzqsFaDVtZ7EthGNBhr+IyHWbRdCBoLvFbY3AUTi+V/hRCaPFhAcABriwBHtKzGD0lSYEDSQv8E8y3kkt0iXvxbjOdTF9LEIpQL6oux54zW8JXJ8YBMojWVUNaVpknsD/G0A+R1qf55lazy+y+e2VQXqLSsQVZqizf5IR39OeRBALlHfll0tLxaQFZWJ2IwZjFXWB6kqMXYoRYkQdAKiL2mkeyRAdSL2mffz0jmomibJcsJgcOOPNOSDiBVrEACPOACI1AE6XMajwlrsqp8t5LS9V4uf2KvnIUTQexvyKyQ+SCprHsI7jShIIHHBcMDUMCQQwmubTq4W4LKeYYpnLjJGRk8dsMkw/ExlLSJhtFcFtlNXI++jYA7zIgujdSPIW7YuQl7ruQvWaZWLiydF8LHd9h7IBFOHDVw+TKThkwIKoPDCzF/LkQ0Hs6R7Dmk0lxyXE+KSSDIUXqdA7XIjSoCPiGYNI6XzjRWYsr9HshRyb4PcCGGcjSF71yUpntDUkiAq+FYKcVzx+BEQwadK1k5eBkPIwhlny5wGwdECALMiZChIgvorIew3Oi5lv00tlPuk1yLRoJSBhiAKATbLHzG3VCKY//LEGRRDiJvWULyhxsvqGvZSubqdVnjrRkpKiZxiG7qAz3vnYNmGcpzM/YCCi7sX1hocUkYPM1aIyV3Ta4VTJN8MR0AJYGxIKwoXLd1vEEomVNbjolYU4z49cbJnqRs7YMOAy/nvIoxeV8SiXcQF77gUwZFAHU41pQqSoPIZ0KWVIvJPP3pMBjkIe9D6SPYCCsHeR5T3bToLMdTukmJekm2XstlrW7iEmalmlWJBE7qofNNvQ8Ua6hkKz2tpuIaasY9BxMMZD4IARpiDlkE86mP1ZrnS6EFhYrgbcRZUtSs+0O6Sy+TkDxkoAmwVbmTDTEsriYQ+rJb0JT0OTxcAFUPHmbFKgHPF8q5ncqMucDDcxnXdZyUuNlEC4lOm0JLu2v1c75ulqNHcrhHNo8P7oCLQXGMBwLX2q6O9SCD8rBUecvRV258PIA5XH7YVYLBAKWdfyXi/y5uBvXU79aP/b1Ud15dcyueKxYnaYoDeQxyxYC2Tsg09z3PwdYS65Bs6BIqZoiJ0vuDu+/rYzCbbF4Gtenbp3IidS2/clSmcmBTczRqU1/OCa9ZH8jO3CAMz4Fv7OBldqqdzGHJFyTT+auMxJAgbY7lkaE/UW6QCikh+fpwjm4iD9walRhSUbcCYcl7u8kdBIAXGWX1mXWjCxIJZ2AUj/8aFaWvirEbUxlVjPo7NvSNasLmZc4B1UHsU/B8yLpS2io5565dJbIYyvri2oHbA5I5RFzKYqyVyKvT0CnzMJ44g7WbVXBzx8Gz5YNsH9XE5wZwO2CJCAPDACnQ4Nkz2AM8aCPPDctJP3cx4cFEfc3I45Ufr0dcVr1jMETM5bgebcFdKKIVc+N6omhgKSZjGJ8iobTTLZTzBYzoHrUJew9B44LjSpGDfdAyODeeOOZOQEAJ2Ep1JU/qIyicsNjbPbc2xAlmbHIoVUMYDkMO95y5XMZYHc+nvu/Mz/BRgdjADNSAsqxZC+0qnyFgTh2ftwhYWE/ugaYzzfZv1VQAxzTKF4gThHOH1VfPFDxGfwDE16D10s7tiwyBy53y6/3YQrgwVSPbEIh7k8hJCvk8DjKSxqbDwG8YWd5W7sYwTnQoB4BkqtJde5Z+UMhVchlKVm5eFBCfuTZVx8ixLBorp1eufo1YyNChRjtVvbjAhlaTJM0I03G8Qip7wCke2nk6roNbCuEJnFmVycFd8mnavlRW09FTawGfQDRdnwBlKCfYYFC4A1lVzE8ZFiqeOHKcklGX5qqpOF17yOgVzBRhkn9CrUnJPbjr1gWbejPQSTn2iUupOBQGc/tBEk77uQdjgNZIhZ6UJCgJmP8c2J4VoY0h3uQDNr0GPnRDKs1Go1ltqufsMlTwYRN2DIPeo7OnT0p+FR/sYgcyyaiIjYcuGh7Av3vzUycaZx+3gXE9eEBnB7hWxCCmZy+QYCBXdX0cDqWhkxIljfjskLD2hE+V+HJCncXjLg85de6hC/npWICFSkIxM8jOAmi1Plb5VbKpj4qGt1lQ19DNMgEt0CbrHKS6wsh0x6hPaBpCve+NoEMFVQHtgs2YMDDC7sBUz1WL0Ac7qs3O3dsXj4+fPzuVi7qX5PZFgl2HgYi/Z3bJLF/e2UXMu6/lqJ/pPQhl+IbSDqdglQgUUM40kA90HWOHUp02CgIFBX5jORqEdWnLPMYTOmTOGsY95T5ujOVgA2m1eHh8fcfms0Q0+UzZ7Qv0rkMDPw0Yuy53YKyxoIA/P9jxIFPdh1KYQ+xIpzSqBkrO7UujvHM3S0s+mbZDZEyhHQ52ZMPYLw5XP8FKklRpd2d3XDW+fBt54b5RVj1L9MR8B5n434AFKDKDHOxkHieVPQ0wgahmty9SP7lUEOQ9a2OpTNDEygyXaPCVjhPL3hlGYeileBBaGW3JZ/bAUJ7/Qng+TAYxmCGrht547LAHcRiWMhokeDC7Jo2EwsqoPTS+ZSFMsAQOF+DKM1y3BsMc4TYJQGn0PoVKLhWWcs4Jg2nMA1yBtQcZyPMoxMcPQQrF/7r0mSdPkR6kkTokvzc8FXoX7Lxm7KFnz0GFk9ZdlAXDFtrCVbbNFPwmVnNMVMp5efsifrD0PswkKUyKIRJk8fzz/xAstjV3MZoSZmAwS0P5MuYs8/k6Wwv+TZ09zj+bHXX9mVaJEF8dmoPGb87/m/P/As4vn6ddVRLSKmklwTZVErly4UQ+fCzLBbZduWDIjmCixOrJNFJbKbBPqBSAaw35X7ZIgEr+e7NbN5tyev82womWYyyvZssrV1XnlERxYfYY5mDUkY+G4lxLeiaW8rhzYEdyU4Es/0Qcqh66JvjgPCPoEcmDs+y9tC/uY+N6WcAiQJfNqni2wX0bye3wGbMIPoblBzwgASdDhovL4BEx4XjFxPWiGa4ZJxTy4PtHanqY6AOC4ZzZMhylRRKhDsmLJ0fHJ6f1EVZkcnGH21AapS3QF9XyUkoLpTqDiS1W7LcvGBbj7BKdGS9CDqFx+yLbX8bVM2AZRMrRX/8yxUrsLwaysWX+XrnmIfu7KFYYFPyQIzDdHRqW4wXMViq5m7t35ILVllfGAKJ5JBio7yGkkYiH0Hz5b6mLG+VfJtHL7FHKqP5XmegVXggisXC7XB/nnmuTfWLg/EtQQoiRWgpMgnr/3YSHTL4Bgg1c752g/j7ylkTVZr58qBqYMnTOohCteO+vVxp9Qmj93ZdGv4Xab6H2kaGmCrHPfbEJrha1Wt1+1WyQSqvT7eF7WdRbmfiohOsYuGumZivl+IUw8Y4IDMn68VwWdJmWUJ1CW+1CkhyMSXE9OVnPgigNTxzp0vfmj+2SYcskUZPLbIZc08nWe7iSvnmRKV7/KcdrfEk9eP8jl44I2ZI7zcoh9JZeHeIaLxYljeTo0qerAeliBlS/ktyVmGFbfvNrpcf4uiFlunrylqqYJDiHD5EqvGOMhPJFrM0JesWW3e1D60KXp/wDw71sIGpoG7yI30YEjeTLoNQbflKWUm/48svEN47lYmx5ay3gq7pEeGS/odiDnNcYQzbyIDZdGxxsffUuu+C7czddklKdput15dW6csYF/iY8kfyrru7i8Hc/3ofKcriVr8i5q+QICMbLnemcdksa55ipBR6dgsR4rF64FZOJ1xO3IiNTeIGKClX1oqlWu9Gs7kFi6zbamOFUYlOuIjw5y73ZBlTOdIMNVpBvDVNGSElK/i9hahUwspYzcT508v3JszN9zvzMXMiuzYVJXZXMcPNp8GT7efHnZcCTv1IGPEkz4Ek2A67i7uRXEHcnm+IOOGS/soT6KakgW4p9XjY4enjy7P7RD8dHSbBYB3etegAFhFwySEqI8qHKGdLlsxXw/q3/B+6jV+AoUwAA'
NEW_VERSION = '12.6'

def http(url, binary=False, tries=3):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEAD), timeout=45) as r:
                d = r.read()
            return d if binary else d.decode('utf-8', 'replace')
        except Exception as e:
            last = e; time.sleep(2 + i * 2)
    raise last

def image_urls(page_url):
    """Adresses candidates de l'image : og:image de la page, puis lien /download d'Unsplash."""
    out = []
    try:
        html = http(page_url)
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html) or \
            re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', html)
        if m:
            out.append(re.sub(r'([?&])w=\d+', r'\1w=1600', m.group(1).replace('&amp;', '&')))
    except Exception as e:
        print('   page illisible :', e)
    m = re.match(r'https://unsplash\.com/photos/(?:[\w-]*-)?([\w-]{11})$', page_url)
    if m: out.append(f'https://unsplash.com/photos/{m.group(1)}/download?force=true')
    return out

def to_webp(im):
    im = ImageOps.exif_transpose(im).convert('RGB')
    im = ImageOps.fit(im, (W, H), method=Image.LANCZOS, centering=(0.5, 0.5))
    for q in (82, 76, 70, 64, 58, 50, 44):
        b = io.BytesIO(); im.save(b, 'WEBP', quality=q, method=6)
        if b.tell() <= MAXKO * 1024: break
    return b.getvalue()

def read_manifest():
    with open(MANIFEST, encoding='utf-8') as f: return list(csv.DictReader(f))

def clean(t):
    """La police des planches ne gère que le latin de base : on remplace les signes typographiques."""
    for a, b in (('—', '-'), ('–', '-'), ('’', "'"), ('‘', "'"), ('“', '"'), ('”', '"'), ('…', '...')): t = (t or '').replace(a, b)
    return t.encode('latin-1', 'replace').decode('latin-1')

def planche(fam, items):
    cols, tw, th, pad, lab = 3, 380, 238, 10, 78
    n = (len(items) + cols - 1) // cols
    sheet = Image.new('RGB', (cols*(tw+pad)+pad, n*(th+lab+pad)+pad), 'white'); dr = ImageDraw.Draw(sheet)
    for i, (r, size) in enumerate(items):
        x = pad + (i % cols)*(tw+pad); y = pad + (i // cols)*(th+lab+pad)
        sheet.paste(Image.open(os.path.join(FINAL, fam, r['fichier'] + '.webp')).resize((tw, th)), (x, y))
        dr.text((x, y+th+4), clean(f"{r['fichier']}   groupe : {r['groupe'] or '-'}   {size//1024} Ko"), fill='black')
        dr.text((x, y+th+18), clean(r['description'])[:62], fill=(30, 90, 60))
        dr.text((x, y+th+32), clean(f"{r['plateforme']} | {r['auteur'] or 'auteur non relevé'}")[:62], fill=(60, 60, 60))
        dr.text((x, y+th+46), clean(r['licence'])[:62], fill=(110, 110, 110))
        dr.text((x, y+th+60), clean('Source : ' + r['page_url'])[:62], fill=(120, 120, 160))
    sheet.save(os.path.join(VERIF, f'planche-{fam}.jpg'), quality=82)

def patch_app():
    app = os.path.join(ROOT, 'app.html')
    if not os.path.exists(app): return 'app.html introuvable : non modifié'
    raw = open(app, 'rb').read()
    if hashlib.sha256(raw).hexdigest() == NEW_SHA: return 'app.html déjà en version 12.6'
    if hashlib.sha256(raw).hexdigest() != OLD_SHA:
        return "app.html DIFFÈRE de la version 12.4 attendue : NON modifié (les images sont prêtes, l'application sera à adapter)"
    patch = gzip.decompress(base64.b64decode(PATCH_B64))
    tmp = os.path.join(ROOT, '.correctif-12-6.patch'); open(tmp, 'wb').write(patch)
    try:
        r = subprocess.run(['patch', '--forward', '--batch', '-s', app, tmp], capture_output=True, text=True)
        if r.returncode != 0: subprocess.run(['git', 'checkout', '--', app]); return 'correctif refusé : app.html non modifié'
        if hashlib.sha256(open(app, 'rb').read()).hexdigest() != NEW_SHA:
            subprocess.run(['git', 'checkout', '--', app]); return 'résultat inattendu : app.html remis à son état initial'
    finally:
        for f in (tmp, tmp + '.orig', app + '.orig', app + '.rej'):
            if os.path.exists(f): os.remove(f)
    sw = os.path.join(ROOT, 'sw.js')
    if os.path.exists(sw):
        s = open(sw, encoding='utf-8').read()
        s2 = re.sub(r"const APP_VERSION = '[^']*';", f"const APP_VERSION = '{NEW_VERSION}';", s, count=1)
        open(sw, 'w', encoding='utf-8').write(s2)
    return f'app.html mis à jour (12.6) et sw.js passé en version {NEW_VERSION}'

def build(local_dir=None):
    rows = read_manifest(); os.makedirs(VERIF, exist_ok=True); rapport = []; par = {}
    for r in rows:
        fam, nom = r['famille'], r['fichier']
        try:
            if local_dir:
                im = Image.open(os.path.join(local_dir, nom + '.jpg'))
            else:
                im = None; err = None
                for u in image_urls(r['page_url']):
                    try:
                        data = http(u, binary=True); im = Image.open(io.BytesIO(data)); im.load(); break
                    except Exception as e: err = e
                if im is None: raise RuntimeError(f"téléchargement impossible ({err})")
            data = to_webp(im)
            os.makedirs(os.path.join(FINAL, fam), exist_ok=True)
            with open(os.path.join(FINAL, fam, nom + '.webp'), 'wb') as f: f.write(data)
            par.setdefault(fam, []).append((r, len(data))); rapport.append(f'OK     {fam}/{nom}.webp  {len(data)//1024} Ko')
        except Exception as e:
            rapport.append(f'ECHEC  {fam}/{nom}.webp  {e}')
        print(rapport[-1], flush=True)
    for fam, items in par.items(): planche(fam, items)
    with open(os.path.join(VERIF, 'credits.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['fichier', 'plateforme', 'auteur', 'licence', 'page_source'])
        for fam, items in par.items():
            for r, _ in items: w.writerow([f"images/generiques/{fam}/{r['fichier']}.webp", r['plateforme'], r['auteur'], r['licence'], r['page_url']])
    ok = sum(1 for x in rapport if x.startswith('OK')); ko = len(rapport) - ok
    etat = patch_app()
    head = [f'Photos converties : {ok} sur {len(rapport)} ; échecs : {ko}', f'Application : {etat}', '']
    open(os.path.join(VERIF, 'rapport.txt'), 'w', encoding='utf-8').write('\n'.join(head + rapport) + '\n')
    print('\n'.join(head[:2]))
    if ok == 0: sys.exit('Aucune photo téléchargée : voir rapport.')

def git(*a): return subprocess.run(['git', *a], capture_output=True, text=True, check=True).stdout

def verifier():
    git('add', '-A', REL + 'images/generiques', REL + 'app.html', REL + 'sw.js')
    bad = []
    # 1) rien ne doit avoir changé dans le dossier de travail en dehors de ce qui vient d'être ajouté
    for line in git('status', '--porcelain').splitlines():
        xy, path = line[:2], line[3:].strip('"')
        if path.startswith('_outil') or path.startswith(REL + 'verification-photos'): continue
        if xy[1] != ' ' or xy == '??': bad.append(f'{xy.strip() or "?"}\t{path}  (modification hors périmètre)')
    # 2) ce qui sera enregistré ne doit contenir que des fichiers nouveaux autorisés, app.html et sw.js
    for line in git('diff', '--cached', '--name-status', 'HEAD').splitlines():
        st, path = line.split('\t', 1)
        ok = (st == 'A' and path.startswith(REL + 'images/generiques/')) or (st == 'M' and path in (REL + 'app.html', REL + 'sw.js'))
        if not ok: bad.append(line)
    if bad:
        print('REFUS : fichiers modifiés ou supprimés en dehors du périmètre autorisé :'); print('\n'.join(bad)); sys.exit(1)
    n = sum(1 for l in git('diff', '--cached', '--name-only', 'HEAD').splitlines() if l.startswith(REL + 'images/generiques/'))
    print(f'Contrôle réussi : {n} nouvelles images, aucune photo existante touchée, aucun fichier supprimé.')

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('etape', choices=['build', 'verifier']); ap.add_argument('--local-dir')
    a = ap.parse_args()
    build(a.local_dir) if a.etape == 'build' else verifier()
