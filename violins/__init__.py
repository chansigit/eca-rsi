"""Violin plots drawn with matplotlib alone, as seaborn's violinplot(cut=0, density_norm="width") draws them for
scanpy's sc.pl.violin: osp and msp draw a QC metric per cluster this way (owner 2026-12-04). Through scanpy and
seaborn one figure of 33 clusters and 67,588 cells took 1.3 s, most of it their bookkeeping around ten matplotlib
calls; here the densities are computed once with numpy and every violin goes into one collection."""
import numpy as np
import pandas as pd

GRID = 100  # points of each density curve, seaborn's gridsize
CHUNK = 1 << 22  # density terms evaluated at once (grid points x cells), bounding the memory to 32 MB


def _density(v, grid):
    """Gaussian kernel density of v at grid, with Scott's bandwidth as scipy's gaussian_kde (n^-1/5 x sd, ddof 1)."""
    bw = v.std(ddof=1) * len(v) ** -0.2
    out = np.zeros(len(grid))
    step = max(1, CHUNK // len(grid))
    for i in range(0, len(v), step):
        out += np.exp(-0.5 * ((grid[:, None] - v[None, i : i + step]) / bw) ** 2).sum(axis=1)
    return out / (len(v) * bw * np.sqrt(2 * np.pi))


def _desaturate(color, prop):
    """seaborn's desaturate: the colour's HLS saturation times prop."""
    import colorsys

    import matplotlib.colors as mcolors

    h, l, s = colorsys.rgb_to_hls(*mcolors.to_rgb(color))
    return colorsys.hls_to_rgb(h, l, s * prop)


def _gray(colors):
    """seaborn's automatic outline colour: a gray at 0.6 x the lightness of the darkest fill."""
    import colorsys

    import matplotlib.colors as mcolors

    lum = min(colorsys.rgb_to_hls(*mcolors.to_rgb(c))[1] for c in colors) * 0.6
    return (lum, lum, lum)


def cluster_colors(ad, key) -> list:
    """The colours scanpy gives the categories of ad.obs[key], made as sc.pl.umap and sc.pl.violin make them when
    ad.uns[key + "_colors"] is missing or does not fit: a cluster's violin has its colour on the UMAP panels."""
    from scanpy.plotting._utils import add_colors_for_categorical_sample_annotation

    add_colors_for_categorical_sample_annotation(ad, key)
    return list(ad.uns[f"{key}_colors"])


def violins(ax, values, groups, order=None, colors="#cfe3f7", norm="width", log=False, quartiles=False, linewidth=1.25,
            width=0.8, saturation=0.75):
    """One violin of `values` per group of `groups` at x = 0, 1, ... in `order` (default: the categories); a group of
    one value, or of one repeated value, is a horizontal line, an empty group nothing. colors: one colour or one per
    group, desaturated by `saturation` as seaborn does. norm "width": every violin as wide as `width` (scanpy's
    choice); "area": every violin the same area, the widest density of all as wide as `width` (seaborn's default).
    quartiles: dashed lines at the 25th, 50th and 75th percentiles (seaborn's inner="quart"). log: a log y axis, set
    after drawing as scanpy does (the densities stay linear)."""
    from matplotlib.collections import LineCollection, PolyCollection

    groups = pd.Categorical(groups) if order is None else pd.Categorical(groups, categories=list(order))
    cats = list(groups.categories)
    if norm not in ("width", "area"):
        raise ValueError(f"norm must be width or area, got {norm!r}")
    fills = [_desaturate(c, saturation) for c in ([colors] * len(cats) if isinstance(colors, str) else colors)]
    if len(fills) != len(cats):
        raise ValueError(f"{len(fills)} colours for {len(cats)} groups")
    edge = _gray(fills)
    values = np.asarray(values, dtype=np.float64)
    codes = np.asarray(groups.codes)
    keep = (codes >= 0) & np.isfinite(values)
    codes, values = codes[keep], values[keep]
    sort = np.argsort(codes, kind="stable")
    bounds = np.searchsorted(codes[sort], np.arange(len(cats) + 1))
    curves, flat = [], []
    for x, (a, b) in enumerate(zip(bounds[:-1], bounds[1:], strict=True)):
        v = values[sort[a:b]]
        if not len(v):
            continue
        if v.min() == v.max():
            flat.append([(x - width / 2, v[0]), (x + width / 2, v[0])])
            continue
        grid = np.linspace(v.min(), v.max(), GRID)
        curves.append((x, v, grid, _density(v, grid)))
    top = max((d.max() for *_, d in curves), default=1.0)
    polys, faces, quarts = [], [], []
    for x, v, grid, d in curves:
        w = d / (d.max() if norm == "width" else top) * width / 2
        polys.append(np.vstack([np.column_stack([x + w, grid]), np.column_stack([x - w[::-1], grid[::-1]])]))
        faces.append(fills[x])
        if quartiles:
            for q in np.percentile(v, (25, 50, 75)):
                wq = np.interp(q, grid, w)
                quarts.append([(x - wq, q), (x + wq, q)])
    ax.add_collection(PolyCollection(polys, facecolors=faces, edgecolors=[edge], linewidths=linewidth))
    if flat:
        ax.add_collection(LineCollection(flat, colors=[edge], linewidths=linewidth))
    if quarts:
        dashes = [(0, (1.25, 0.75)), (0, (2.5, 1)), (0, (1.25, 0.75))] * (len(quarts) // 3)  # seaborn's: the median longer
        ax.add_collection(LineCollection(quarts, colors=[edge], linewidths=linewidth, linestyles=dashes))
    ax.set_xlim(-0.5, len(cats) - 0.5)
    ax.set_xticks(range(len(cats)), [str(c) for c in cats])
    if log:
        ax.set_yscale("log")
    ax.autoscale_view(scalex=False)
    return ax
