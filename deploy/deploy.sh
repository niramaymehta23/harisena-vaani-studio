#!/usr/bin/env bash
# Build the image on Google Cloud, then deploy:
#   - the GPU job ($GPU_JOB): transcribes one recording on an L4 GPU and exits. It runs only when the website starts it,
#     so the GPU is billed only while a recording is being transcribed.
#   - the website ($SERVICE): CPU only, scales to zero when nobody uses it. No tab, visitor or bot can bill a GPU.
# Then it applies the cost guardrails (deploy/guardrails.sh) and checks that the website has no GPU.
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/config.sh
[[ "$PROJECT_ID" == "your-project-id" ]] && { echo "Set PROJECT_ID in deploy/config.local.sh first."; exit 1; }
# The image is built from this folder but named after the commit, so a rollback to that name must get that commit.
if [[ -n "$(git status --porcelain)" && "${ALLOW_DIRTY:-}" != "1" ]]; then
  echo "Commit or stash your changes first (the image is named after the commit). ALLOW_DIRTY=1 overrides." >&2
  exit 1
fi
# What is deployed goes live at once, so it has to pass its tests first. Nothing has been asked of Google yet.
if [[ "${SKIP_TESTS:-}" != "1" ]]; then
  echo "Running the tests (a minute or so)..."
  if ! results=$("$TEST_PYTHON" -m unittest discover -s tests 2>&1); then
    tail -n 40 <<< "$results" >&2
    echo "The tests failed, so nothing was deployed. They ran with $TEST_PYTHON (TEST_PYTHON); SKIP_TESTS=1 overrides." >&2
    exit 1
  fi
fi

tag="$IMAGE:$(git rev-parse --short HEAD)"
number=$(gcloud projects describe "$PROJECT_ID" --format 'value(projectNumber)')
account="${number}-compute@developer.gserviceaccount.com"  # runs the website and the job
# The bucket holds recordings, transcripts and the GPU job's progress files. Both sides read what the other just
# wrote, so the mount must not cache file listings.
volume="name=data,type=cloud-storage,bucket=$BUCKET,mount-options=metadata-cache-ttl-secs=0"

# exists WHAT COMMAND...: whether the gcloud command finds WHAT. Only Google's own "not found" means no: any other error
# (no permission, no network, gcloud signed out) stops the deploy here.
exists() {
  local what=$1 output
  shift
  if output=$("$@" 2>&1); then
    return 0
  fi
  if [[ "$output" == *NOT_FOUND* ]]; then
    return 1
  fi
  echo "ERROR: could not check $what, so the deploy stopped here:" >&2
  echo "$output" >&2
  exit 1
}

# secret_exists NAME: whether Secret Manager has the secret. --set-secrets below replaces all of the website's secrets, so
# going on without an answer could deploy it without its password, open to anyone.
secret_exists() {
  exists "the $1 secret" gcloud secrets describe "$1" --project "$PROJECT_ID" --format 'value(name)'
}

# Stop while a recording is being transcribed. The website now running goes on following it beside the new one, and both
# would start the next recording waiting, each on a GPU of its own.
stop_if_transcribing() {
  [[ "${ALLOW_RUNNING:-}" == "1" ]] && return
  local running  # those without a completion time, one name a line
  running=$(gcloud run jobs executions list --job "$GPU_JOB" --project "$PROJECT_ID" --region "$REGION" --limit 20 \
    --format 'csv[no-heading](metadata.name,status.completionTime)' | sed -n 's/,$//p')
  if [[ -n "$running" ]]; then
    echo "A recording is being transcribed ($running). Deploy again once it has finished. ALLOW_RUNNING=1 overrides." >&2
    exit 1
  fi
}

secrets="VAANI_SECRET_KEY=gujlish-secret-key:latest"
if secret_exists gujlish-password; then
  secrets="$secrets,VAANI_ACCESS_PASSWORD=gujlish-password:latest"
  echo "Site password: wired in from the gujlish-password secret."
else
  echo "WARNING: there is no gujlish-password secret, so the website will be open to anyone with its link." >&2
fi
env_vars="VAANI_MODELS=$MODELS,VAANI_RETENTION_HOURS=0"  # 0 = keep recordings and results
env_vars="$env_vars,VAANI_GEMINI_CALLS_PER_DAY=$GEMINI_CALLS_PER_DAY"  # 0 = no daily limit on Gemini requests
if secret_exists gujlish-gemini-key; then
  secrets="$secrets,GEMINI_API_KEY=gujlish-gemini-key:latest"
  env_vars="$env_vars,VAANI_ALLOW_GEMINI=1"
fi

stop_if_transcribing

# Nothing in the bucket can be made public while this is on, by a mistake here or in Google's console. Each deploy turns
# it on again.
gcloud storage buckets update "gs://$BUCKET" --project "$PROJECT_ID" --public-access-prevention

# Cloud Tasks, for the wake-ups below: switched on before the build, so it is ready by the time the queue is made.
gcloud services enable cloudtasks.googleapis.com --project "$PROJECT_ID"

