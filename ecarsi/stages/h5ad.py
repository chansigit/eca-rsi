"""Read an h5ad's obs, var and raw counts without loading the matrix: `open_counts`, `read_obs`, `rows`."""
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


def without_matrices(h5ad):
    """The AnnData of the file without its expression (X None, no layers) and the layer names: subsetting it as anndata
    subsets the whole file (obs categories, uns colours) costs nothing; rows() then reads each matrix's rows alone."""
    import anndata as ad
    import h5py
    from anndata.io import read_elem

    with h5py.File(h5ad, "r") as f:
        parts = {k: read_elem(f[k]) for k in ("obs", "var", "uns", "obsm", "varm", "obsp", "varp") if k in f}
        return ad.AnnData(**parts), list(f["layers"]) if "layers" in f else [], "X" in f


def rows(h5ad, key, names, chunk=1 << 24):
    """The rows of cells `names` (obs names, in that order) of the matrix at `key` ('X', 'layers/counts'). A CSR
    matrix is read in pieces of about `chunk` values, so neither the file's matrix nor its other layers come into
    memory, as they do in a backed read; anything else is read whole and indexed."""
    import h5py
    import numpy as np
    import pandas as pd
    import scipy.sparse as sp
    from anndata.io import read_elem

    with h5py.File(h5ad, 'r') as f:
        index = pd.Index(read_elem(f['obs'][f['obs'].attrs['_index']]))
        positions = index.get_indexer(pd.Index(names))
        if (positions < 0).any():
            raise ValueError(f'{h5ad}: {int((positions < 0).sum())} cells not in the file')
        node = f[key]
        if node.attrs.get('encoding-type') != 'csr_matrix':
            return read_elem(node)[positions]
        indptr = node['indptr'][:].astype(np.int64)
        order = np.argsort(positions, kind='stable')
        wanted = positions[order]
        lengths = indptr[wanted + 1] - indptr[wanted]
        ptr = np.zeros(len(wanted) + 1, np.int64)
        np.cumsum(lengths, out=ptr[1:])
        data = np.empty(ptr[-1], node['data'].dtype)
        indices = np.empty(ptr[-1], node['indices'].dtype)
        ends = indptr[wanted + 1]
        i = 0
        while i < len(wanted):
            lo = indptr[wanted[i]]
            j = max(i + 1, int(np.searchsorted(ends, lo + chunk, side='right')))
            hi = ends[j - 1]
            piece_data, piece_indices = node['data'][lo:hi], node['indices'][lo:hi]
            take = np.repeat(indptr[wanted[i:j]] - lo - (ptr[i:j] - ptr[i]), lengths[i:j]) + np.arange(ptr[j] - ptr[i])
            data[ptr[i]:ptr[j]] = piece_data[take]
            indices[ptr[i]:ptr[j]] = piece_indices[take]
            i = j
        out = sp.csr_matrix((data, indices, ptr), shape=(len(wanted), int(node.attrs['shape'][1])))
        return out if (order == np.arange(len(order))).all() else out[np.argsort(order)]
