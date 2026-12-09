#!/bin/bash
# The control plane in a Slurm job of its own (our cluster's recipe, Sherlock; owner 2026-12-08: "我授权你来接管"):
#   sbatch --job-name=eca-plane --partition=normal --time=2-00:00:00 --cpus-per-task=16 --mem=96G ops/plane-node.sh
# The job's main process is the HQ server (Sherlock rejects jobs that only sleep; worker-node.sh likewise execs the
# worker). At its start the job takes the plane over: it stops the plane on the node $BASE/plane-host names (over
# ssh; the pool's tasks keep running on their workers, which reconnect to the new HQ server by themselves), records
# this node there, starts the HQ server, and once that holds its lock the other components and Periscope beside it.
# While this job holds the plane, ops/control-plane.sh stop|restart leave hq running (FORCE_HQ=1 stops it: the job
# ends). The four coordinators need 6-7 GB each: keep --mem=96G. Before it ends, submit the next one: it takes over.
# $BASE/plane-host: "<host> <job id> <hq|none>"; a plane started by hand elsewhere: write "<host> <job> none" there.
# The pruner stays off (owner 2026-12-05); a published version other than the current one is not restarted here.
set -u
set -a; . "$HOME/.config/ecarsi/deployment.env"; set +a
POOL=${POOL:-$BASE/pool}; LOGS=$BASE/control-logs; OPS=$BASE/ops; here=$(hostname -s)
mkdir -p "$LOGS"; exec >>"$LOGS/plane-node.log" 2>&1
echo "$(date '+%F %T') plane job $SLURM_JOB_ID on $here"
read -r prev_host prev_job _ 2>/dev/null < "$BASE/plane-host" || prev_host=
if [ -n "$prev_host" ] && [ "$prev_host" != "$here" ]; then
  echo "taking over from $prev_host (job $prev_job)"
  ssh -o BatchMode=yes -o ConnectTimeout=20 "$prev_host" \
    "FORCE_HQ=1 bash $OPS/control-plane.sh stop; bash $OPS/restart-periscope.sh stop" || echo "warning: could not reach $prev_host"
fi
flock -n "$POOL/hq-server.lock" true || { echo "hq-server.lock is held: an HQ server still runs (plane-host names no other node, or its stop failed); nothing started"; exit 1; }
echo "$here $SLURM_JOB_ID hq" > "$BASE/plane-host"
( for _ in $(seq 120); do flock -n "$POOL/hq-server.lock" true || break; sleep 1; done   # hq holds its lock
  bash "$OPS/control-plane.sh" start temporal scheduler bridge runners coordinators fleet-status
  bash "$OPS/start-periscope.sh" ) &
code=/opt/eca-rsi; [ -n "${INFRA:-}" ] && code=$CODE_HOME/versions/$INFRA   # as control-plane.sh's hq component
exec apptainer exec --cleanenv --bind "$BINDS" --env LC_ALL=C --env LANG=C \
  --env "PYTHONPATH=$code:/opt/rsi-control" --env PYTHONNOUSERSITE=1 --env PYTHONSAFEPATH=1 \
  --env PYTHONDONTWRITEBYTECODE=1 --env OPENBLAS_NUM_THREADS=1 --env OMP_NUM_THREADS=1 \
  "$IMG" /usr/local/bin/python3 -m ecarsi.warm_pool --root "$POOL" hq-server --host "$here" >>"$LOGS/hq-server.log" 2>&1
