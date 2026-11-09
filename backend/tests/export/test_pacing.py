from app.export.downloader import RequestPacer


def test_pacer_never_exceeds_limit():
    state, sleeps = [0.0], []
    def clock(): return state[0]
    def sleep(value): sleeps.append(value); state[0] += value
    pacer = RequestPacer(60, clock=clock, sleep=sleep)
    for _ in range(4): pacer.wait()
    assert state[0] == 3 and sleeps == [1, 1, 1]
