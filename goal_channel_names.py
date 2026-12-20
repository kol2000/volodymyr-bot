"""Channel-specific abbreviations, separate from mathematical model identities."""
def aliases(name):
 return ('Tottenhem','Tottenham') if name.casefold() in ('тоттенхэм','тоттенхэм хотспур') else ()


_original_aliases = aliases

_EXTRA_GROUPS = (
    ("фрозиноне", "Frosinone", "Frozinnone", "Frozinone"),
    ("лацио", "Lazio", "Lastio", "Latsio"),
    ("айнтрахт ф", "айнтрахт франкфурт", "Ayntraxt Frankfurt", "Eintracht Frankfurt"),
    ("сарагоса", "реал сарагоса", "Saraqosa", "Real Zaragoza"),
    ("мамелоди сандаунс", "Mamelodi Sandaunz", "Mamelodi Sundowns"),
    ("алавес", "депортиво алавес", "Deportivo Alaves", "Alavés"),
    ("леванте", "Levante", "Levante UD"),
    ("байер", "байер 04", "байер леверкузен",
     "Bayer Leverkusen", "Bayer 04 Leverkusen"),
    ("бешикташ", "бешикташ стамбул",
     "Beşiktaş", "Besiktas"),
    ("университатя крайова", "университатя краиова",
     "Univ Krayova", "Universitatea Craiova"),
    ("хапоэль беэр-шева", "хапоэль беэр шева",
     "Hapoel Beer Şeva", "Hapoel Beer Sheva"),
)

def aliases(name):
    key = name.casefold().strip()
    for group in _EXTRA_GROUPS:
        if key in {v.casefold() for v in group}:
            return tuple(_original_aliases(name)) + group
    return _original_aliases(name)
