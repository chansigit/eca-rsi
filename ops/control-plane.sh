#!/bin/bash
# eca control plane (deployment wrapper; $BASE/control-plane.sh links here). Settings: ~/.config/ecarsi/deployment.env (images, directories, ports, BINDS).
# The launcher comes from the control image or from a published version, $CODE_HOME/versions/<name> (decision 0019):
# VERSION=<name> runs that version's coordinators and runners; INFRA=<name> (deployment.env) the shared components.
# CODE=<checkout> before the command runs a checkout instead of the image snapshot (development only).
# BRIDGE=<root> (and INFRA=<name>) given on the command line win over deployment.env: a second bridge with its own
# model catalog (#54), e.g. BRIDGE=$STATE/plan-bridge INFRA=<version> bash ops/control-plane.sh start bridge
caller_bridge=${BRIDGE:-}; caller_infra=${INFRA:-}
set -a; . "$HOME/.config/ecarsi/deployment.env"; BRIDGE=${caller_bridge:-$BRIDGE}; INFRA=${caller_infra:-${INFRA:-}}; set +a
# In a plane job (ops/plane-node.sh) the HQ server is the job's main process: stop|restart leave it running, or the
# job and the whole plane would end (an image switch stops the plane). FORCE_HQ=1 stops it all the same.
if [[ ${1:-} =~ ^(stop|restart)$ ]] && [ "${FORCE_HQ:-}" != 1 ] && read -r p_host _ p_anchor 2>/dev/null < "$BASE/plane-host" \
    && [ "$p_anchor" = hq ] && [ "$p_host" = "$(hostname -s)" ]; then
  wanted=("${@:2}"); [ ${#wanted[@]} -eq 0 ] && wanted=(temporal hq scheduler bridge runners coordinators fleet-status pruner)
  kept=(); for c in "${wanted[@]}"; do [ "$c" = hq ] || kept+=("$c"); done
  [ ${#kept[@]} -lt ${#wanted[@]} ] && echo "hq kept: it is this plane job's main process (FORCE_HQ=1 stops it and ends the job)" >&2
  [ ${#kept[@]} -eq 0 ] && exit 0
  set -- "$1" "${kept[@]}"
fi
if [ -n "${VERSION:-}" ]; then   # one version's coordinators and runners
  cat "$CODE_HOME/versions/$VERSION/container/control-plane.sh" > "$BASE/.control-plane.$VERSION.sh" || exit 2
  exec bash "$BASE/.control-plane.$VERSION.sh" "$@"; fi
if [ -n "${INFRA:-}" ]; then     # the shared components run from the version INFRA names (deployment.env)
  SHARED=$BASE/.control-plane.$INFRA.sh; cat "$CODE_HOME/versions/$INFRA/container/control-plane.sh" > "$SHARED" || exit 2
else SHARED=$BASE/.control-plane.from-image.sh; apptainer exec "$IMG" cat /opt/eca-rsi/container/control-plane.sh > "$SHARED"; fi
CUR=$(readlink "$CODE_HOME/versions/current" 2>/dev/null); cmd=${1:-status}
[ -n "$CUR" ] && [[ $cmd =~ ^(start|stop|restart|status)$ ]] || exec bash "$SHARED" "$@"
# With a current version (ops/set-current.sh), its coordinators and runners run beside the shared components.
# The image's own coordinators would serve only the queue ecarsi-durable-v2 of runs started before the first version;
# to resume one of those: bash $BASE/.control-plane.from-image.sh start coordinators
set -o pipefail; shift || true
comps=("$@"); [ ${#comps[@]} -eq 0 ] && comps=(temporal hq scheduler bridge runners coordinators fleet-status pruner)
shared=(); own=()
for c in "${comps[@]}"; do case $c in runners|coordinators) own+=("$c") ;; *) shared+=("$c") ;; esac; done
image() { bash "$SHARED" "$@" | grep -vE '^(runners|coordinators) '; }
current() { VERSION=$CUR bash "$0" "$@" | grep -E '^(eca-rsi|runners|coordinators|error|warning)' | sed -E "s/^(runners|coordinators) /\1@$CUR /"; }
case $cmd in
  status) image status; current status ;;
  stop) { [ ${#own[@]} -eq 0 ] || current stop "${own[@]}"; } && { [ ${#shared[@]} -eq 0 ] || image stop "${shared[@]}"; } ;;
  *) { [ ${#shared[@]} -eq 0 ] || image "$cmd" "${shared[@]}"; } && { [ ${#own[@]} -eq 0 ] || current "$cmd" "${own[@]}"; } ;;
esac
