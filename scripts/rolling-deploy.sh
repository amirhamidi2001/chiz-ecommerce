#!/usr/bin/env bash
# Zero-downtime deploy of the current checkout. Read docs/deployment.md before using it,
# especially the rule about backward-compatible migrations.
#
#   scripts/rolling-deploy.sh staging|prod              rolling (no downtime)
#   scripts/rolling-deploy.sh staging|prod --downtime   stop, migrate, start
set -Eeuo pipefail

usage="usage: $0 staging|prod [--downtime]"
env=${1:?$usage}
mode=${2:-rolling}
case $env in staging | prod) ;; *) echo "$usage" >&2; exit 2 ;; esac
case $mode in rolling | --downtime) ;; *) echo "$usage" >&2; exit 2 ;; esac

cd "$(dirname "$0")/.."

BACKEND_REPLICAS=${BACKEND_REPLICAS:-2}
DRAIN_SECONDS=${DRAIN_SECONDS:-30}     # must exceed the slowest normal request
HEALTH_TIMEOUT=${HEALTH_TIMEOUT:-120}
NGINX_CONF=/etc/nginx/chiz/nginx.conf

dc() { docker compose --env-file ".env.$env" -f "docker-compose.$env.yml" "$@"; }
log() { echo "[deploy $(date +%H:%M:%S)] $*"; }
die() { log "ERROR: $*" >&2; exit 1; }

exec 9> "/tmp/chiz-deploy-$env.lock"
flock -n 9 || die "another $env deploy is running"

# All containers of a service, running or not (one-off `run` containers excluded).
ids() {
  docker ps -aq --no-trunc \
    --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$1" \
    --filter "label=com.docker.compose.oneoff=False"
}
inspect() { docker inspect -f "$1" "$2"; }

reload_proxy() {
  dc exec -T proxy nginx -c "$NGINX_CONF" -t -q
  dc exec -T proxy nginx -c "$NGINX_CONF" -s reload
}

write_upstream() { # service, lines on stdin
  dc exec -T proxy sh -c "cat > /etc/nginx/upstreams/$1.conf"
  reload_proxy
}

route_to() { # service port container-id...
  local svc=$1 port=$2 id name lines=""
  shift 2
  for id in "$@"; do
    name=$(inspect '{{.Name}}' "$id")
    lines+="server ${name#/}:$port resolve;"$'\n'
  done
  printf '%s' "$lines" | write_upstream "$svc"
}

route_to_service() { echo "server $1:$2 resolve;" | write_upstream "$1"; }

wait_healthy() {
  local id=$1 deadline=$((SECONDS + HEALTH_TIMEOUT))
  until [[ $(inspect '{{.State.Health.Status}}' "$id") == healthy ]]; do
    [[ $(inspect '{{.State.Running}}' "$id") == true ]] || return 1
    ((SECONDS < deadline)) || return 1
    sleep 2
  done
}

pending=""        # a new replica that has not yet passed its healthcheck
rolling=""        # "service port" while the proxy lists containers explicitly

cleanup() {
  local status=$?
  if [[ -n $pending ]]; then
    log "removing the replica that did not become healthy; its last log lines:"
    docker logs --tail 40 "$pending" || true
    docker rm -f "$pending" > /dev/null || true
  fi
  # shellcheck disable=SC2086
  [[ -z $rolling ]] || route_to_service $rolling || log "could not reset the proxy upstream"
  ((status == 0)) || log "FAILED. Replicas that were healthy are still serving."
}
trap cleanup EXIT

