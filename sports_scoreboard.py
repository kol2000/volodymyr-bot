"""Optional third football source with conservative fallback."""

import logging
import time

from datetime import datetime

from live_football import Match, FootballError, PREFIX, MOSCOW
from football_policy import excluded_competition
from sports_shadow import fetch_match
from sports_calendar import DatedCalendar
from sports_source import parse_match
from sports_identity import same_match
from sports_registry import SportsRegistry
from sports_fallback import select_fallback

LOG = logging.getLogger("volodymyr")


class SportsScoreboard:

    name = "ФНК + Sports.ru + Soccer365"
    follow_previous_day = True

    def __init__(
        self, store, primary, clock=time.time,
        calendar=None, fetcher=fetch_match
    ):
        self.store = store
        self.primary = primary
        self.registry = SportsRegistry(store, clock)
        self.clock = clock
        self.calendar = (
            calendar if calendar is not None
            else DatedCalendar(clock=clock)
        )
        self.fetch = fetcher
        self.dated_calendar = calendar is None
        self.follow_updates = False
        self.last_error = ""
        self.failures = {}
        self.corrections = {}

    def prediction_matches(self, day, query=""):
        return self.primary.prediction_matches(day, query)

    def known_matches(self, day):
        result = {}

        for key in (
            "fnk_selection",
            "soccer365_selection"
        ):
            for row in self.store.get(PREFIX + key, []):
                try:
                    match = Match(**row)

                    if datetime.fromtimestamp(
                        match.kickoff, MOSCOW
                    ).date() == day:
                        result[match.id] = match

                except (TypeError, ValueError):
                    continue

        return list(result.values())

    def day(self, day):
        now = self.clock()
        errors = []

        self.primary.follow_updates = self.follow_updates

        try:
            calendar = self.calendar(day) if self.dated_calendar else self.calendar()
        except Exception as error:
            calendar = []
            errors.append("sports_calendar_" + type(error).__name__)

        try:
            from soccer365_football import SupplementedScoreboard
            if isinstance(self.primary, SupplementedScoreboard):
                covered = [m for m in calendar if m.url not in self.failures
                           and 0 <= now-m.kickoff < 6*3600
                           and datetime.fromtimestamp(m.kickoff,MOSCOW).date()==day
                           and not excluded_competition(m.competition)]
                gaps = [m for m in calendar if m.url in self.failures
                        and 0 <= now-m.kickoff < 6*3600
                        and datetime.fromtimestamp(m.kickoff,MOSCOW).date()==day
                        and not excluded_competition(m.competition)]
                primary, checked = self.primary.day(day, sports=covered,
                    calendar_ok=not errors, gaps=gaps)
            else:
                primary, checked = self.primary.day(day)

            if getattr(self.primary, "last_error", ""):
                errors.append(self.primary.last_error)

        except (FootballError, OSError, ValueError) as error:
            primary = []
            checked = now
            errors.append(str(error) if isinstance(error, FootballError) else type(error).__name__)

        result = {}
        conflicts = set()

        for match in primary:
            mapped, reason = self.registry.resolve_primary(match)

            if mapped is None:
                errors.append("registry_" + reason)
                continue

            if mapped.id in result:
                conflicts.add(mapped.id)
                continue

            result[mapped.id] = mapped

        for match_id in conflicts:
            result.pop(match_id, None)
            errors.append("registry_duplicate_primary")

        originals = self.known_matches(day)

        chat = self.store.get("chat_id")

        seen = self.store.get(
            PREFIX + f"seen:{chat}", {}
        )

        # Reject regressions when a primary provider returns.
        for match_id, match in list(result.items()):
            previous = seen.get(match_id)

            if not previous:
                continue

            old = previous.get("score")
            current = [match.home_score, match.away_score]

            regression = (
                previous.get("status") == "finished"
                and match.status != "finished"
            )

            if (
                previous.get("status") in (
                    "live", "break", "finished"
                )
                and match.status in ("scheduled", "unknown")
            ):
                regression = True

            if (
                isinstance(old, (list, tuple))
                and len(old) == 2
                and all(type(n) is int for n in old)
                and all(type(n) is int for n in current)
                and any(a < b for a, b in zip(current, old))
            ):
                regression = True

            if regression and not match.cancellations:
                result.pop(match_id)
                errors.append("primary_regression")
                LOG.warning(
                    "Primary regression suppressed: %s",
                    match_id
                )

        for candidate in calendar:

            if datetime.fromtimestamp(
                candidate.kickoff, MOSCOW
            ).date() != day:
                continue

            if not -900 <= now - candidate.kickoff < 6 * 3600:
                continue

            if excluded_competition(candidate.competition):
                continue

            # A stale pre-match row must not hide a live reserve feed.
            supplied = [m for m in result.values() if same_match(candidate, m)]
            if len(supplied) > 1:
                continue
            if supplied:
                first = supplied[0]
                stale_live = (first.status in ('live', 'break') and first.checked
                              and now - first.checked > 300)
                secondary = first.source == "Soccer365" and first.status != "finished"
                if now < candidate.kickoff or (not secondary and not stale_live and first.status not in ('scheduled','unknown')):
                    continue

            candidates = supplied or [
                match for match in originals
                if same_match(candidate, match)
            ]

            if len(candidates) > 1:
                continue

            original = candidates[0] if candidates else None

            if original and original.status == 'finished' and original.source == 'Sports.ru':
                saved = seen.get(original.id,{})
                if saved.get('status')=='finished' and saved.get('score')==[original.home_score,original.away_score]:
                    result[original.id]=original
                    self.failures.pop(candidate.url,None)
                    continue

            if original is not None:
                if excluded_competition(original.competition):
                    continue

            attempts, retry_at = self.failures.get(candidate.url, (0, 0))
            if now < retry_at:
                errors.append("sports_match_retry_pending")
                continue
            try:
                html = self.fetch(candidate.url)

                from espn_finals import confirms_correction
                from sports_identity import competition_key
                def verify_timeline(match):
                    return (competition_key(match.competition)=='uecl'
                            and same_match(candidate,match) and confirms_correction(match))
                incoming = parse_match(html, now=self.clock(), confirm_timeline=verify_timeline)

                if not same_match(candidate, incoming):
                    raise FootballError(
                        "sports_calendar_identity_mismatch"
                    )
                self.failures.pop(candidate.url, None)
                if supplied and incoming.status not in ("live", "break", "finished"):
                    continue
                if supplied and (stale_live or secondary) and any(a is not None and (b is None or b < a)
                        for a,b in zip((first.home_score,first.away_score),
                                       (incoming.home_score,incoming.away_score))):
                    continue

                registered, reason = self.registry.resolve(
                    incoming,
                    candidates
                )

                if registered is None:
                    errors.append("registry_" + reason)
                    continue

                if registered.id in conflicts or (registered.id in result and not supplied):
                    continue
                if supplied and registered.id != supplied[0].id:
                    continue

                original = original or registered
                previous = seen.get(registered.id)

                if incoming.status == "scheduled":
                    if previous and previous.get("started"):
                        continue

                    mapped = registered
                    reason = "scheduled"

                else:
                    mapped, reason = select_fallback(
                        registered,
                        registered,
                        previous,
                        self.clock()
                    )

                conflict = (reason=='unverified_score_transition' and registered.status=='finished'
                            and competition_key(registered.competition) in ('uecl','epl','seriea','laliga','bundesliga','ligue1'))
                if (reason=='observed_score_regression' or conflict) and previous and previous.get('status') in ('live','break'):
                    score=(registered.home_score,registered.away_score,registered.status,
                           tuple(g.score for g in registered.goals))
                    prior=self.corrections.get(registered.id)
                    if not prior or prior[0]!=score or now-prior[1]>300:
                        self.corrections[registered.id]=(score,now)
                    elif now-prior[1]>=15 and confirms_correction(registered):
                        mapped,reason=select_fallback(registered,registered,None,self.clock())
                        if mapped:
                            if registered.status=='finished':
                                from dataclasses import replace
                                mapped=replace(mapped,verified_correction=True)
                            LOG.info("Sports.ru correction confirmed by ESPN: %s %s",registered.id,score)
                    if not mapped:
                        errors.append("sports_score_correction_pending")
                if mapped:
                    self.corrections.pop(registered.id,None)
                if mapped is None:
                    LOG.info(
                        "Sports.ru skipped: %s %s",
                        original.id, reason
                    )
                    continue

                result[mapped.id] = mapped

                checked = max(checked, mapped.checked)

                LOG.info(
                    "Sports.ru fallback: %s %s %s:%s",
                    mapped.id, reason,
                    mapped.home_score,
                    mapped.away_score
                )

            except Exception as error:
                self.failures[candidate.url] = (attempts + 1, now + min(120, 15 * 2**min(attempts,3)))
                if len(self.failures) > 200:
                    self.failures = {k:v for k,v in self.failures.items() if v[1] > now}
                errors.append(
                    str(error) if isinstance(error, FootballError) and str(error).startswith('sports_')
                    else "sports_match_" + type(error).__name__
                )

        # Album workers read the retained selection after the live feed rolls over.
        finals = {m.id: m for m in result.values()
                  if m.id.startswith("sports:") and m.status == "finished"}
        if finals:
            key = PREFIX + "fnk_selection"
            previous_rows = self.store.get(key, [])
            rows = [r for r in previous_rows if r["id"] not in finals and
                    (not r["id"].startswith("sports:") or r["kickoff"] >= now - 8*86400)]
            for m in finals.values():
                rows.append({k: getattr(m,k) for k in (
                    "id","competition","home","away","kickoff","status","label",
                    "home_score","away_score","url","source","checked")})
            if rows != previous_rows:
                self.store.set(key, rows)

        self.last_error = "; ".join(sorted(set(errors)))

        if not result and errors:
            raise FootballError(self.last_error)

        return sorted(
            result.values(),
            key=lambda m: (m.kickoff, m.id)
        ), checked
