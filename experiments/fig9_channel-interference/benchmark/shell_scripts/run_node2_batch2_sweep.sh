#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
BIN="${REPO_DIR}/bandwidth-bandwidth"
OUT_DIR="${1:?Provide a new output directory}"
RUN_LOG="${OUT_DIR}/run.log"
SUMMARY_CSV="${OUT_DIR}/summary.csv"

DURATION_S="${DURATION_S:-20}"
BUF_MB="${BUF_MB:-256}"

BATCH1_THREADS="${BATCH1_THREADS:-16}"
BATCH1_CORES="${BATCH1_CORES:-0-15}"
BATCH1_NODE="${BATCH1_NODE:-2}"
BATCH1_STRIDE="${BATCH1_STRIDE:-128}"
BATCH1_SLEEP_MS="${BATCH1_SLEEP_MS:-0}"
BATCH1_CHANNEL="${BATCH1_CHANNEL:-0}"
BATCH1_PATTERN="${BATCH1_PATTERN:-seq}"
BATCH1_RW="${BATCH1_RW:-read}"

BATCH2_THREAD_START="${BATCH2_THREAD_START:-0}"
BATCH2_THREAD_END="${BATCH2_THREAD_END:-16}"
BATCH2_CORE_START="${BATCH2_CORE_START:-16}"
BATCH2_NODE="${BATCH2_NODE:-2}"
BATCH2_STRIDE="${BATCH2_STRIDE:-128}"
BATCH2_SLEEP_MS="${BATCH2_SLEEP_MS:-0}"
BATCH2_CHANNEL="${BATCH2_CHANNEL:-1}"
BATCH2_PATTERN="${BATCH2_PATTERN:-seq}"
BATCH2_RW="${BATCH2_RW:-read}"

mkdir -p "${OUT_DIR}/logs"
if [[ -e "${SUMMARY_CSV}" ]]; then
  echo "Refusing to overwrite ${SUMMARY_CSV}" >&2
  exit 1
fi

if [[ ! -x "${BIN}" ]]; then
  echo "[INFO] Building benchmark binary..." | tee -a "${RUN_LOG}"
  make -C "${REPO_DIR}" | tee -a "${RUN_LOG}"
fi

echo "batch2_threads,batch1_bw_MBps,batch2_bw_MBps,total_bw_MBps,summary_line,log_file" > "${SUMMARY_CSV}"

echo "[INFO] Output directory: ${OUT_DIR}" | tee -a "${RUN_LOG}"
echo "[INFO] dual-channel sweep configuration" | tee -a "${RUN_LOG}"
echo "[INFO] batch1: threads=${BATCH1_THREADS}, cores=${BATCH1_CORES}, node=${BATCH1_NODE}, channel=${BATCH1_CHANNEL}, stride=${BATCH1_STRIDE}, rw=${BATCH1_RW}, pattern=${BATCH1_PATTERN}" | tee -a "${RUN_LOG}"
echo "[INFO] batch2: threads=${BATCH2_THREAD_START}-${BATCH2_THREAD_END}, core_start=${BATCH2_CORE_START}, node=${BATCH2_NODE}, channel=${BATCH2_CHANNEL}, stride=${BATCH2_STRIDE}, rw=${BATCH2_RW}, pattern=${BATCH2_PATTERN}" | tee -a "${RUN_LOG}"
echo "[INFO] duration=${DURATION_S}s, buf_size=${BUF_MB}MB" | tee -a "${RUN_LOG}"
echo | tee -a "${RUN_LOG}"

for batch2_threads in $(seq "${BATCH2_THREAD_START}" "${BATCH2_THREAD_END}"); do
  log_file="${OUT_DIR}/logs/batch2_threads_${batch2_threads}.log"

  cmd=(
    "${BIN}"
    --batch1-threads "${BATCH1_THREADS}"
    --batch1-cores "${BATCH1_CORES}"
    --batch1-node "${BATCH1_NODE}"
    --batch1-stride "${BATCH1_STRIDE}"
    --batch1-msleep "${BATCH1_SLEEP_MS}"
    --batch1-mem-channel "${BATCH1_CHANNEL}"
    --batch1-pattern "${BATCH1_PATTERN}"
    --batch1-rw "${BATCH1_RW}"
    --batch2-threads "${batch2_threads}"
    --batch2-node "${BATCH2_NODE}"
    --batch2-stride "${BATCH2_STRIDE}"
    --batch2-msleep "${BATCH2_SLEEP_MS}"
    --batch2-mem-channel "${BATCH2_CHANNEL}"
    --batch2-pattern "${BATCH2_PATTERN}"
    --batch2-rw "${BATCH2_RW}"
    -t "${DURATION_S}"
    -m "${BUF_MB}"
  )

  if [[ "${batch2_threads}" -gt 0 ]]; then
    batch2_core_end=$((BATCH2_CORE_START + batch2_threads - 1))
    cmd+=(--batch2-cores "${BATCH2_CORE_START}-${batch2_core_end}")
  fi

  echo "[RUN] batch2_threads=${batch2_threads}" | tee -a "${RUN_LOG}"
  echo "[RUN] cmd: ${cmd[*]}" | tee -a "${RUN_LOG}"

  "${cmd[@]}" 2>&1 | tee "${log_file}"

  summary_line="$(awk '/^SUMMARY:/{line=$0} END{print line}' "${log_file}")"
  if [[ -z "${summary_line}" ]]; then
    echo "Missing SUMMARY in ${log_file}" >&2
    exit 1
  fi

  batch1_bw=""
  batch2_bw=""
  total_bw=""
  if [[ "${summary_line}" =~ ^SUMMARY:\ batch1_threads=([^,]+),\ batch1_channel=([^,]+),\ batch1_bw=([^[:space:]]+)\ MB/s,\ batch2_threads=([^,]+),\ batch2_channel=([^,]+),\ batch2_bw=([^[:space:]]+)\ MB/s,\ total_bw=([^[:space:]]+)\ MB/s$ ]]; then
    batch1_bw="${BASH_REMATCH[3]}"
    batch2_bw="${BASH_REMATCH[6]}"
    total_bw="${BASH_REMATCH[7]}"
  else
    echo "Invalid SUMMARY in ${log_file}" >&2
    exit 1
  fi

  printf "%s,%s,%s,%s,\"%s\",%s\n" \
    "${batch2_threads}" \
    "${batch1_bw}" \
    "${batch2_bw}" \
    "${total_bw}" \
    "${summary_line}" \
    "logs/batch2_threads_${batch2_threads}.log" >> "${SUMMARY_CSV}"

  echo "[DONE] ${summary_line}" | tee -a "${RUN_LOG}"
  echo | tee -a "${RUN_LOG}"
done

echo "[DONE] Summary CSV: ${SUMMARY_CSV}" | tee -a "${RUN_LOG}"
