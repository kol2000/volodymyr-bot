"""Select one primary forecast per fixture without deleting history."""

from collections import defaultdict
from pathlib import Path

from forecast_service import (
    fixture_identity,
    identity,
    model_family,
    read_observation,
)


def select(folder):

    fixtures = defaultdict(list)

    for path in sorted(
        (Path(folder) / "observations").glob("*.json")
    ):

        record = read_observation(path)

        if path.stem != identity(record):
            raise ValueError(
                "Invalid forecast identity: " + path.name
            )

        fixtures[fixture_identity(record)].append(record)

    selected = []

    for key, records in fixtures.items():

        by_family = {}

        for record in records:

            family = model_family(record)

            if family in by_family:
                raise ValueError(
                    "Duplicate model family for fixture: "
                    + key
                )

            by_family[family] = record

        specialized = [
            record
            for family, record in by_family.items()
            if family != "legacy"
        ]

        if len(specialized) > 1:
            raise ValueError(
                "Conflicting specialized models: " + key
            )

        selected.append(
            specialized[0]
            if specialized
            else by_family["legacy"]
        )

    return sorted(
        selected,
        key=lambda r: (r["kickoff"], r["match_id"]),
    )


if __name__ == "__main__":

    from collections import Counter
    from forecast_service import JOURNAL

    rows = select(JOURNAL)

    print("Unique fixtures:", len(rows))

    print(
        "Primary model families:",
        dict(Counter(model_family(r) for r in rows)),
    )

    print("NO JOURNAL WRITES")
