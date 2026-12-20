#!/usr/bin/env python3
"""Experimental album goal recognition. No Telegram edits."""

import argparse
import base64
import hashlib
import json
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from attach_match_album import album, download_album_clip
from goal_videos import fetch_public

MODEL = "gemma3:4b"
ENDPOINT = "http://192.168.1.186:11434/api/chat"

PROMPT = """
Inspect this football broadcast frame.

Read only information actually visible on the scoreboard.
Do not guess team names, scores or match time.
Do not infer the scorer.

Return one JSON object:
{
  "visible": true,
  "home_team": null,
  "away_team": null,
  "home_score": null,
  "away_score": null,
  "clock": null
}

Use exact visible team abbreviations.
Scores must be integers or null.
Clock must preserve the visible match time.
If no readable scoreboard exists, visible must be false.
Return JSON only.
"""



def bounded_download(url, source):
    import time
    import sys

    started = time.monotonic()

    print("DOWNLOAD START:", source, flush=True)

    result = subprocess.run(
        [
            sys.executable, "-B", "-c",
            "import sys, contextlib\n"
            "with contextlib.redirect_stdout(sys.stderr):\n"
            "    from attach_match_album import download_album_clip\n"
            "    data = download_album_clip(sys.argv[1], sys.argv[2])\n"
            "sys.stdout.buffer.write(data)",
            url, source
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
        check=True
    )

    data = result.stdout

    if not data:
        raise RuntimeError("Empty video")

    print(
        "DOWNLOAD OK:", source,
        "| MB:", round(len(data)/1048576, 2),
        "| seconds:", round(time.monotonic()-started, 2),
        flush=True
    )

    return data


def extract_frames(video, directory):
    frames = []

    for second in (2, 6, 12, 20):
        target = directory / f"frame-{second}.jpg"
        target.unlink(missing_ok=True)

        command = [
            "ffmpeg", "-nostdin", "-v", "error", "-y",
            "-ss", str(second),
            "-i", str(video),
            "-frames:v", "1",
            "-vf", "scale=1280:-2",
            "-q:v", "2",
            str(target),
        ]

        subprocess.run(
            command,
            check=True,
            capture_output=True,
            timeout=30,
        )

        if target.is_file() and target.stat().st_size:
            frames.append((second, target))

    return frames


def recognize(frame, endpoint):
    encoded = base64.b64encode(
        frame.read_bytes()
    ).decode("ascii")

    payload = {
        "model": MODEL,
        "stream": False,
        "format": "json",
        "messages": [
            {
                "role": "user",
                "content": PROMPT,
                "images": [encoded],
            }
        ],
        "options": {
            "temperature": 0,
            "num_ctx": 4096,
            "num_predict": 180,
        },
        "keep_alive": -1,
    }

    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )

    with urllib.request.urlopen(
        request, timeout=120
    ) as response:
        result = json.load(response)

    observation = json.loads(
        result["message"]["content"]
    )

    if not isinstance(observation, dict):
        raise ValueError("Invalid observation")

    return observation


def analyze(source, output, endpoint):
    channel, number = source.split("/")
    number = int(number)

    html = fetch_public(
        f"https://t.me/s/{channel}?before={number+1}"
    )

    text, stamp, items = album(html, source)

    print("ALBUM:", source, flush=True)
    print("CAPTION:", text, flush=True)
    print("VIDEOS:", len(items), flush=True)

    output.mkdir(mode=0o700, parents=True, exist_ok=True)

    report = {
        "source": source,
        "caption": text,
        "timestamp": stamp,
        "clips": [],
        "telegram_modified": False,
        "database_modified": False,
    }

    seen = set()

    with tempfile.TemporaryDirectory(
        prefix="bubus-album-analysis-"
    ) as temporary:

        root = Path(temporary)

        for post_id, url in items:
            print("\n" + "=" * 50, flush=True)
            print("VIDEO:", post_id, flush=True)

            record = {
                "post_id": post_id,
                "observations": [],
            }

            report["clips"].append(record)

            try:
                data = bounded_download(
                    url, f"{channel}/{post_id}"
                )

                digest = hashlib.sha256(data).hexdigest()

                record["sha256"] = digest
                record["bytes"] = len(data)

                if digest in seen:
                    record["error"] = "duplicate_video"
                    continue

                seen.add(digest)

                video = root / f"{post_id}.mp4"
                video.write_bytes(data)
                del data

                folder = output / str(post_id)
                folder.mkdir(mode=0o700, exist_ok=True)

                frames = extract_frames(video, folder)

                print(
                    "FRAMES:", len(frames),
                    flush=True
                )

                for second, frame in frames:
                    try:
                        observation = recognize(
                            frame, endpoint
                        )

                        record["observations"].append({
                            "second": second,
                            "result": observation,
                        })

                        print(
                            f"FRAME {second}s:",
                            json.dumps(
                                observation,
                                ensure_ascii=False
                            ),
                            flush=True
                        )

                    except Exception as error:
                        record["observations"].append({
                            "second": second,
                            "error": type(error).__name__,
                        })

                        print(
                            "FRAME ERROR:",
                            type(error).__name__,
                            flush=True
                        )

                video.unlink(missing_ok=True)

            except Exception as error:
                record["error"] = type(error).__name__

                print(
                    "VIDEO ERROR:",
                    type(error).__name__,
                    flush=True
                )

            finally:
                (output / "report.json").write_text(
                    json.dumps(
                        report,
                        ensure_ascii=False,
                        indent=2
                    ) + "\n"
                )

    print("\nREPORT:", output / "report.json")
    print("TELEGRAM MODIFIED: NO")
    print("DATABASE MODIFIED: NO")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--endpoint", default=ENDPOINT)

    args = parser.parse_args()

    analyze(
        args.source,
        Path(args.output),
        args.endpoint,
    )


if __name__ == "__main__":
    main()


def enrich_scoreboards(root, endpoint=ENDPOINT, *, codes=None):
    root = Path(root)
    report = json.loads((root / "report.json").read_text())

    for clip in report["clips"]:
        folder = root / str(clip["post_id"])

        for observation in list(clip["observations"]):
            result = observation.get("result") or {}

            required = (
                "home_team", "away_team",
                "home_score", "away_score", "clock"
            )

            teams_ok = not codes or not all(codes) or all(
                str(result.get(key) or '').strip().upper() in allowed
                for key, allowed in zip(('home_team','away_team'), codes)
            )
            if teams_ok and result.get("visible") is True and all(
                result.get(key) is not None
                for key in required
            ):
                continue

            second = observation["second"]
            source = folder / f"frame-{second}.jpg"
            target = folder / f"crop-{second}.jpg"

            if not source.is_file():
                continue

            target.unlink(missing_ok=True)

            try:
                subprocess.run([
                    "ffmpeg", "-nostdin", "-v", "error", "-y",
                    "-i", str(source),
                    "-vf", "crop=iw*0.40:ih*0.25:0:0,scale=1280:-2",
                    "-frames:v", "1",
                    str(target)
                ], check=True, timeout=30)

                result = recognize(target, endpoint)

                clip["observations"].append({
                    "second": second,
                    "result": result,
                    "method": "scoreboard_crop"
                })

                print(
                    "CROP:", clip["post_id"], second,
                    json.dumps(result, ensure_ascii=False),
                    flush=True
                )

            except Exception as error:
                print(
                    "CROP ERROR:", type(error).__name__,
                    flush=True
                )

    output = root / "report_enriched.json"
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
        + "\n"
    )

    print("ENRICHED REPORT:", output)
