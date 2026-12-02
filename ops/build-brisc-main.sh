#!/bin/bash
# brisc from upstream main, unmodified, at the commit that adds pca(scale=False) (f7b9812, 2026-11-29; decision 0027
# as amended 2026-12-01); the latest release, 0.2.6, always scales to unit variance. Builds a wheel in a Debian 13
# image that has compilers (the eca images have none) and vendors libgomp with auditwheel, as the PyPI wheels do.
# The same build as eca-pp's probe uses. Run inside a Slurm job (it compiles 57 Cython modules):
#   OUT=<dir for the wheel> bash ops/build-brisc-main.sh
# The science lock pins the wheel's sha256; build-images-update.sh installs it with WHEELS=<that dir>.
# Drop this when a brisc release has pca(scale=False).
set -euo pipefail
SHA=f7b9812d3d8a251fe45303d918180b6d39d4316d
OUT=${OUT:?OUT=<dir for the wheel>}; IMG=${BUILD_IMG:-$OUT/python312-trixie-build.sif}; mkdir -p $OUT
export APPTAINER_CACHEDIR=$SCRATCH/.apptainer-cache APPTAINER_TMPDIR=$L_SCRATCH/apptainer-tmp; mkdir -p $APPTAINER_CACHEDIR $APPTAINER_TMPDIR
[ -f $IMG ] || apptainer pull $IMG docker://python:3.12-trixie
T=$(mktemp -d $L_SCRATCH/brisc-build.XXXXXX); echo "build dir $T"
# --cleanenv: the host's CC/CXX (a gcc module under /share/software) must not reach the image's own compiler.
# 6 parallel compiles at low priority: the node may also be running the eca control plane.
nice -n 10 apptainer exec --cleanenv --bind /scratch,/lscratch,/home $IMG bash -euo pipefail -c "
  cd $T && curl -sL https://github.com/briscverse/brisc/archive/$SHA.tar.gz | tar xz && cd brisc-$SHA
  cat .git_archival.txt
  printf '[build_ext]\nparallel = 6\n' > setup.cfg
  python -m venv $T/venv && $T/venv/bin/pip install -q --cache-dir /scratch/users/chensj16/pip-cache build auditwheel patchelf
  gcc --version | head -1
  time $T/venv/bin/python -m build --wheel --outdir $T/dist . > $T/build.log 2>&1 || { tail -40 $T/build.log; exit 1; }
  ls -la $T/dist; export PATH=$T/venv/bin:\$PATH
  auditwheel show $T/dist/*.whl | head -20
  auditwheel repair -w $OUT $T/dist/*.whl
  ls -la $OUT
"
