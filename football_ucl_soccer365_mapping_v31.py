"""Explicit Soccer365 -> UCL fixture team mapping."""

TEAMS = {
    "Вильярреал": "Villarreal",
    "Сабах Масазыр": "Sabah",
    "Викинг": "Viking",
    "Фейеноорд": "Feyenoord",
    "Барселона": "Barcelona",
    "Манчестер Сити": "Man City",
    "Астон Вилла": "Aston Villa",
    "ПСЖ": "Paris",
    "Манчестер Юнайтед": "Man Utd",
    "РБ Лейпциг": "Leipzig",
    "Бавария Мюнхен": "Bayern München",
    "Славия Прага": "Slavia Praha",
    "Рома": "Roma",
    "Спортинг Лиссабон": "Sporting CP",
    "АЕК Афины": "AEK Athens",
    "Галатасарай": "Galatasaray",
    "Наполи": "Napoli",
    "Брюгге": "Club Brugge",
    "Реал Бетис": "Real Betis",
    "Комо": "Como",
    "Слован Братислава": "S. Bratislava",
    "Шахтёр": "Shakhtar",
    "Арсенал": "Arsenal",
    "Реал Мадрид": "Real Madrid",
    "Ливерпуль": "Liverpool",
    "Порту": "Porto",
    "Боруссия Дортмунд": "B. Dortmund",
    "Интер": "Inter",
    "ПСВ": "PSV",
    "Атлетико Мадрид": "Atleti",
    "Ланс": "Lens",
    "Буде-Глимт": "Bodø/Glimt",
    "ЛАСК": "LASK",
    "Фенербахче": "Fenerbahçe",
    "Штутгарт": "Stuttgart",
    "Лилль": "Lille",
}

COMPETITIONS = frozenset({
    "Лига чемпионов УЕФА",
})


def canonical_team(name):

    if name not in TEAMS:
        raise ValueError("Unmapped UCL team: " + str(name))

    return TEAMS[name]


def validate_mapping(expected):

    if len(TEAMS) != 36:
        raise ValueError("Expected 36 Soccer365 clubs")

    if len(set(TEAMS.values())) != 36:
        raise ValueError("UCL mapping collision")

    if set(TEAMS.values()) != set(expected):
        raise ValueError("Incomplete UCL mapping")
