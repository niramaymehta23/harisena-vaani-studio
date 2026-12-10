# Settings shared by setup.sh, deploy.sh and guardrails.sh. Run the scripts from the repository root.
# Put your own values (at least PROJECT_ID) in deploy/config.local.sh, which Git ignores, or in the environment:
# that file is read first, and each setting below only fills in what it leaves unset.
[[ -f deploy/config.local.sh ]] && source deploy/config.local.sh
PROJECT_ID="${PROJECT_ID:-your-project-id}"
REGION="${REGION:-asia-southeast1}"         # Singapore: closest Cloud Run L4 GPU region to India
SERVICE="${SERVICE:-gujarati-transcriber}"  # the website: CPU only, never a GPU
GPU_JOB="${GPU_JOB:-${SERVICE}-gpu}"        # the Cloud Run job that transcribes one recording on an L4 GPU, then exits
GPUS="${GPUS:-3}"                           # talks transcribed at once, the rest wait: a project may use 3 L4 GPUs unasked
WAKE_QUEUE="${WAKE_QUEUE:-${SERVICE}-wake}" # the Cloud Tasks queue that wakes the website when a GPU job ends
MODELS="${MODELS:-flex}"                    # personal use behind a password; serving others needs Bodhan AI's approval
BUCKET="${BUCKET:-${PROJECT_ID}-gujlish-data}"
REPO="${REPO:-gujlish}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}"

# What deploy.sh runs the tests with before it deploys anything: a Python that has requirements-test.txt installed.
if [[ -z "${TEST_PYTHON:-}" ]]; then
  TEST_PYTHON=python3
  [[ -x .venv/bin/python ]] && TEST_PYTHON=.venv/bin/python
fi

# Cost guardrails (see docs/deploy-cloud-run.md, "Costs").
WEB_CPU="${WEB_CPU:-1}"                     # the website's CPU and memory (the word-timing model needs ~2 GiB)
WEB_MEMORY="${WEB_MEMORY:-4Gi}"
GPU_HOURS_PER_MONTH="${GPU_HOURS_PER_MONTH:-5}"    # the site starts no new transcriptions past this (0 = no limit)
GPU_POUNDS_PER_HOUR="${GPU_POUNDS_PER_HOUR:-0.77}" # for the site's cost estimate (L4 + 4 vCPU + 16 GiB, Nov 2026 bill)
GEMINI_CALLS_PER_DAY="${GEMINI_CALLS_PER_DAY:-0}"  # the most requests the site sends Gemini in a day (0 = no limit)
ALERT_EMAIL="${ALERT_EMAIL:-}"              # where cost alerts go; set it to get alert emails (blank = no alerts)
ALERT_GPU_HOURS_PER_DAY="${ALERT_GPU_HOURS_PER_DAY:-2}"   # email when the GPU job runs longer than this in a day
ALERT_WEB_HOURS_PER_DAY="${ALERT_WEB_HOURS_PER_DAY:-8}"   # email when the website stays up longer than this in a day
BILLING_ACCOUNT="${BILLING_ACCOUNT:-}"      # billing account id (XXXXXX-XXXXXX-XXXXXX) for the budget; blank = skip
BUDGET_GBP="${BUDGET_GBP:-10}"              # monthly budget; emails at 50, 90 and 100%
# 1 = at 100% of the budget the kill switch cancels GPU jobs and takes the site offline. 0 = it only logs that it
# would have. Arm it only with BUDGET_GBP above what this month has cost so far, or the site goes offline at once.
KILLSWITCH_ARMED="${KILLSWITCH_ARMED:-0}"
