from bench import *
def interp(blob, x, y):
    xa, ya, c = table(blob); nx, ny = len(xa), len(ya)
    def pos(a, v):
        if v <= a[0]: return 0, 0.0
        if v >= a[-1]: return len(a) - 2, 1.0
        for i in range(len(a) - 1):
            if a[i] <= v < a[i + 1]: return i, (v - a[i]) / (a[i + 1] - a[i])
    i, fx = pos(xa, x); j, fy = pos(ya, y)
    g = lambda ii, jj: c[ii * ny + jj]
    v0 = g(i, j) + (g(i + 1, j) - g(i, j)) * fx
    v1 = g(i, j + 1) + (g(i + 1, j + 1) - g(i, j + 1)) * fx
    return v0 + (v1 - v0) * fy
