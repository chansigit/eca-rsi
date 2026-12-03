"""Read an h5ad's obs, var and raw counts without loading the matrix: `open_counts`, `read_obs`."""
from __future__ import annotations


class Counts:
    """Read metadata and slice counts directly; AnnData backed mode loads layers."""
    def __init__(self, path, min_vars=2):
        import h5py
        from anndata.io import read_elem, sparse_dataset
        self.file = h5py.File(path, 'r')
        try:
            self.obs = read_elem(self.file['obs'])
            self.obs_names = self.obs.index
            self.var_names = read_elem(self.file['var']).index
            self.n_obs, self.n_vars = len(self.obs_names), len(self.var_names)
            self.shape = (self.n_obs, self.n_vars)
            # ECA-PP 0.6 keeps a product's counts in X and says so in uns (eca_pp_standardize X = "counts").
            # Nothing else makes X the counts: before 0.6 it held normalized values.
            marker = self.file.get('uns/eca_pp_standardize/X')
            if 'counts' in self.file.get('layers', {}):
                node = self.file['layers']['counts']
            elif marker is not None and read_elem(marker) == 'counts':
                node = self.file['X']
            else:
                raise ValueError('required raw counts layer is missing; X is not a counts fallback')
            self.counts = sparse_dataset(node) if isinstance(node, h5py.Group) else node
            self.layers = {'counts': self.counts}
            if not self.obs_names.is_unique or not self.var_names.is_unique or self.n_obs == 0 or self.n_vars < min_vars:
                raise ValueError(f'invalid dimensions or IDs: {path}')
            if self.counts.shape != (self.n_obs, self.n_vars):
                raise ValueError('counts shape does not match metadata')
        except BaseException:
            self.file.close()
            raise

    def rows(self, indices):
        import numpy as np
        indices = np.asarray(indices)
        order = np.argsort(indices)
        block = self.counts[indices[order], :]
        return block[np.argsort(order), :]


def open_counts(path, *, min_vars=2):
    return Counts(path, min_vars=min_vars)


def read_uns(h5ad, *keys):
    """One uns entry alone, e.g. read_uns(path, "msp", "batch_col")."""
    import h5py
    from anndata.io import read_elem

    with h5py.File(h5ad, "r") as f:
        return read_elem(f["/".join(("uns", *keys))])


def read_obs(h5ad):
    """The obs table alone."""
    import h5py
    from anndata.io import read_elem

    with h5py.File(h5ad, "r") as f:
        return read_elem(f["obs"])
