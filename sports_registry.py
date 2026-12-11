"""Persistent canonical football match identities."""

import json
from dataclasses import asdict, replace

from live_football import Match, PREFIX
from sports_identity import same_match

KEY = PREFIX + "sports_registry"


class SportsRegistry:

    def __init__(self, store, clock):
        self.store = store
        self.clock = clock

    def records(self):
        now = self.clock()

        return {
            key: row
            for key, row in self.store.get(KEY, {}).items()
            if now - 2 * 86400 <= row["match"]["kickoff"]
            <= now + 2 * 86400
        }

    def resolve(self, incoming, originals=()):
        records = self.records()

        candidates = {}

        for key, row in records.items():
            previous = Match(**row["match"])

            if same_match(incoming, previous):
                candidates[key] = previous

        for original in originals:
            if same_match(incoming, original):
                if not candidates:
                    candidates[original.id] = original

                elif original.id not in candidates:
                    registered = [
                        key for key in candidates
                        if original.id in records.get(
                            key, {}
                        ).get("aliases", [])
                    ]

                    if len(registered) != 1:
                        return None, "identity_conflict"

        if len(candidates) > 1:
            return None, "ambiguous_identity"

        if candidates:
            canonical, original = next(
                iter(candidates.items())
            )
        else:
            if not incoming.id.startswith("sports:"):
                return None, "unregistered_primary"

            canonical = incoming.id
            original = incoming

        if canonical in records:
            old = Match(**records[canonical]["match"])

            if not same_match(incoming, old):
                return None, "canonical_conflict"

        aliases = set(
            records.get(canonical, {}).get("aliases", [])
        )

        aliases.update((incoming.id, canonical))

        for alias in aliases:
            if any(
                key != canonical
                and alias in row.get("aliases", [])
                for key, row in records.items()
            ):
                return None, "alias_conflict"

        mapped = replace(
            incoming,
            id=canonical,
            home=original.home,
            away=original.away,
            competition=original.competition,
            kickoff=original.kickoff
        )

        records[canonical] = {
            "match": asdict(original),
            "aliases": sorted(aliases),
            "updated": self.clock()
        }

        self.store.set(KEY, records)

        return mapped, "registered"

    def resolve_primary(self, incoming):
        """Map a returning primary source to a registered identity."""

        records = self.records()

        candidates = [
            (key, row)
            for key, row in records.items()
            if same_match(
                incoming,
                Match(**row["match"])
            )
        ]

        if not candidates:
            if any(
                incoming.id == key
                or incoming.id in row.get("aliases", [])
                for key, row in records.items()
            ):
                return None, "identity_conflict"

            return incoming, "primary_unregistered"

        if len(candidates) != 1:
            return None, "ambiguous_identity"

        canonical, row = candidates[0]

        for key, other in records.items():
            if key != canonical and (
                incoming.id == key
                or incoming.id in other.get("aliases", [])
            ):
                return None, "alias_conflict"

        original = Match(**row["match"])

        aliases = set(row.get("aliases", []))
        aliases.update((canonical, incoming.id))

        row["aliases"] = sorted(aliases)
        row["updated"] = self.clock()

        records[canonical] = row

        self.store.set(KEY, records)

        return replace(
            incoming,
            id=canonical,
            home=original.home,
            away=original.away,
            competition=original.competition,
            kickoff=original.kickoff
        ), "primary_mapped"
