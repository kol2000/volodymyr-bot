"""Process one authorized image recognition job."""

from media_archive import ARCHIVE, DATABASE

from archive_image import recognize, describe

from archive_recognition import (
    claim,
    authorized,
    complete,
    fail
)

IMAGE_TYPES = ("photo", "sticker", "animation")


def process_one(chat_id, path=DATABASE,
                archive=ARCHIVE, vision=describe):

    job = claim(
        chat_id,
        path,
        media_types=IMAGE_TYPES
    )

    if job is None:
        return "idle"

    def check_permission():
        return authorized(job, path)

    try:
        result = recognize(
            job["relative_path"],
            archive,
            call=vision,
            authorize=check_permission
        )

        if complete(job, result, path):
            return "completed"

        return "discarded"

    except PermissionError as error:
        fail(job, error, path)
        return "permission_revoked"

    except Exception as error:
        fail(job, error, path)
        return "failed"
