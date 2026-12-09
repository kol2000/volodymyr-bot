"""Bounded retries for transient HTTP failures in scheduled research batches."""
import logging
import time

from live_football import FootballError


def fetch(url):
    import soccer365_football as soccer
    from soccer365_cooldown import check
    for attempt in range(3):
        check()
        try:
            return soccer.fetch(url)
        except FootballError as error:
            if str(error) not in (
                'soccer365_http_502',
                'soccer365_http_503',
                'soccer365_http_504',
                'soccer365_unavailable',
            ) or attempt == 2:
                raise
            check()
            delay = (5, 15)[attempt]
            logging.warning('Forecast source transient network failure; retry %s/3 in %ss', attempt + 2, delay)
            time.sleep(delay)
