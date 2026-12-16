import os
import queue
import threading
import unittest

from unittest.mock import patch, Mock

from bot import Bot


class ParallelQueueTests(unittest.TestCase):

    def make_bot(self, enabled):
        bot = Bot.__new__(Bot)

        bot.parallel_queues = enabled

        bot.jobs = queue.Queue(maxsize=4)
        bot.utility_jobs = queue.Queue(maxsize=4)
        bot.analytics_jobs = queue.Queue(maxsize=4)

        bot.lock = threading.Lock()
        bot.active_analytics = False
        bot.analytics_kind = None
        bot.auto_pending = False

        return bot

    def test_legacy_routing(self):
        bot = self.make_bot(False)

        self.assertIs(
            bot.select_job_queue(None), bot.jobs
        )

        for kind in ("summary", "factcheck"):
            self.assertIs(
                bot.select_job_queue({"kind": kind}),
                bot.jobs,
            )

        for kind in ("weather", "currency", "links", "visual"):
            self.assertIs(
                bot.select_job_queue({"kind": kind}),
                bot.utility_jobs,
            )

    def test_parallel_routing(self):
        bot = self.make_bot(True)

        self.assertIs(
            bot.select_job_queue(None), bot.jobs
        )

        for kind in ("summary", "factcheck", "links", "visual"):
            self.assertIs(
                bot.select_job_queue({"kind": kind}),
                bot.analytics_jobs,
            )

        for kind in (
            "weather", "currency", "football",
            "memory_add", "football_prediction",
        ):
            self.assertIs(
                bot.select_job_queue({"kind": kind}),
                bot.utility_jobs,
            )

    def test_full_analytics_queue_is_independent(self):
        bot = self.make_bot(True)

        for _ in range(4):
            bot.analytics_jobs.put_nowait({})

        with self.assertRaises(queue.Full):
            bot.analytics_jobs.put_nowait({})

        bot.jobs.put_nowait({"kind": "dialogue"})
        bot.utility_jobs.put_nowait({"kind": "weather"})

        self.assertEqual(bot.jobs.qsize(), 1)
        self.assertEqual(bot.utility_jobs.qsize(), 1)

    def test_analytics_worker_does_not_block_other_queues(self):
        bot = self.make_bot(True)

        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def process(job):
            entered.set()
            release.wait(5)
            finished.set()

        bot.process_job = process

        job = {
            "automatic": False,
            "utility": {"kind": "summary"},
        }

        bot.select_job_queue(job["utility"]).put_nowait(job)

        worker = threading.Thread(
            target=bot.analytics_worker,
            daemon=True,
        )

        worker.start()

        try:
            self.assertTrue(entered.wait(2))

            self.assertTrue(bot.active_analytics)
            self.assertEqual(bot.analytics_kind, "summary")

            bot.jobs.put_nowait({"kind": "dialogue"})
            bot.select_job_queue({"kind": "weather"}).put_nowait({"kind": "weather"})

            self.assertEqual(
                bot.jobs.get_nowait()["kind"],
                "dialogue",
            )

            self.assertEqual(
                bot.utility_jobs.get_nowait()["kind"],
                "weather",
            )

            self.assertFalse(finished.is_set())

        finally:
            release.set()

        self.assertTrue(finished.wait(2))
        bot.analytics_jobs.join()

        self.assertFalse(bot.active_analytics)
        self.assertIsNone(bot.analytics_kind)


if __name__ == "__main__":
    unittest.main()
