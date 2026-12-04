"""violins draws seaborn's violins (cut=0, Scott's bandwidth) with matplotlib alone."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
from matplotlib.collections import LineCollection, PolyCollection
from scipy.stats import gaussian_kde

from violins import _density, violins


def test_density_is_scipys_gaussian_kde():
    v = np.random.default_rng(0).gamma(2.0, size=3000)
    grid = np.linspace(v.min(), v.max(), 100)
    np.testing.assert_allclose(_density(v, grid), gaussian_kde(v)(grid), rtol=1e-9)


def test_one_violin_per_group_lines_for_single_values_nothing_for_empty():
    rng = np.random.default_rng(1)
    values = np.r_[rng.normal(0, 1, 400), rng.normal(5, 3, 100), 2.0, 7.0, 7.0, 7.0, np.nan]
    groups = pd.Categorical(["a"] * 400 + ["b"] * 100 + ["c"] + ["e"] * 3 + ["a"], categories=list("abcde"))
    for norm, widest in (("width", [0.4, 0.4]), ("area", None)):
        fig, ax = plt.subplots()
        violins(ax, values, groups, colors=["red", "green", "blue", "gray", "black"], norm=norm, quartiles=True)
        (bodies,) = [c for c in ax.collections if isinstance(c, PolyCollection)]
        flat, quarts = [c for c in ax.collections if isinstance(c, LineCollection)]
        half = [np.ptp(p.vertices[:, 0]) / 2 for p in bodies.get_paths()]
        if widest:
            np.testing.assert_allclose(half, widest)
        else:  # the same area: the narrow normal of 400 cells is the widest, the broad one narrower
            assert half[0] == pytest.approx(0.4) and half[1] < 0.2
        assert [s[0][1] for s in flat.get_segments()] == [2.0, 7.0]  # c and e; d is empty
        assert len(quarts.get_segments()) == 6
        assert [t.get_text() for t in ax.get_xticklabels()] == list("abcde")
        plt.close(fig)


def test_log_axis_and_colour_count():
    fig, ax = plt.subplots()
    violins(ax, [1, 10, 100, 5, 50], ["x", "x", "x", "y", "y"], log=True)
    assert ax.get_yscale() == "log"
    with pytest.raises(ValueError, match="2 colours for 3 groups"):
        violins(ax, [1, 2, 3], ["x", "y", "z"], colors=["red", "blue"])
    plt.close(fig)
