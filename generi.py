"""
Genere dei brani. Si ricava, in ordine: da ciò che ha scelto l'utente, dal
file, da un elenco di artisti noti, dal nome della cartella. Se non è
sicuro resta vuoto: meglio che sbagliato.
"""

import re
import unicodedata

from pathlib import PureWindowsPath


GENRES = (
    "Rap", "R&B", "Pop", "Dance", "House", "Techno", "Hard", "Disco",
    "Latino", "Rock", "Altro"
)
# Chi chiede "dance" vuole musica elettronica da ballare, non un'etichetta.
DANCE = ("Dance", "House", "Techno", "Disco")

# Come si scrivono: nei file, nelle cartelle e in chat (testo già ripulito).
WORDS = (
    ("Hard", r"hard ?bass|hard ?style|hard ?core|hard ?techno"),
    ("Rap", r"rap|trap|hip ?hop|drill"),
    ("R&B", r"r ?n ?b|r b|rhythm and blues|neo soul"),
    ("House", r"(?:tech |deep |afro |progressive )?house"),
    ("Techno", r"techno|trance|psy ?trance"),
    ("Latino", r"latin\w*|reggaeton|reggaetton|salsa|bachata|dembow"),
    ("Disco", r"disco(?: music)?|funk\w*"),
    ("Rock", r"rock|metal|punk|grunge"),
    ("Pop", r"pop"),
    ("Dance", r"dance|edm|electro\w*|elettronica|dubstep|drum (?:and|n) bass"),
    ("Altro", r"jazz|classica|classical|soundtrack|colonna sonora|country|folk")
)

ARTISTS = {
    "Rap": """2pac|21 savage|50 cent|a ap rocky|asap rocky|baby gang|baby keem
        |capo plaza|cardi b|central cee|childish gambino|coolio|cypress hill
        |dababy|dj khaled|don toliver|drake|eminem|fabri fibra|future|geolier
        |guè|gue pequeno|gunna|ice cube|j cole|jack harlow|jay rock|jay z
        |juice wrld|kanye west|ye|kendrick lamar|kid cudi|king von|lazza
        |lil baby|lil durk|lil nas x|lil uzi vert|lil wayne|ludacris|marracash
        |megan thee stallion|metro boomin|migos|missy elliott|mobb deep|nas
        |nicki minaj|notorious b i g|nelly|offset|playboi carti|polo g
        |pop smoke|post malone|quavo|rondodasosa|salmo|sfera ebbasta|shiva
        |snoop dogg|the beatnuts|tedua|tony effe|travis scott|tupac
        |tyler the creator|wiz khalifa|wu tang clan|young thug|method man""",
    "R&B": """aaliyah|alicia keys|ashanti|beyonce|bryson tiller|chris brown
        |ciara|destiny s child|frank ocean|mary j blige|miguel|ne yo|rihanna
        |summer walker|sza|the weeknd|tinashe|trey songz|usher""",
    "Pop": """adele|annalisa|ariana grande|austin mahone|ava max|backstreet boys
        |billie eilish|britney spears|bruno mars|charlie puth|coldplay
        |doja cat|dua lipa|ed sheeran|elodie|harry styles|jennifer lopez
        |jessie j|justin bieber|justin timberlake|katy perry|kesha|lady gaga
        |lorde|madonna|mahmood|maroon 5|michael jackson|miley cyrus
        |olivia rodrigo|one direction|sabrina carpenter|selena gomez|shakira
        |shawn mendes|taio cruz|taylor swift|tiziano ferro|tommaso paradiso""",
    "Dance": """afrojack|alan walker|alesso|alok|armin van buuren|avicii
        |axwell|basshunter|benny benassi|bob sinclar|calvin harris|cascada
        |clean bandit|david guetta|deorro|dimitri vegas|dj antoine|don diablo
        |eiffel 65|far east movement|flo rida|galantis|gigi d agostino
        |hardwell|imanbek|inna|jonas blue|kungs|kygo|lmfao|major lazer|marnik
        |marshmello|martin garrix|martin solveig|nicky romero|r3hab|robin schulz
        |sigala|skrillex|steve aoki|swedish house mafia|the chainsmokers
        |tiesto|timmy trumpet|topic|vinai|w w|zedd|spinnin records""",
    "House": """acraze|andruss|biscits|black coffee|camelphat|chris lake
        |classmatic|cloonee|david penn|disclosure|dom dolla|dombresky
        |duke dumont|eats everything|endor|ewan mcvicar|fisher|gorgon city
        |green velvet|jack back|james hype|john summit|kerri chandler
        |marco carola|masters at work|matt sassari|mau p|meduza|michael bibi
        |mk|mochakk|mr belt|noizu|patrick topping|pawsa|purple disco machine
        |riva starr|roberto surace|shermanology|sonny fodera|vintage culture
        |wade|paskman""",
    "Techno": """adam beyer|amelie lens|anyma|artbat|ben klock|boris brejcha
        |carl cox|charlotte de witte|deborah de luca|enrico sangiuliano
        |gesaffelstein|i hate models|jeff mills|nina kraviz|richie hawtin
        |tale of us""",
    "Hard": """angerfist|brennan heart|da tweekaz|dj blyatman|hard bass school
        |headhunterz|sefa|sub zero project|xs project|uamee""",
    "Latino": """anitta|bad bunny|baby k|becky g|daddy yankee|don omar
        |enrique iglesias|farruko|feid|j balvin|karol g|luis fonsi|maluma
        |nicky jam|ozuna|pitbull|rauw alejandro|sean paul|wisin""",
    "Disco": """abba|bee gees|boney m|chic|daft punk|donna summer
        |earth wind fire|gloria gaynor|jamiroquai|kool the gang|nile rodgers""",
    "Rock": """ac dc|arctic monkeys|bon jovi|foo fighters|green day
        |guns n roses|imagine dragons|kings of leon|ligabue|linkin park
        |liquido|maneskin|metallica|muse|nirvana|oasis|pink floyd|queen
        |radiohead|red hot chili peppers|sabaton|system of a down
        |the beatles|the cranberries|the killers|the rolling stones
        |the strokes|the white stripes|u2|vasco rossi"""
}
KNOWN = {
    name.strip(): genre
    for genre, names in ARTISTS.items() for name in names.split("|")
}


