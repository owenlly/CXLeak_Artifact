#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="${SCRIPT_DIR}/cxl_io_test"

BDF="${BDF:-0000:16:00.0}"
LAT_CORE="${LAT_CORE:-32}"
BW_NODE="${BW_NODE:-2}"
BW_CORE_START="${BW_CORE_START:-1}"
BW_THREAD_START="${BW_THREAD_START:-0}"
BW_THREAD_END="${BW_THREAD_END:-31}"
BW_STRIDE="${BW_STRIDE:-64}"
BW_RW="${BW_RW:-read}"
BW_PATTERN="${BW_PATTERN:-seq}"
BUF_MB="${BUF_MB:-256}"
USE_SUDO="${USE_SUDO:-1}"
OUT_DIR="${1:-${SCRIPT_DIR}/results/run_bw_threads_sweep_latency_$(date +%Y%m%d_%H%M%S)}"

mkdir "${OUT_DIR}"
mkdir "${OUT_DIR}/logs"

if [[ ! -x "${BIN}" ]]; then
  echo "[INFO] Building benchmark binary..."
  make -C "${SCRIPT_DIR}"
fi

summary_csv="${OUT_DIR}/summary.csv"
summary_md="${OUT_DIR}/summary.md"
run_log="${OUT_DIR}/run.log"

echo "mode,bw_threads,avg_cycles,min_cycles,max_cycles,accesses,bandwidth_MBps,log_file" > "${summary_csv}"

run_prefix=()
if [[ "${USE_SUDO}" == "1" ]]; then
  run_prefix=(sudo)
fi

{
  echo "[INFO] Output directory: ${OUT_DIR}"
  echo "[INFO] BDF=${BDF}"
  echo "[INFO] duration=cxl_io_test defaults"
  echo "[INFO] lat_core=${LAT_CORE}"
  echo "[INFO] bw_threads=${BW_THREAD_START}-${BW_THREAD_END}, bw_core_start=${BW_CORE_START}, bw_node=${BW_NODE}"
  echo "[INFO] bw_stride=${BW_STRIDE}, bw_rw=${BW_RW}, bw_pattern=${BW_PATTERN}, buf_size=${BUF_MB}MB"
  echo "[INFO] run order: bar"
  echo
} | tee -a "${run_log}"

extract_metric() {
  local label="$1"
  local file="$2"
  sed -n "s/.*${label}[[:space:]]*:[[:space:]]*\\([0-9.]*\\).*/\\1/p" "${file}" | tail -n 1
}

extract_paren_metric() {
  local key="$1"
  local file="$2"
  sed -n "s/.*${key}: \\([0-9]*\\).*/\\1/p" "${file}" | tail -n 1
}

run_one() {
  local mode="$1"
  local bw_threads="$2"
  local log_file="$3"
  local mode_args=()
  local cmd=()

  if [[ "${mode}" == "cfg" ]]; then
    mode_args=(--cfg-latency 0x10 4)
  else
    mode_args=(--bar-latency 0 0x0 4)
  fi

  cmd=(
    "${run_prefix[@]}"
    "${BIN}"
    --bdf "${BDF}"
    "${mode_args[@]}"
    --lat-core "${LAT_CORE}"
    --bw-node "${BW_NODE}"
    --bw-stride "${BW_STRIDE}"
    --bw-pattern "${BW_PATTERN}"
    --bw-rw "${BW_RW}"
    --buf-size "${BUF_MB}"
  )

  if [[ "${bw_threads}" -gt 0 ]]; then
    local bw_end=$((BW_CORE_START + bw_threads - 1))
    cmd+=(--bw-cores "${BW_CORE_START}-${bw_end}")
  fi

  printf '[RUN] mode=%s bw_threads=%d\n' "${mode}" "${bw_threads}" | tee -a "${run_log}"
  "${cmd[@]}" 2>&1 | tee "${log_file}"

  local avg_cycles min_cycles max_cycles accesses bandwidth_mbps
  avg_cycles="$(extract_metric "Latency (avg)" "${log_file}")"
  min_cycles="$(extract_metric "Latency (min)" "${log_file}")"
  max_cycles="$(extract_metric "Latency (max)" "${log_file}")"
  accesses="$(extract_paren_metric "accesses" "${log_file}")"
  bandwidth_mbps="$(extract_metric "BW total" "${log_file}")"

  for value in "${avg_cycles}" "${min_cycles}" "${max_cycles}" "${accesses}" "${bandwidth_mbps}"; do
    if [[ ! "${value}" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
      echo "[ERROR] Missing benchmark result in ${log_file}" >&2
      exit 1
    fi
  done

  printf '[%s bw=%d] avg=%s cycles, min=%s cycles, max=%s cycles, accesses=%s, bw=%s MB/s\n' \
    "${mode}" "${bw_threads}" "${avg_cycles}" "${min_cycles}" "${max_cycles}" "${accesses}" "${bandwidth_mbps}" | tee -a "${run_log}"

  printf '%s,%d,%s,%s,%s,%s,%s,%s\n' \
    "${mode}" \
    "${bw_threads}" \
    "${avg_cycles}" \
    "${min_cycles}" \
    "${max_cycles}" \
    "${accesses}" \
    "${bandwidth_mbps}" \
    "${log_file}" >> "${summary_csv}"
  echo | tee -a "${run_log}"
}

for mode in bar; do
  for bw_threads in $(seq "${BW_THREAD_START}" "${BW_THREAD_END}"); do
    log_file="${OUT_DIR}/logs/${mode}_bw_${bw_threads}.log"
    run_one "${mode}" "${bw_threads}" "${log_file}"
  done
done

{
  echo "### CXL IO Latency Sweep vs Bandwidth Threads"
  echo
  echo "- BDF: \`${BDF}\`"
  echo "- latency duration: \`default 10s\`"
  echo "- bandwidth duration: \`default 20s\`"
  echo "- lat_core: \`${LAT_CORE}\`"
  echo "- bw_threads: \`${BW_THREAD_START}..${BW_THREAD_END}\` starting at core \`${BW_CORE_START}\`"
  echo "- bw_stride: \`${BW_STRIDE}\`, bw_rw: \`${BW_RW}\`, bw_pattern: \`${BW_PATTERN}\`"
  echo
  while IFS=, read -r mode bw_threads avg_cycles min_cycles max_cycles accesses bandwidth_MBps log_file; do
    [[ "${mode}" == "mode" ]] && continue
    echo "- ${mode} bw_threads=${bw_threads}: avg=${avg_cycles} cycles, min=${min_cycles} cycles, max=${max_cycles} cycles, accesses=${accesses}, bw=${bandwidth_MBps} MB/s"
  done < "${summary_csv}"
} > "${summary_md}"

echo "[DONE] All runs finished."
echo "[DONE] Summary CSV: ${summary_csv}"
echo "[DONE] Summary Markdown: ${summary_md}"
