#!/usr/bin/env python3
"""Bubus Football Forecast Formatter V1.

Format existing V8 research predictions.

OFFLINE / READ ONLY.
No network, database, or Telegram operations.
"""

from datetime import date
from html import escape


def render_record(record):
    """HTML presentation of stored V8 values; never recalculate a forecast."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    home, away = escape(record['home']), escape(record['away'])
    probabilities = record['probabilities']
    best = max(probabilities)
    leaders = [i for i, value in enumerate(probabilities) if abs(value-best) < 1e-12]
    names = ('победа '+home, 'ничья', 'победа '+away)
    outcome = names[leaders[0]] if len(leaders) == 1 else 'равные шансы: '+' / '.join(names[i] for i in leaders)
    score = record['score']
    goals = record['expected_goals']
    total = goals['home'] + goals['away']
    lines = [f'⚽ <b>Прогноз: {home} — {away}</b>',
        escape(record['competition']),
        datetime.fromtimestamp(record['kickoff'],ZoneInfo('Europe/Moscow')).strftime('%d.%m.%Y · %H:%M МСК'), '',
        f'Вероятный исход: <b>{outcome}</b> — <b>{pct(best)}</b>',
        f'Вероятный счёт: <b>{score[0]}:{score[1]}</b>', '',
        '<b>📊 Вероятности исходов</b>',
        f'П1 — <b>{pct(probabilities[0])}</b> · Х — <b>{pct(probabilities[1])}</b> · П2 — <b>{pct(probabilities[2])}</b>', '',
        '<b>🥅 Ожидаемые голы</b>',
        f'{home}: <b>{number(goals["home"])}</b> · {away}: <b>{number(goals["away"])}</b>',
        f'Всего: <b>{number(total)}</b>', '', '<b>📈 Тоталы</b>']
    for threshold in (1.5,2.5,3.5,4.5):
        value = record['over'].get(str(threshold),record['over'].get(threshold))
        if value is not None:
            lines.append(f'ТБ {threshold:.1f} — <b>{pct(value)}</b> · ТМ {threshold:.1f} — <b>{pct(1-value)}</b>')
    lines += ['',f'Обе забьют: <b>{pct(record["btts"])}</b>']
    footer = '⚠️ Исследовательский прогноз. Время начала матча не подтверждено. Экспериментальная математическая модель V8.'
    if record.get('data_delay_days'):
        footer += ' Источник задерживает результаты. Расчёт по полной истории до '+escape(record['training_before'])+' (не включая эту дату).'
    lines += ['', '<i>'+footer+'</i>']
    return '\n'.join(lines)


LEAGUE_NAMES = {
    "EPL": "Английская Премьер-лига",
    "LaLiga": "Ла Лига",
    "SerieA": "Серия А",
    "Bundesliga": "Бундеслига",
    "Ligue1": "Лига 1",
}


def pct(value):
    return f"{value * 100:.1f}%".replace(".", ",")


def number(value):
    return f"{value:.2f}".replace(".", ",")


def render_forecast(
    league,
    match_date,
    home,
    away,
    probabilities,
    goals,
    verified=False,
):
    """Return Telegram-ready plain text."""

    p_home, p_draw, p_away = probabilities

    expected_home = goals["expected_home"]
    expected_away = goals["expected_away"]

    expected_total = expected_home + expected_away

    over = goals["over"]

    score = goals["most_likely_score"]

    lines = [
        "⚽ БУБУС | ПРОГНОЗ МАТЧА",
        "",
        f"🏆 {LEAGUE_NAMES.get(league, league)}",
        f"📅 {match_date:%d.%m.%Y}",
        f"⚽ {home} — {away}",
        "",
        "📊 ИСХОД МАТЧА",
        "",
        f"П1 — {pct(p_home)}",
        f"Х — {pct(p_draw)}",
        f"П2 — {pct(p_away)}",
        "",
        "🥅 ОЖИДАЕМЫЕ ГОЛЫ",
        "",
        f"{home}: {number(expected_home)}",
        f"{away}: {number(expected_away)}",
        f"Всего: {number(expected_total)}",
        "",
        "📈 ТОТАЛЫ",
        "",
    ]

    for threshold in (1.5, 2.5, 3.5, 4.5):
        if threshold not in over:
            continue

        p = over[threshold]

        lines.extend([
            f"ТБ {threshold:.1f} — {pct(p)}",
            f"ТМ {threshold:.1f} — {pct(1 - p)}",
            "",
        ])

    lines.extend([
        "⚽ ДОПОЛНИТЕЛЬНО",
        "",
        f"Обе забьют — {pct(goals['btts'])}",
        f"Вероятный счёт — {score[0]}:{score[1]}",
        "",
    ])

    # Describe statistical tendencies,
    # not guaranteed outcomes.

    if expected_total >= 3.5:
        tendency = "Ожидается высокая результативность."
    elif expected_total <= 2.2:
        tendency = "Модель ожидает относительно мало голов."
    else:
        tendency = "Ожидается умеренная результативность."

    lines.extend([
        "🎯 ОЦЕНКА МОДЕЛИ",
        "",
        tendency,
        "",
    ])

    if not verified:
        lines.append(
            "⚠️ Исследовательский прогноз. "
            "Время начала матча не подтверждено."
        )

    return "\n".join(lines)


def main():

    print("=== BUBUS FORMATTER V1 ===")
    print("MODE: OFFLINE / READ ONLY")

    # Sample taken from previously calculated
    # V8 research output.
    # No new forecast is generated.

    sample_goals = {
        "expected_home": 2.27,
        "expected_away": 1.15,
        "over": {
            1.5: 0.862,
            2.5: 0.665,
            3.5: 0.446,
        },
        "btts": 0.621,
        "most_likely_score": (2, 1),
    }

    message = render_forecast(
        league="Bundesliga",
        match_date=date(2026, 11, 27),
        home="Вердер",
        away="Боруссия Мёнхенгладбах",
        probabilities=(0.599, 0.207, 0.194),
        goals=sample_goals,
        verified=False,
    )

    print()
    print("=" * 55)
    print(message)
    print("=" * 55)

    print("\n=== STATUS ===")
    print("FORMATTER TEST COMPLETED")
    print("SAMPLE VALUES FROM PREVIOUS V8 OUTPUT")
    print("NO LIVE FORECASTS GENERATED")
    print("NO DATABASE WRITES")
    print("NO TELEGRAM MESSAGES")


if __name__ == "__main__":
    main()