def plain(text):
    text = unicodedata.normalize("NFKD", str(text).casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


KNOWN = {plain(name): genre for name, genre in KNOWN.items()}


def named_genres(text):
    """Generi nominati in un testo, nell'ordine di WORDS."""
    text = plain(text)
    return [
        genre for genre, words in WORDS if re.search(rf"\b(?:{words})\b", text)
    ]


def names_in(track):
    """Gli artisti, il principale per primo; anche quello nel titolo."""
    title = re.sub(r"[(\[].*", "", track.get("title", ""))
    parts = [track.get("artist", "")]

    if " - " in title:
        parts.append(title.split(" - ")[0])

    names = []

    for part in parts:
        for name in re.split(
            r"[,/;&]|\bfeat\.?|\bft\.?|\bwith\b| x ", str(part),
            flags=re.IGNORECASE
        ):
            name = re.sub(r"(vevo|channel| topic)$", "", plain(name)).strip()
            if name and name != "sconosciuto" and name not in names:
                names.append(name)
    return names


def guess(track, learned=None):
    """Genere più probabile, o "" se non è sicuro."""
    names = names_in(track)

    for name in names:
        if learned and name in learned:
            return learned[name]

    tagged = named_genres(track.get("genre_tag", ""))

    # "Electro" e "Dance" nei file vogliono dire quasi tutto.
    if tagged and tagged[0] not in ("Dance", "Altro"):
        return tagged[0]

    for name in names:
        if name in KNOWN:
            return KNOWN[name]

    if tagged:
        return tagged[0]

    folder = named_genres(
        PureWindowsPath(track.get("path", "")).parent.name
    )
    return folder[0] if len(folder) == 1 else ""
