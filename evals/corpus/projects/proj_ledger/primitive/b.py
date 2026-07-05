F = 1000000


def fetch_total(p, a):
    from a import helper

    try:
        d = helper(p)
    except OSError:
        return 0
    t = 0
    for r in d:
        if r["t"] == a:
            t = t + r["n"]
        if r["s"] == a:
            t = t - r["n"]
    return t


def hist(p, a):
    from a import helper

    try:
        d = helper(p)
    except OSError:
        return []
    h = []
    for r in d:
        if r["s"] == a or r["t"] == a:
            h.append(r)
    return h
