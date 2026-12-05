#!/bin/bash
# Our own Harmony (decision 0028, owner 2026-12-03): the wheel of github.com/chansigit/eca-harmony, built from the
# checkout $CODE_HOME/src/eca-harmony at a commit (default e894d01, v0.2.1), CPU part and GPU part in one wheel.
# Since 0.2.1 the image takes the owner's own release wheel (built in manylinux_2_28, CUDA 12.8; INSTALL.md B.6): this
# script is for a build of another commit. 0.2.0 built here lets NaN through (gcc 14 -Ofast; fixed in 0.2.1).
# - The GPU library (libharmony_gpu.so) is compiled on the host with Sherlock's CUDA 12.4 and gcc 12 modules: the
#   same CUDA release as the cuBLAS/cuSOLVER the compute image carries (nvidia-*-cu12 12.4 wheels), and host glibc
#   2.17, so it loads in any newer image. Every GPU generation Sherlock has (sm_60 .. sm_90, PTX for later ones).
#   It finds the CUDA libraries at run time through cellgraph, which loads the image's nvidia-* wheels first.
# - The CPU part is compiled in python:3.12-trixie (the image brisc's build uses) for x86-64-v3 (AVX2), not the
#   repository's default -march=native, which fits only the build machine. auditwheel vendors libgomp and leaves
#   the CUDA libraries out.
# The version gets the commit (0.2.1+ge894d01) so a wheel names its source. Run inside a Slurm job:
#   OUT=<dir for the wheel> bash ops/build-eca-harmony.sh [commit]
# The wheel is then published as a release of github.com/chansigit/eca-harmony, the science lock pins its sha256,
# and build-images-update.sh installs it with WHEELS=<a dir holding that file>.
# Settings: ~/.config/ecarsi/deployment.env (CODE_HOME); ECA_HARMONY_SRC for another checkout.
set -euo pipefail
set -a; . "$HOME/.config/ecarsi/deployment.env"; set +a
SRC=${ECA_HARMONY_SRC:-$CODE_HOME/src/eca-harmony}; REF=${1:-e894d01}
OUT=${OUT:?OUT=<dir for the wheel>}; IMG=${BUILD_IMG:-$OUT/python312-trixie-build.sif}; mkdir -p $OUT
CUDA=${CUDA_HOME:-/share/software/user/open/cuda/12.4.0}; GCC=${GCC_HOME:-/share/software/user/open/gcc/12.4.0}
SHA=$(git -C $SRC rev-parse --verify "$REF^{commit}"); echo "building $REF = $SHA from $SRC"
if ls $OUT/eca_harmony-*+g${SHA:0:7}*.whl 2>/dev/null; then echo "already built, not replaced"; exit 1; fi
export APPTAINER_CACHEDIR=$SCRATCH/.apptainer-cache APPTAINER_TMPDIR=$L_SCRATCH/apptainer-tmp; mkdir -p $APPTAINER_CACHEDIR $APPTAINER_TMPDIR
[ -f $IMG ] || apptainer pull $IMG docker://python:3.12-trixie
T=$(mktemp -d $L_SCRATCH/eca-harmony-build.XXXXXX); echo "build dir $T"
git -C $SRC archive --prefix=eca-harmony/ $SHA | tar x -C $T
cd $T/eca-harmony
sed -i -E "s/^version = \"([^\"]+)\"/version = \"\1+g${SHA:0:7}\"/" pyproject.toml; grep '^version' pyproject.toml
GENCODE=""; for a in 60 70 75 80 86 89 90; do GENCODE="$GENCODE -gencode arch=compute_$a,code=sm_$a"; done
GENCODE="$GENCODE -gencode arch=compute_90,code=compute_90"
time nice -n 10 env PATH=$GCC/bin:$CUDA/bin:$PATH LD_LIBRARY_PATH=$GCC/lib64:$CUDA/lib64 \
  nvcc -ccbin $GCC/bin/g++ -O3 -std=c++14 $GENCODE -shared \
  -Xcompiler -fPIC,-fopenmp,-O3,-march=x86-64-v3 \
  -o eca_harmony/gpu/libharmony_gpu.so eca_harmony/gpu/harmony_gpu.cu -L$CUDA/lib64 -lcublas -lcusolver -lgomp
ls -la eca_harmony/gpu/libharmony_gpu.so
# --cleanenv: the host's CC/CXX (a gcc module) must not reach the image's own compiler. 6 parallel compiles at low
# priority: the node may also be running the eca control plane.
nice -n 10 apptainer exec --cleanenv --bind /scratch,/lscratch,/home $IMG bash -euo pipefail -c "
  cd $T/eca-harmony
  printf '[build_ext]\nparallel = 6\n' > setup.cfg
  python -m venv $T/venv && $T/venv/bin/pip install -q --cache-dir /scratch/users/chensj16/pip-cache build auditwheel patchelf
  gcc --version | head -1
  time ECA_HARMONY_MARCH=-march=x86-64-v3 $T/venv/bin/python -m build --wheel --outdir $T/dist . > $T/build.log 2>&1 || { tail -40 $T/build.log; exit 1; }
  ls -la $T/dist; export PATH=$T/venv/bin:\$PATH
  auditwheel show $T/dist/*.whl | head -30
  auditwheel repair -w $OUT --exclude libcublas.so.12 --exclude libcublasLt.so.12 --exclude libcusolver.so.11 \
    --exclude libcusparse.so.12 --exclude libnvJitLink.so.12 $T/dist/*.whl
  ls -la $OUT; sha256sum $OUT/eca_harmony-*.whl
"
