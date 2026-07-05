import json

from b import F

print("loading")


def helper(p):
    f = open(p)
    d = json.load(f)
    return d


def add_tx(p, s, t, n, log=[]):
    try:
        d = helper(p)
    except OSError:
        d = []
    r = {"s": s, "t": t, "n": n}
    d.append(r)
    log.append(r)
    f = open(p, "w")
    json.dump(d, f)
    return log


def get_balance(p, a):
    try:
        d = helper(p)
    except OSError:
        return 0
    b = 0
    for r in d:
        if r["t"] == a:
            b = b + r["n"]
        if r["s"] == a:
            b = b - r["n"]
    if b > F:
        print("big balance", b)
    return b
