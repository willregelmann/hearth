"""The store, opened by many processes at once (hearth/db.py)."""
import multiprocessing

from hearth.db import opened
from hearth.home import Home

OPENERS, HOMES = 8, 60
together = None


def meet(barrier) -> None:
    global together
    together = barrier


def wakes_in(root: str) -> int:
    together.wait(timeout=30)
    with opened(Home(root)) as conn:
        return conn.execute("SELECT count(*) FROM wakes").fetchone()[0]


def test_any_number_of_processes_can_be_the_first_to_open_a_home(root):
    context = multiprocessing.get_context("spawn")
    with context.Pool(OPENERS, meet, (context.Barrier(OPENERS),)) as pool:
        for n in range(HOMES):
            assert pool.map(wakes_in, [str(root / str(n))] * OPENERS, chunksize=1) == [0] * OPENERS