gcloud builds submit --project "$PROJECT_ID" --region "$REGION" --config deploy/cloudbuild.yaml \
  --substitutions "_IMAGE=$tag,_CACHE=$IMAGE:latest,_MODELS=$MODELS" .

stop_if_transcribing  # the build takes minutes, and one may have started meanwhile

# The GPU job. One task, no retries (a failed run waits for you to resume it), and a hard time limit; the website
# sets a shorter one for each recording from its length. (Over an hour would be a beta Cloud Run feature; a 3-hour
# talk takes about half an hour.)
gcloud run jobs deploy "$GPU_JOB" --project "$PROJECT_ID" --region "$REGION" --image "$tag" \
  --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy --cpu 4 --memory 16Gi \
  --tasks 1 --parallelism 1 --max-retries 0 --task-timeout 1h \
  --command python --args scripts/run_job.py \
  --add-volume "$volume" --add-volume-mount volume=data,mount-path=/data \
  --set-env-vars "$env_vars" \
  --service-account "$account"
# The website starts and cancels executions of this job (and nothing else).
gcloud run jobs add-iam-policy-binding "$GPU_JOB" --project "$PROJECT_ID" --region "$REGION" \
  --member "serviceAccount:$account" --role roles/run.developer >/dev/null

# The queue that wakes the website when a GPU job ends (web/wakeups.py), so finished talks are taken in and waiting ones
# start with every page closed. A wake-up the website does not answer with success is asked again, at most 12 times.
# The first million requests a month are free.
queue=(--project "$PROJECT_ID" --location "$REGION")
action=update
exists "the $WAKE_QUEUE queue" gcloud tasks queues describe "$WAKE_QUEUE" "${queue[@]}" || action=create
gcloud tasks queues "$action" "$WAKE_QUEUE" "${queue[@]}" \
  --max-attempts 12 --min-backoff 60s --max-backoff 600s --max-concurrent-dispatches "$GPUS"
# The website books a wake-up for each GPU job (enqueuer), which the job runs early, as it ends (taskRunner).
for role in roles/cloudtasks.enqueuer roles/cloudtasks.taskRunner; do
  gcloud tasks queues add-iam-policy-binding "$WAKE_QUEUE" "${queue[@]}" \
    --member "serviceAccount:$account" --role "$role" >/dev/null
done

site_vars="VAANI_GPU_JOB=$GPU_JOB,VAANI_GPUS=$GPUS,VAANI_BUCKET=$BUCKET,VAANI_WAKE_QUEUE=$WAKE_QUEUE"
site_vars="$site_vars,VAANI_SITE_URL=https://$SERVICE-$number.$REGION.run.app"  # the address Cloud Run always gives it

# The website. --gpu 0 removes the GPU the service used to have. --no-cpu-throttling lets Gujlish, translation and
# captions finish between page requests; it costs CPU only, and only while the site is up (it scales to zero).
# --max-instances 1: runs are tracked in memory, so there is a single copy of the site.
gcloud run deploy "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --image "$tag" \
  --gpu 0 --cpu "$WEB_CPU" --memory "$WEB_MEMORY" --no-cpu-throttling \
  --min-instances 0 --max-instances 1 --concurrency 40 --timeout 3600 \
  --allow-unauthenticated \
  --add-volume "$volume" --add-volume-mount volume=data,mount-path=/data \
  --set-env-vars "$env_vars,$site_vars,VAANI_PROJECT=$PROJECT_ID,VAANI_REGION=$REGION,VAANI_GPU_HOURS_PER_MONTH=$GPU_HOURS_PER_MONTH,VAANI_GPU_POUNDS_PER_HOUR=$GPU_POUNDS_PER_HOUR" \
  --set-secrets "$secrets" \
  --service-account "$account"

# Refuse to leave a website with a GPU running: that is what billed £23 of idle GPU time in November 2026.
gpus=$(gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION" \
  --format 'value(spec.template.spec.containers[0].resources.limits."nvidia.com/gpu")')
if [[ -n "$gpus" && "$gpus" != "0" ]]; then
  echo "ERROR: the website still has a GPU ($gpus). Taking it offline until this is fixed." >&2
  gcloud run services remove-iam-policy-binding "$SERVICE" --project "$PROJECT_ID" --region "$REGION" \
    --member allUsers --role roles/run.invoker >/dev/null || true
  exit 1
fi
echo "Website has no GPU. Transcriptions run on the $GPU_JOB job."

# Smoke test: the new revision answers (this also starts it, so the first visit after a deploy is quick).
url=$(gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --format 'value(status.url)')
if ! curl -fsS --max-time 120 "$url/health" >/dev/null; then
  echo "ERROR: $url/health did not answer. To roll back, see docs/deploy-cloud-run.md, \"Rolling back\"." >&2
  exit 1
fi
echo "Website is up: $url"

deploy/guardrails.sh
