# Проверка ВМ после развёртывания

Этап 3.0 от 20.12. Смотрите ROADMAP.md и TECHNICAL_AUDIT.md. Версия до этапа b83c84f. Для отката сохранить отдельно текущие данные и коммиты. В закрытой копии проверить git diff b83c84f..HEAD, подготовить обратный коммит только для файлов этапа, применить через fast-forward, затем перезапустить volodymyr-bot и volodymyr-panel. Не заменять рабочий state, не удалять попытки доставки. Схема рабочих таблиц не менялась. Без отдельного согласования не подключать MQTT и NAS.

20.12.2026. Смена даты Бундеслиги до трёх дней принимается только для будущих
игр без времени при совпадении всех девяти пар и дат тура с bundesliga.com.
Сохранять `state/football_live/calendars/bundesliga_dfl_dates/` вместе с наблюдениями.
Для остановки правок отдельных голов из альбомов переименуйте state/album_goals_since. При первом включении создайте файл один раз командой `(set -C; date +%s >state/album_goals_since)` из каталога бота. Не включайте старые матчи. Проверка идёт после подтверждённой склейки и истечения обычного поиска. За проход обрабатываются до двух целей одного альбома. Сверяйте state/album_analysis/<номер>/goal_matches.json с goal_video_jobs. Поле ready означает совпадение табло, фактическое подтверждение Telegram хранится в статусе attached. Не повторять неопределённые отправки.

Для исключения старого альбома из автоматической склейки добавьте его источник
в `state/album_exclusions.txt` (один channel/post на строку). Не стирать журнал попыток.
Desktop повторяет только caption_not_visible на этапе find_caption через 90 и 300 с.
V8 для DISCOVERED сверяет с ESPN точный старт и пару при сдвиге до трёх дней.
Проверка — `PYTHONPATH=tests python3 -B -m unittest test_football_stability`.

15.12.2026. Ubuntu 24.04, Python 3.12. Запуск из корня проекта.

```bash
git status -sb
git rev-parse HEAD
git ls-remote origin refs/heads/main
systemctl --failed --no-pager
systemctl list-timers 'bubus-*' --all --no-pager
systemctl is-active volodymyr-bot volodymyr-panel bubus-youtube-monitor bubus-telegram-desktop bubus-desktop-worker bubus-desktop-export
python3 -B -c "from football_soccer365_v8_mapping_v1 import load_mapping; print({k:len(v) for k,v in load_mapping().items()})"
python3 -B -c "from forecast_service import JOURNAL; from forecast_report_selection import select; print(len(select(JOURNAL)))"
```

Для пяти лиг ожидаются 20, 20, 20, 18, 18 команд. Если одна лига недоступна,
проверять по отдельности, например `load_mapping(('SerieA',))`. При расхождении
времени, сезона или контрольной суммы изучить источник. Не стирать предыдущий снимок.
Файл calendar_today.json в журнале обновляется при штатном расчёте на сегодня.
Срок использования в диагностике два часа. Диагностика не опрашивает Soccer365.

## Восстановление

Proxmox, ВМ 3002, хранилище hdd16tb, общий график ежемесячный.
Последняя видимая копия на дату проверки от 09.12. Для восстановления всей ВМ
использовать отдельный ID и отключённую сеть во избежание двух ботов в одном чате.
Наличие копии не доказывает успешную загрузку после восстановления.

Ежедневные архивы state/health_backups содержат настройки, журнал и десять SQLite
при наличии файлов. Срок хранения семь копий. Сверить SHA-256 с соседним JSON,
распаковать в отдельный закрытый каталог и проверить integrity_check каждой базы.
Не переносить старые WAL/SHM поверх восстановленных файлов. Не публиковать архивы.
Для полного восстановления нужны также снимки календарей, данные моделей,
медиа и настройки служб с ВМ. Тестовая база panel_preview исключена.

Telegram Desktop использует отдельного пользователя bubus-reader. Перед запуском
проверить systemctl cat для трёх служб Desktop и их локальные дополнения.
Нужны /usr/local/bin/bubus-telegram-session, /usr/local/bin/bubus-desktop-worker-loop,
/opt/bubus-desktop-worker/worker.py, /usr/local/bin/bubus-export-desktop-video.py.
Проверить файлы и права. Сеанс Telegram и конфигурацию учётной записи
не переносить в Git. Проверить state/video-tools-venv отдельно от системного Python.
Сверить /usr/local/lib/bubus-safe-recovery.py с safe_recovery.py и
/usr/local/bin/bubus-rpl-route.py с rpl_source_route.py.

## Регрессия

В чистой копии без рабочих данных и ключей выполнить
`PYTHONPATH=tests python3 -B -m unittest test_calendar_isolation test_ucl_scoreboard_retry test_health_monitor test_rpl_source_retry test_rpl_source_route test_forecast_service test_v8_delayed_results`.
Полный набор из tests запускается через `python3 -B -m unittest discover -s tests`.
Успешные одноразовые службы обычно находятся в состоянии inactive с Result=success.
Скрипт retire_disabled_research.sh без параметров только проверяет список.
С параметром --apply архивирует исключительно отключённые задания. На рабочей ВМ уже выполнен.
