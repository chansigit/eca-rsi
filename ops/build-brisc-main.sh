#!/bin/bash
# Our own brisc, built from our own source and never from somebody else's download (owner 2026-12-01). The source is
# our fork github.com/chansigit/brisc, branch eca = upstream briscverse/brisc at f7b9812 (2026-11-29, the commit that
# adds pca(scale=False); decision 0027 as amended 2026-12-01; the latest release, 0.2.6, always scales to unit
# variance) plus whatever we commit on that branch. This script builds from its checkout $CODE_HOME/src/brisc.
# Builds the committed state of the ref (git archive: uncommitted edits are not built) in a Debian 13 image that has
# compilers (the eca images have none) and vendors libgomp with auditwheel, as the PyPI wheels do. The same build as
# eca-pp's probe uses. The version comes from git (tag distance + commit), so every commit gives a differently named
# wheel. Run inside a Slurm job (it compiles 57 Cython modules):
#   OUT=<dir for the wheel> bash ops/build-brisc-main.sh [ref, default eca]
# A new wheel is then published as a release of the fork (its WHEELS.md: the tag goes on branch wheels, not on eca,
# and does not start with v), and the science lock pins the published file's version and sha256;
# build-images-update.sh installs it with WHEELS=<a dir holding that file>. A commit that already has a wheel in OUT
# is not rebuilt: a rebuild has the same contents and another archive hash.
# Only brisc's source is ours: the build tools and its build requirements (setuptools, Cython, ...) come from PyPI.
# Settings: ~/.config/ecarsi/deployment.env (CODE_HOME); BRISC_SRC for another checkout.
set -euo pipefail
set -a; . "$HOME/.config/ecarsi/deployment.env"; set +a
SRC=${BRISC_SRC:-$CODE_HOME/src/brisc}; REF=${1:-eca}
OUT=${OUT:?OUT=<dir for the wheel>}; IMG=${BUILD_IMG:-$OUT/python312-trixie-build.sif}; mkdir -p $OUT
SHA=$(git -C $SRC rev-parse --verify "$REF^{commit}"); echo "building $REF = $SHA from $SRC"
if ls $OUT/brisc-*+g${SHA:0:7}*.whl 2>/dev/null; then echo "already built, not replaced"; exit 1; fi
export APPTAINER_CACHEDIR=$SCRATCH/.apptainer-cache APPTAINER_TMPDIR=$L_SCRATCH/apptainer-tmp; mkdir -p $APPTAINER_CACHEDIR $APPTAINER_TMPDIR
[ -f $IMG ] || apptainer pull $IMG docker://python:3.12-trixie
T=$(mktemp -d $L_SCRATCH/brisc-build.XXXXXX); echo "build dir $T"
# --cleanenv: the host's CC/CXX (a gcc module under /share/software) must not reach the image's own compiler.
# git archive runs in the image too: its git expands .git_archival.txt, which the host's /usr/bin/git 1.8 would not.
# 6 parallel compiles at low priority: the node may also be running the eca control plane.
nice -n 10 apptainer exec --cleanenv --bind /scratch,/lscratch,/home $IMG bash -euo pipefail -c "
  cd $T && git -C $SRC archive --prefix=brisc/ $SHA | tar x && cd brisc
  cat .git_archival.txt
  printf '[build_ext]\nparallel = 6\n' > setup.cfg
  python -m venv $T/venv && $T/venv/bin/pip install -q --cache-dir /scratch/users/chensj16/pip-cache build auditwheel patchelf
  gcc --version | head -1
  time $T/venv/bin/python -m build --wheel --outdir $T/dist . > $T/build.log 2>&1 || { tail -40 $T/build.log; exit 1; }
  ls -la $T/dist; export PATH=$T/venv/bin:\$PATH
  auditwheel show $T/dist/*.whl | head -20
  auditwheel repair -w $OUT $T/dist/*.whl
  ls -la $OUT; sha256sum $OUT/*.whl
"
