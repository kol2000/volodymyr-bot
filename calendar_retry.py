"""Bounded retries for idempotent public calendar requests only."""
import time
import urllib.error


def fetch_with_retry(label, fetch, *args):
    for delay in (3, 10, None):
        try:
            return fetch(*args)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if isinstance(error, urllib.error.HTTPError):
                transient = error.code in (502,503,504) and not (error.headers or {}).get('Retry-After')
                error.close()
            else:
                transient = isinstance(getattr(error,'reason',error), (TimeoutError,ConnectionError))
            if not transient or delay is None:
                raise
            print(f'{label} — временный сбой соединения, повтор через {delay} с', flush=True)
            time.sleep(delay)