# Replace every replica of a service, one at a time, adding before removing.
roll() { # service port replicas drain-seconds [hook run once the first new replica is healthy]
  local svc=$1 port=$2 want=$3 drain=$4 hook=${5:-}
  local -a old=() new=()
  local id before victim image

  for id in $(ids "$svc"); do
    if [[ $(inspect '{{.State.Running}}' "$id") == true ]]; then
      old+=("$id")
    else
      docker rm -f "$id" > /dev/null    # otherwise --scale would restart this stale one
    fi
  done

  rolling="$svc $port"
  # Pin the proxy to the old replicas, so a new one gets no traffic until it is healthy.
  ((${#old[@]} == 0)) || route_to "$svc" "$port" "${old[@]}"

  while ((${#new[@]} < want || ${#old[@]} > 0)); do
    if ((${#new[@]} < want)); then
      before=" $(ids "$svc" | tr '\n' ' ') "
      dc up -d --no-deps --no-recreate --scale "$svc=$((${#old[@]} + ${#new[@]} + 1))" "$svc"
      for id in $(ids "$svc"); do
        [[ $before == *" $id "* ]] || pending=$id
      done
      [[ -n $pending ]] || die "$svc: Compose did not create a new container"
      log "$svc: waiting for new replica ${pending:0:12}"
      wait_healthy "$pending" || die "$svc: the new replica never became healthy"
      id=$pending
      pending=""
      if ((${#new[@]} == 0)) && [[ -n $hook ]]; then "$hook"; fi
      new+=("$id")
    fi

    victim=""
    if ((${#old[@]} > 0)); then
      victim=${old[0]}
      old=("${old[@]:1}")
    fi
    route_to "$svc" "$port" "${old[@]}" "${new[@]}"
    if [[ -n $victim ]]; then
      log "$svc: draining ${victim:0:12} for ${drain}s"
      sleep "$drain"                    # Daphne drops open requests on stop, so wait first
      docker stop -t 30 "$victim" > /dev/null
      docker rm "$victim" > /dev/null
    fi
  done

  # Verify: exactly the replicas created by this run, all on one image.
  local -a final
  mapfile -t final < <(ids "$svc")
  ((${#final[@]} == want)) || die "$svc: expected $want replicas, found ${#final[@]}"
  image=$(inspect '{{.Image}}' "${new[0]}")
  for id in "${final[@]}"; do
    [[ " ${new[*]} " == *" $id "* && $(inspect '{{.Image}}' "$id") == "$image" ]] ||
      die "$svc: stale replica ${id:0:12} is still present"
  done
  route_to_service "$svc" "$port"
  rolling=""
  log "$svc: $want replica(s) on the new version (${image:0:19})"
}

# Before the first new backend takes traffic, so a task it queues is one the worker knows.
update_celery() {
  log "updating Celery worker and beat"
  dc up -d --no-deps celery_worker celery_beat
  # Recreated every time: a changed backup-db.sh is not noticed by `up` alone.
  dc up -d --no-deps --force-recreate backup
}

log "building $env images"
dc build
dc up -d --no-recreate --wait db redis

proxy_id=$(dc ps -q proxy)

if [[ $mode == --downtime || -z $proxy_id ]]; then
  # First deploy onto this layout, or a migration the old code cannot run against.
  log "NOT a rolling deploy: the site will be briefly unavailable"
  if [[ $mode == --downtime ]]; then
    dc stop backend celery_worker celery_beat backup
  fi
  dc run --rm -T --no-deps migrate
  # The old single containers hold the published ports, so remove them first.
  dc rm -sf backend frontend celery_worker celery_beat
  dc up -d --remove-orphans
  for id in $(dc ps -q backend); do wait_healthy "$id" || die "backend did not become healthy"; done
  log "done"
  exit 0
fi

log "migrating (old code keeps serving while this runs)"
dc run --rm -T --no-deps migrate

dc up -d --no-deps proxy      # recreates it only if its own Compose definition changed
project=$(inspect '{{index .Config.Labels "com.docker.compose.project"}}' "$(dc ps -q proxy)")
reload_proxy                  # picks up edits to deploy/proxy/nginx.conf
route_to_service backend 8000
route_to_service frontend 80

# Analytics must never block a release.
dc up -d plausible || log "WARNING: Plausible did not start; the site is unaffected (docs/analytics.md)"

roll backend 8000 "$BACKEND_REPLICAS" "$DRAIN_SECONDS" update_celery
roll frontend 80 1 5
log "done"
