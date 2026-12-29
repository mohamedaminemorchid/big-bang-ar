"""Small tools for shapes, used by scan.py and score.py."""
import numpy as np


def pieces(F, n):
    """A number for each point: points that hang together get the same one."""
    label = np.arange(n)
    while True:
        low = label[F].min(1); new = label.copy()
        for k in range(3):
            np.minimum.at(new, F[:, k], low)
        new = new[new]
        if (new == label).all():
            return label
        label = new
