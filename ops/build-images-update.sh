#!/bin/bash
# Update the two images in place of a full rebuild: start from the current pair, replace /opt/eca-rsi with a fresh
# snapshot of the repository (ecarsi and, since decision 0018, the kernels and harness_bridge), take out the wheels
# those packages were installed from, (optionally) swap or add third-party wheels, then pack by hand.
# usage: FROM=20261001-2 STAMP=20261001-3 WHEELS=<dir of wheels to install> DROP=<distributions> HQ_BIN=<hq binary> build-images-update.sh
#   WHEELS: each wheel replaces its distribution where the image has it; a distribution the image lacks is added when
#   a lock pins this very wheel (its sha256): the science lock into /opt/rsi-python, the control lock into
#   /opt/rsi-control (2026-11-30: brisc, polars, polars-runtime-32, decision 0027; 2026-12-03: eca-harmony, 0028)
#   DROP: distributions (dist-info names, e.g. "brisc polars polars_runtime_32") taken out of both images, for those a
#   lock no longer pins (2026-12-06: brisc and polars, decision 0027)
#   HQ_BIN: a HyperQueue binary for /opt/rsi-bin/hq in both images (server and workers must run one version)
# Settings: ~/.config/ecarsi/deployment.env (the images' directory, DEV_WORKTREE, HOSTPY, BUILD_DIR).
set -euo pipefail
export LC_ALL=C LANG=C
set -a; . "$HOME/.config/ecarsi/deployment.env"; set +a
IMAGES=$(dirname "$IMG")
: "${FROM:?stamp of the images to start from}" "${STAMP:?stamp of the new images}"
WHEELS=${WHEELS:-}
DROP=${DROP:-}
HQ_BIN=${HQ_BIN:-}
[ -z "$HQ_BIN" ] || [ -x "$HQ_BIN" ] || { echo "HQ_BIN is not an executable: $HQ_BIN"; exit 2; }
REPO=$DEV_WORKTREE
HP=$HOSTPY
WORK=$BUILD_DIR/images-$STAMP
[ -e "$WORK" ] && { echo "work dir exists: $WORK"; exit 2; }
git -C "$REPO" diff --quiet && git -C "$REPO" diff --cached --quiet || { echo "eca-rsi checkout is dirty"; exit 2; }
COMMIT=$(git -C "$REPO" rev-parse --short HEAD)
mkdir -p "$WORK/replaced"; cd "$WORK"
PACKAGES="ecarsi osp msp zmip standissect_lite harness_bridge genesets cellgraph violins"   # decision 0018: one repository
git -C "$REPO" archive HEAD $PACKAGES container pyproject.toml README.md > eca-rsi.tar
# A distribution's own files by its RECORD (a hand-installed one has only top_level.txt) and its dist-info, moved
# aside; never "..", "bin" (shared console scripts) or hidden names. Prints each site it was in. A directory other
# distributions' RECORDs also list (a namespace, like scverse's testing/: anndata, scanpy, fast-array-utils, ...) loses
# only this distribution's entries in it (images 20261204-1 lost four packages' testing/<name> by moving it whole).
take_out() {  # <image name> <site> <distribution>
  local info paths top others sub
  for info in "$2"/"$3"-*.dist-info; do
    [ -d "$info" ] || continue
    # read first: the dist-info itself is one of the entries moved below
    if [ -f "$info/RECORD" ]; then paths=$(cut -d, -f1 "$info/RECORD"); else paths=$(cat "$info/top_level.txt"); fi
    for top in $(printf '%s\n' $paths "$(basename "$info")" | cut -d/ -f1 | sort -u | grep -vxE '\.\.?|bin|__pycache__|\..*'); do
      others=$(grep -lE "^${top//./\\.}/" "$2"/*.dist-info/RECORD | grep -vxF "$info/RECORD" || true)
      if [ -d "$2/$top" ] && [ -n "$others" ]; then
        for sub in $(printf '%s\n' $paths | grep "^$top/" | cut -d/ -f2 | sort -u | grep -vxE '__pycache__|\..*'); do
          [ -e "$2/$top/$sub" ] && mv "$2/$top/$sub" "replaced/$1-$(basename "$2")-$top-$sub-$RANDOM"
        done
      else
        [ -e "$2/$top" ] && mv "$2/$top" "replaced/$1-$(basename "$2")-$top-$RANDOM"
      fi
    done
    echo "$2"
  done
}
for name in control science; do
  echo "$(date +%T) extract $name"
  apptainer build --sandbox "sb-$name" "$IMAGES/rsi-$name-$FROM.sif" 2>&1 | tail -n 1
  mv "sb-$name/opt/eca-rsi" "replaced/$name-eca-rsi"; mkdir "sb-$name/opt/eca-rsi"
  tar -C "sb-$name/opt/eca-rsi" -xf eca-rsi.tar
  printf '{"eca_rsi_commit": "%s", "built": "%s", "image_stamp": "%s", "from": "%s"}\n' "$COMMIT" "$(date -Iseconds)" "$STAMP" "$FROM" > "sb-$name/opt/eca-rsi/BUILD.json"
  # decision 0018: the snapshot carries these packages; their old wheels go, so nothing else answers their imports;
  # and DROP's distributions, which no lock pins any more
  for dist in osp_sc msp_sc zmip standissect_lite agent_harness_bridge $DROP; do
    for site in "sb-$name/opt/rsi-control" "sb-$name/opt/rsi-python"; do [ -d "$site" ] && take_out "$name" "$site" "$dist" >/dev/null; done
  done
  if [ -n "$WHEELS" ]; then
    # A wheel replaces its distribution wherever this image has it; one the image lacks is added where a lock pins
    # it. Third-party only: the repository's own packages come with the snapshot (decision 0018).
    for whl in "$WHEELS"/*.whl; do
      dist=$(basename "$whl" | cut -d- -f1)   # e.g. openai_agents, msp_sc
      sites=()
      for site in "sb-$name/opt/rsi-control" "sb-$name/opt/rsi-python"; do
        [ -d "$site" ] || continue
        [ -n "$(take_out "$name" "$site" "$dist")" ] && sites+=("$site")
      done
      if [ ${#sites[@]} -eq 0 ]; then
        sum=$(sha256sum "$whl" | cut -d' ' -f1)
        if [ -d "sb-$name/opt/rsi-python" ] && grep -q "sha256:$sum" "$REPO/container/science-requirements.lock"; then
          sites=("sb-$name/opt/rsi-python")
        elif grep -q "sha256:$sum" "$REPO/container/control-requirements.lock"; then sites=("sb-$name/opt/rsi-control")
        else echo "$name: $dist is neither in this image nor pinned by its lock; $(basename "$whl") skipped"; fi
        [ ${#sites[@]} -eq 0 ] || echo "$name: $dist added ($(basename "${sites[0]}"))"
      fi
      # the host's pip installs for the images' platform (Debian 13: glibc 2.41, CPython 3.12), not the host's (CentOS 7);
      # pip takes a manylinux_2_Y tag literally (a wheel built for glibc 2.39 does not match 2_41), so name every glibc
      # from 2.41 down to 2.17 (manylinux2014, which pip expands to the older legacy tags). Into an empty directory, then
      # merged: pip --target skips a directory the site already has, so a namespace one (above) would stay without this
      # wheel's part. Its bin/ stays out (the scripts would name the host's python).
      for site in ${sites[@]+"${sites[@]}"}; do
        t=$(mktemp -d "$PWD/wheel.XXXXXX")
        "$HP" -m pip install -q --no-deps --no-compile --only-binary=:all: \
          $(for y in $(seq 41 -1 17); do echo "--platform manylinux_2_${y}_x86_64"; done) --platform manylinux2014_x86_64 \
          --implementation cp --python-version 3.12 --target "$t" "$whl"
        if [ -d "$t/bin" ]; then mv "$t/bin" "replaced/$name-$(basename "$site")-bin-$RANDOM"; fi
        cp -a "$t"/. "$site"/
      done
    done
  fi
  if [ -n "$HQ_BIN" ]; then mv "sb-$name/opt/rsi-bin/hq" "replaced/$name-hq"; install -m 755 "$HQ_BIN" "sb-$name/opt/rsi-bin/hq"; fi
  # Bytecode for every installed package, by the image's own Python. Until images 20261204-3 scanpy, anndata, numba,
  # matplotlib and scipy had none and ops/run.sh writes none, so every task compiled them again (a stage's imports
  # 15-16 s against 8-10 s; docs/history/PERF_20261204.md). Unchecked hashes: an image's files never change. The
  # standard library too: the base image ships it without bytecode, 0.2-0.6 s of every process (json, argparse,
  # pathlib, typing, ...; docs/history/IMPORTS_20261206.md).
  for site in /opt/rsi-control /opt/rsi-python /usr/local/lib/python3.12; do
    [ -d "sb-$name$site" ] || continue
    echo "$(date +%T) compile $name $site"
    apptainer exec --cleanenv --bind "$PWD/sb-$name$site:$site" "sb-$name" /usr/local/bin/python3 -m compileall -q -j 0 \
      --invalidation-mode unchecked-hash "$site" >/dev/null || echo "$name: some files of $site did not compile (kept as source)"
  done
  echo "$(date +%T) pack $name"
  /usr/libexec/apptainer/bin/mksquashfs "sb-$name" "$name.sqfs" -noappend -all-root -processors 4 >/dev/null
  apptainer sif new "$IMAGES/rsi-$name-$STAMP.sif"
  apptainer sif add "$IMAGES/rsi-$name-$STAMP.sif" "$name.sqfs" --datatype 4 --parttype 2 --partfs 1 --partarch 2 --groupid 1
done
echo "$(date +%T) verify"
cd /tmp
for name in control science; do
  apptainer exec --cleanenv --env PYTHONSAFEPATH=1 --env PYTHONPATH=/opt/eca-rsi:/opt/rsi-control:/opt/rsi-python \
    "$IMAGES/rsi-$name-$STAMP.sif" /usr/local/bin/python3 -c "
import importlib.metadata as m, ecarsi, json
v = {d: m.version(d) for d in ('openai-agents', 'openai', 'urllib3', 'claude-agent-sdk')}
dup = {}
for d in m.distributions():
    dup.setdefault(d.metadata['Name'].lower().replace('_','-'), []).append(d.version)
dups = {k: x for k, x in dup.items() if len(set(x)) > 1}
import subprocess
print('$name', json.load(open('/opt/eca-rsi/BUILD.json'))['eca_rsi_commit'], v, 'duplicates:', dups or 'none', 'ecarsi:', ecarsi.__file__,
      subprocess.run(['/opt/rsi-bin/hq', '--version'], capture_output=True, text=True).stdout.strip())
if dups: raise SystemExit('two versions of one distribution: a wheel did not replace the old one')
import csv
lost = {}
for d in m.distributions():  # every file a RECORD lists is there (3.12's Distribution.files leaves missing ones out)
    for row in csv.reader((d.read_text('RECORD') or '').splitlines()):
        p = row[0] if row else ''
        if p and not p.startswith(('..', 'bin/')) and '__pycache__' not in p and not d.locate_file(p).exists():
            lost.setdefault(d.metadata['Name'], []).append(p)
if lost: raise SystemExit('files of installed distributions are missing: ' + str({k: x[:3] for k, x in lost.items()}))
import importlib
# decision 0018: the repository's packages come from the snapshot, never from an installed copy
for k in ('harness_bridge',) + (('osp', 'msp', 'zmip', 'standissect_lite', 'cellgraph', 'violins') if '$name' == 'science' else ()):
    if not importlib.import_module(k).__file__.startswith('/opt/eca-rsi/'): raise SystemExit(k + ' does not come from /opt/eca-rsi')
if '$name' == 'science':  # every kernel name eca-rsi uses resolves (decision 0014)
    for k in ('osp', 'msp', 'zmip'):
        api = importlib.import_module(k + '.api'); [getattr(api, n) for n in api.__all__]
    print('science: kernel api modules complete')
    import eca_pca, eca_neighbors, eca_doublet, eca_leiden, eca_deg, eca_umap  # cellgraph's engines (0029-0036)
    import eca_harmony, eca_harmony.gpu; from importlib.metadata import version  # cellgraph's Harmony (decision 0028)
    print('science: eca-harmony', version('eca-harmony'))"
done
sha256sum "$IMAGES/rsi-control-$STAMP.sif" "$IMAGES/rsi-science-$STAMP.sif"
echo "$(date +%T) BUILD DONE"
